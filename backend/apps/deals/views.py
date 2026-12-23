from rest_framework import generics
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django.db.models import Q, Count, Case, When, BooleanField
from .models import Booking, Deal
from apps.realty.models import Property, Discount
from apps.realty.services import log_property
from .serializers import DealCreateSerializer, DealDetailSerializer, DealListSerializer
from apps.realty.serializers import DiscountListSerializer
from rest_framework import status
from .models import DealLog
from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser
from .booking import (
    BookingError, attach_booking_to_deal, cancel_booking_of_deal, cancel_queue, resettle_property,
)
from .occupancy import company_of_property, property_holder
from .filters import DealFilter
from .exports import DEALS_EXPORT
from apps.table_export import ExcelExportMixin
from apps.people_filter import PeopleOptionsMixin
from real_estate_project.uploads import upload_error
from apps.finances.models import Payment
from apps.finances.currency import RateUnavailable, company_base_currency, cross_rate, money, stored_rate
from apps.finances.services import cancel_unpaid_payments
import pandas as pd

from apps.common import excel_ready, local_stamp
from django.http import HttpResponse
from decimal import Decimal

import os

from django.db import transaction
from django.utils import timezone
from apps.realty.discounts import available_discounts
from permissions.permissions import DealPermission, ReportPermission, DiscountPermission
from permissions.backends import get_filtered_queryset, can_user_perform_action


class PropertyUnavailable(Exception):
    """Объект нельзя взять в новую сделку: бронь отклоняется, транзакция откатывается."""


class DealSummaryView(APIView):
    permission_classes = [IsAuthenticated, ReportPermission]

    # Колонки сводной таблицы: ключ в ответе API → статус сделки.
    # Колонки «Бронь» здесь больше нет: бронь — отдельная сущность со своей
    # сводкой (`BookingSummaryView`), и в воронке сделок брони её искажали
    STATUS_COLUMNS = (
        ('in_progress', Deal.DealStatus.IN_PROGRESS),
        ('closed_won', Deal.DealStatus.CLOSED_WON),
        ('terminated', Deal.DealStatus.TERMINATED),
        ('cancelled', Deal.DealStatus.CANCELLED),
    )

    # Заголовки и названия статусов в Excel — на языке интерфейса (?lang=ru|en|uz)
    EXCEL_TEXT = {
        'ru': {
            'group': {'created_by': 'Менеджер', 'project': 'Проект', 'status': 'Статус'},
            'in_progress': 'В работе', 'closed_won': 'Успешно закрыта',
            'terminated': 'Расторгнута', 'cancelled': 'Отменена', 'total': 'Итого (без отменённых)',
        },
        'en': {
            'group': {'created_by': 'Manager', 'project': 'Project', 'status': 'Status'},
            'in_progress': 'In progress', 'closed_won': 'Closed won',
            'terminated': 'Terminated', 'cancelled': 'Cancelled', 'total': 'Total (excl. cancelled)',
        },
        'uz': {
            'group': {'created_by': 'Menejer', 'project': 'Loyiha', 'status': 'Holat'},
            'in_progress': 'Jarayonda', 'closed_won': 'Muvaffaqiyatli yopilgan',
            'terminated': 'Shartnoma buzilgan', 'cancelled': 'Bekor qilingan',
            'total': 'Jami (bekor qilinganlarsiz)',
        },
    }

    def _excel(self, rows, group_by, lang):
        """Сводная таблица в Excel с теми же колонками, что на экране."""
        text = self.EXCEL_TEXT.get(lang, self.EXCEL_TEXT['ru'])
        columns = ['group'] + [key for key, _ in self.STATUS_COLUMNS] + ['total']
        headers = [text['group'][group_by]] + [text[key] for key in columns[1:]]
        table = []
        for row in rows:
            values = [row[key] for key in columns]
            if group_by == 'status':
                # В строке — код статуса (IN_PROGRESS); в файле — его название
                key = {code.value: name for name, code in self.STATUS_COLUMNS}.get(row['group'])
                values[0] = text.get(key, row['group'])
            table.append(values)
        response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = f'attachment; filename=deal_summary_{group_by}.xlsx'
        excel_ready(pd.DataFrame(table, columns=headers)).to_excel(response, index=False)
        return response

    def get(self, request, *args, **kwargs):
        group_by = request.query_params.get('group_by', 'created_by')
        # Не «format»: этот параметр DRF забирает себе для выбора рендерера,
        # и ?format=excel отвечал 404 — выгрузка в Excel не работала
        export_format = request.query_params.get('export')
        created_at_after = request.query_params.get('created_at_after')
        created_at_before = request.query_params.get('created_at_before')

        queryset = Deal.objects.all().select_related('created_by', 'property__building__project')
        # Фильтруем по разрешениям пользователя
        queryset = get_filtered_queryset(request.user, queryset, 'DEAL')

        if created_at_after:
            queryset = queryset.filter(created_at__date__gte=created_at_after)
        if created_at_before:
            queryset = queryset.filter(created_at__date__lte=created_at_before)

        # Widgets data
        widgets_data = queryset.aggregate(
            in_progress_count=Count('id', filter=Q(status=Deal.DealStatus.IN_PROGRESS)),
            closed_won_count=Count('id', filter=Q(status=Deal.DealStatus.CLOSED_WON)),
            terminated_count=Count('id', filter=Q(status=Deal.DealStatus.TERMINATED)),
            cancelled_count=Count('id', filter=Q(status=Deal.DealStatus.CANCELLED)),
        )

        # Сделки группы раскладываются по статусам. Раньше была одна колонка
        # «Всего сделок», и в неё входили отменённые и расторгнутые: у менеджера
        # с 81 закрытой сделкой стояло 255. «Итого» считается без отменённых
        group_fields = {
            'created_by': ('created_by__first_name', 'created_by__last_name', 'created_by__username'),
            'project': ('property__building__project__name',),
            'status': ('status',),
        }
        if group_by not in group_fields:
            return Response({"error": "Invalid group_by parameter"}, status=status.HTTP_400_BAD_REQUEST)

        per_status = {key: Count('id', filter=Q(status=deal_status)) for key, deal_status in self.STATUS_COLUMNS}
        summary = queryset.values(*group_fields[group_by]).annotate(
            **per_status,
            total=Count('id', filter=~Q(status=Deal.DealStatus.CANCELLED)),
        ).order_by('-total', *group_fields[group_by])

        data_for_df = []
        for item in summary:
            if group_by == 'created_by':
                full_name = f"{item['created_by__first_name'] or ''} {item['created_by__last_name'] or ''}".strip()
                group = full_name or item['created_by__username'] or '—'
            elif group_by == 'project':
                group = item['property__building__project__name'] or '—'
            else:
                group = item['status']
            row = {'group': group}
            row.update({key: item[key] for key, _ in self.STATUS_COLUMNS})
            row['total'] = item['total']
            data_for_df.append(row)

        if export_format == 'excel':
            return self._excel(data_for_df, group_by, request.query_params.get('lang', 'ru'))

        response_data = {
            'summary': data_for_df,
            'widgets': widgets_data
        }

        return Response(response_data)


class DealListView(PeopleOptionsMixin, ExcelExportMixin, generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated, DealPermission]
    filterset_class = DealFilter
    # ?export=excel — список с теми же фильтрами файлом (apps/deals/exports.py)
    export_table = DEALS_EXPORT
    # ?people=options — кружки менеджеров (apps/people_filter.py)
    people_field = 'created_by'

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return DealCreateSerializer
        return DealListSerializer

    def get_queryset(self):
        # Аннотируем queryset для специальной сортировки
        queryset = Deal.objects.annotate(
            has_payments=Count('payments'),
            is_terminated_with_payments=Case(
                When(status=Deal.DealStatus.TERMINATED, has_payments__gt=0, then=True),
                default=False,
                output_field=BooleanField()
            )
        # property__building__project, а не просто property: в строке списка
        # объект выводится через str(Property), а тот обращается к дому, дом —
        # к проекту. Без этих связей каждая сделка стоила ещё двух запросов
        ).select_related(
            'client', 'property__building__project', 'created_by',
        ).order_by('-is_terminated_with_payments', '-created_at')
        return get_filtered_queryset(self.request.user, queryset, 'DEAL')

    # Статусы сделки, при которых объект уже занят. CLOSED_WON обязателен:
    # без него проданный объект можно было продать повторно.
    BLOCKING_DEAL_STATUSES = (
        Deal.DealStatus.IN_PROGRESS,
        Deal.DealStatus.CLOSED_WON,
    )
    # Статусы объекта, из которых допустимо начинать сделку без брони.
    # «Резерв» сюда не входит: объект в резерве не бронирует и не продаёт
    # никто, пока сотрудник с правом изменения объектов не снимет резерв
    AVAILABLE_PROPERTY_STATUSES = (
        Property.PropertyStatus.SELECTION,
    )

    def create(self, request, *args, **kwargs):
        serializer = DealCreateSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)

        try:
            with transaction.atomic():
                # Блокируем объект до конца транзакции: без этого два менеджера
                # проходят проверку одновременно и создают две сделки на одну квартиру
                property_instance = Property.objects.select_for_update().select_related(
                    'building__project'
                ).get(pk=serializer.validated_data['property'].pk)

                booking = serializer.validated_data.get('booking')
                if booking is not None:
                    # Бронь тоже под блокировкой: иначе ночной прогон может
                    # снять её по истечении срока прямо во время оформления
                    booking = Booking.objects.select_for_update().get(pk=booking.pk)
                    if booking.property_id != property_instance.pk:
                        raise PropertyUnavailable("Бронь оформлена на другой объект.")
                    if booking.status != Booking.BookingStatus.ACTIVE:
                        raise PropertyUnavailable(
                            f"Сделка оформляется только по действующей брони, а эта — "
                            f"«{booking.get_status_display()}»."
                        )
                    if booking.is_expired_by_date:
                        raise PropertyUnavailable(
                            f"Срок брони истёк {local_stamp(booking.end_date)}. "
                            f"Продлите бронь или оформите новую."
                        )
                    if booking.client_id != serializer.validated_data['client'].pk:
                        raise PropertyUnavailable("Бронь оформлена на другого клиента.")

                if Deal.objects.filter(
                    property=property_instance,
                    status__in=self.BLOCKING_DEAL_STATUSES,
                ).exists():
                    raise PropertyUnavailable("Этот объект уже находится в другой активной сделке.")

                if property_instance.status == Property.PropertyStatus.RESERVE:
                    raise PropertyUnavailable(
                        "Объект в резерве — бронировать и продавать его нельзя. "
                        "Снять резерв может сотрудник с правом изменения объектов."
                    )

                if booking is None:
                    # Сделка без брони — только по свободному объекту. Занятый
                    # объект оформляется через свою бронь: иначе сделка обошла
                    # бы очередь, в которой уже кто-то стоит
                    if property_instance.status not in self.AVAILABLE_PROPERTY_STATUSES:
                        holder_kind, holder = property_holder(property_instance)
                        if holder_kind == 'booking':
                            raise PropertyUnavailable(
                                f"Объект забронирован (бронь №{holder.id}). Оформите сделку "
                                f"по этой брони или снимите её."
                            )
                        raise PropertyUnavailable(
                            f"Объект недоступен для сделки: текущий статус — "
                            f"«{property_instance.get_status_display()}»."
                        )

                # Сделка — это договор, а договор без паспортных данных клиента
                # не составить. Раньше проверка стояла на сохранении графика,
                # то есть на переводе брони в работу; теперь бронь — отдельная
                # сущность, и этот рубеж — создание сделки
                passport_error = serializer.validated_data['client'].passport_required_error(
                    'оформить сделку'
                )
                if passport_error:
                    raise PropertyUnavailable(passport_error)

                self.perform_create(serializer, property_instance, booking)
        except (PropertyUnavailable, BookingError) as error:
            return Response({"error": str(error)}, status=status.HTTP_400_BAD_REQUEST)

        response_serializer = DealDetailSerializer(serializer.instance, context=self.get_serializer_context())
        headers = self.get_success_headers(response_serializer.data)
        return Response(response_serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    def perform_create(self, serializer, property_instance=None, booking=None):
        if property_instance is None:
            property_instance = serializer.validated_data['property']
        # Компания сделки — та, которой принадлежит объект, а не та, что
        # указана в профиле создателя. Иначе сделка администратора по чужому
        # дому уходила в его собственную компанию: сотрудники компании-владельца
        # её не видели, а взнос за бронь и валюта брались из чужих настроек.
        # На 07.12.2026 так разошлись 13 сделок и 129 броней.
        company = company_of_property(property_instance)
        if company is None:
            profile = getattr(self.request.user, 'profile', None)
            company = profile.company if profile is not None else None

        # Цена сделки — цена брони, зафиксированная при её активации: прайс
        # мог подняться, пока бронь действовала, но с клиентом договорились
        # о цене на момент брони. Без брони цена берётся из прайса объекта.
        catalog_price = booking.price if booking is not None and booking.price else property_instance.price
        area = property_instance.area
        if not catalog_price or not area or area <= 0:
            raise PropertyUnavailable(
                "У объекта не заполнены площадь или стоимость — "
                "невозможно зафиксировать цену сделки."
            )
        price_per_sqm = round(catalog_price / area, 2)

        # У ЖК две валюты: «Валюта прайса» — в ней заливают цены объектов,
        # «Валюта сделок» — в ней оформляются договоры. У заказчика прайс
        # в долларах, а договоры с клиентами в сумах. Пусто — берём валюту
        # сделок компании, как было до появления настройки.
        project = property_instance.building.project
        deal_currency = project.deal_currency or company_base_currency(company)
        catalog_currency = (
            booking.currency if booking is not None and booking.currency
            else project.price_currency
        ) or deal_currency
        # Курс нужен, только если цена брони зафиксирована в другой валюте,
        # чем ведётся сделка. Берётся из настроек компании: при источнике
        # «Ручной курс» это курс из «Настройки → Финансы → Валюты», и к ЦБ
        # система не обращается вовсе
        try:
            rate = cross_rate(catalog_currency, deal_currency, timezone.localdate(), company)
        except RateUnavailable as error:
            raise PropertyUnavailable(str(error)) from error

        deal = serializer.save(
            created_by=self.request.user,
            status=Deal.DealStatus.IN_PROGRESS,
            currency=deal_currency,
            initial_price=money(catalog_price * rate),
            initial_price_per_sqm=money(price_per_sqm * rate),
            catalog_price=catalog_price,
            catalog_currency=catalog_currency,
            catalog_rate=stored_rate(rate),
            company=company
        )
        if catalog_currency != deal_currency:
            DealLog.objects.create(
                deal=deal,
                user=self.request.user,
                action=(
                    f"Цена по прайсу {catalog_price} {catalog_currency} пересчитана "
                    f"по курсу {stored_rate(rate).normalize():f} "
                    f"в {deal.initial_price} {deal_currency}."
                )
            )

        property_instance.status = Property.PropertyStatus.IN_DEAL
        property_instance.save(update_fields=['status', 'updated_at'])
        log_property(property_instance, self.request.user,
                     f"Объект в сделке №{deal.id}: «Сделка в работе».")
        DealLog.objects.create(
            deal=deal,
            user=self.request.user,
            action=f"Сделка создана для клиента '{deal.client}' по объекту '{deal.property}'."
        )

        if booking is not None:
            # Бронь становится частью сделки: статус CONVERTED, взнос
            # получает ссылку на сделку и входит в её график первой строкой
            attach_booking_to_deal(booking, deal, actor=self.request.user)
            if booking.application_id and not deal.application_id:
                deal.application_id = booking.application_id
                deal.save(update_fields=['application', 'updated_at'])
            DealLog.objects.create(
                deal=deal,
                user=self.request.user,
                action=(
                    f"Сделка оформлена по брони №{booking.id} от "
                    f"{local_stamp(booking.start_date, '%d.%m.%Y')}: цена брони {booking.price} "
                    f"{booking.currency} зафиксирована как цена сделки."
                )
            )

        # Заявка клиента переходит на этап «Купил»
        from apps.crm.funnel import on_deal_changed
        on_deal_changed(deal, user=self.request.user)


class DealCancelOrTerminatePermission(DealPermission):
    """POST на отмену/расторжение = EDIT, не ADD"""
    def _get_action_from_method(self, method):
        if method == 'POST':
            return 'EDIT'
        return super()._get_action_from_method(method)


class DealCancelPermission(DealPermission):
    """
    Отмена и расторжение — своё право, отдельное от правки договора.

    Заказчик: договор менеджер меняет, а расторгает только руководитель.
    """
    def _get_action_from_method(self, method):
        if method == 'POST':
            return 'CANCEL'
        return super()._get_action_from_method(method)


class DealCancelOrTerminateView(APIView):
    """
    View для отмены или расторжения сделки.
    """
    permission_classes = [IsAuthenticated, DealCancelPermission]
    parser_classes = [MultiPartParser]  # Для загрузки файлов

    def post(self, request, deal_pk, *args, **kwargs):
        try:
            deal = Deal.objects.select_related('property').prefetch_related('payments').get(pk=deal_pk)
        except Deal.DoesNotExist:
            return Response({"error": "Сделка не найдена."}, status=status.HTTP_404_NOT_FOUND)

        # Проверяем что пользователь имеет доступ к этой сделке (scope-фильтрация)
        if not can_user_perform_action(request.user, 'CANCEL', 'DEAL', obj=deal):
            return Response({"error": "У вас нет доступа к этой сделке."}, status=status.HTTP_403_FORBIDDEN)

        # Проверка, что сделка еще не в финальном статусе (отменена или расторгнута)
        # CLOSED_WON можно расторгнуть, поэтому не включаем в этот список
        if deal.status in [Deal.DealStatus.CANCELLED, Deal.DealStatus.TERMINATED]:
            return Response({"error": "Сделка уже отменена или расторгнута."}, status=status.HTTP_400_BAD_REQUEST)

        # Определяем, есть ли финансовые операции или подпись
        has_paid_payments = deal.payments.filter(payment_date__isnull=False).exists()
        is_signed = bool(deal.client_signature_date)
        is_closed_won = deal.status == Deal.DealStatus.CLOSED_WON

        action_log = ""
        pending_refund = False

        # Вся смена статусов идёт одной транзакцией: иначе сбой на середине
        # оставляет объект свободным при живой сделке
        with transaction.atomic():
            if is_closed_won or has_paid_payments or is_signed:
                # --- ЛОГИКА РАСТОРЖЕНИЯ ---
                # Только из файлов: request.data отдаёт и обычный текст, а путь
                # вида client_files/… привязал бы к сделке чужой документ, на
                # который API сам подписал бы ссылку
                document = request.FILES.get('termination_document_scan')
                date = request.data.get('termination_date')
                if not document or not date:
                    return Response({"error": "Для расторжения необходимо загрузить документ и указать дату."},
                                    status=status.HTTP_400_BAD_REQUEST)
                file_error = upload_error(document)
                if file_error:
                    return Response({"error": file_error}, status=status.HTTP_400_BAD_REQUEST)

                deal.status = Deal.DealStatus.TERMINATED
                deal.termination_document_scan = document
                deal.termination_date = date
                action_log = f"Сделка расторгнута. Дата: {date}."

                # Меняем статус оплаченных платежей на "К возврату"
                refunds = deal.payments.filter(status=Payment.PaymentStatus.PAID).update(
                    status=Payment.PaymentStatus.TO_BE_RETURNED
                )
                # Пока деньги клиенту не вернули, объект остаётся занятым:
                # иначе его перепродают при незакрытых обязательствах
                pending_refund = refunds > 0
                if pending_refund:
                    action_log += f" Платежей к возврату: {refunds}."

                # Неоплаченные части расторгнутого договора больше не ждут:
                # без этого они оставались «К оплате»/«Просрочен», и
                # расторгнутый договор продолжал числиться в просрочке
                # на дашборде и в витринах «Финансов»
                cancelled = cancel_unpaid_payments(deal)
                if cancelled:
                    action_log += f" Неоплаченных платежей отменено: {cancelled}."
            else:
                # --- ЛОГИКА ОТМЕНЫ ---
                reason = request.data.get('cancellation_reason')
                if not reason:
                    return Response({"error": "Для отмены необходимо указать причину."},
                                    status=status.HTTP_400_BAD_REQUEST)
                deal.status = Deal.DealStatus.CANCELLED
                deal.cancellation_reason = reason
                action_log = f"Сделка отменена. Причина: {reason}."
                # График отменённой брони денег уже не ждёт
                cancelled = cancel_unpaid_payments(deal)
                if cancelled:
                    action_log += f" Платежей отменено: {cancelled}."

            deal.save()

            # Бронь сделки отменяется вместе со сделкой, и очередь
            # продвигается: следующая бронь становится действующей с этого
            # момента, расчётные даты всей очереди пересчитываются
            booking = cancel_booking_of_deal(
                deal,
                actor=request.user,
                reason=f"Сделка №{deal.id} {deal.get_status_display().lower()}. {action_log}",
                # Очередь двигает `resettle_property` ниже — один раз на весь
                # переход, иначе объект пересчитывался бы дважды
                advance=False,
            )
            if booking is not None:
                action_log += f" Бронь №{booking.id} снята."

            # Объект: занятость пересчитывается одной функцией — она же
            # переносит новую цену из прайса и активирует следующую бронь
            if pending_refund:
                action_log += " Объект освободится после возврата всех платежей."
            else:
                property_obj = Property.objects.select_for_update().select_related(
                    'building__project'
                ).get(pk=deal.property_id)
                following = resettle_property(
                    property_obj, actor=request.user,
                    reason=f"сделка №{deal.id} {deal.get_status_display().lower()}",
                )
                if following is not None:
                    action_log += f" Объект перешёл к следующей брони в очереди (№{following.id})."

            # Логируем действие
            DealLog.objects.create(deal=deal, user=request.user, action=action_log)

            self._reopen_related_application(deal, request.user)

        return Response(DealDetailSerializer(deal, context={'request': request}).data, status=status.HTTP_200_OK)

    @staticmethod
    def _reopen_related_application(deal, user):
        """
        Возвращает заявку в работу, если сделка по ней не состоялась.

        Заявку закрывает успешное завершение сделки. Если сделку потом
        отменили или расторгли, закрытая заявка осталась бы в воронке как
        успешная — конверсия считалась бы по несостоявшейся продаже.
        """
        from apps.crm import funnel
        from apps.crm.models import Application, ApplicationLog

        application = deal.application
        if application is None or application.is_deleted:
            return
        # «Купил» заявка получает при оформлении сделки (apps/crm/funnel.py)
        if application.status not in (Application.ApplicationStatusChoices.CLOSED_WON, funnel.BOUGHT):
            return

        application.status = Application.ApplicationStatusChoices.IN_PROGRESS
        application.save(update_fields=['status', 'updated_at'])
        ApplicationLog.objects.create(
            application=application,
            user=user,
            action=(
                f"Заявка возвращена в работу: сделка №{deal.id} "
                f"{deal.get_status_display().lower()}."
            )
        )


class DealScanView(APIView):
    """
    Замена скана подписанного договора или документа о расторжении.

    Закрытая и расторгнутая сделка доступна только для чтения, и ошибочно
    загруженный или нечитаемый скан заменить было нельзя. Здесь меняется
    только файл: условия, статус и даты сделки не затрагиваются. Прежний
    файл остаётся на диске, замена записывается в журнал сделки.
    """
    permission_classes = [IsAuthenticated, DealCancelOrTerminatePermission]
    parser_classes = [MultiPartParser]

    # вид скана в адресе → поле сделки, статусы, в которых его меняют, название для журнала
    SCANS = {
        'signed': (
            'signed_document_scan',
            (Deal.DealStatus.IN_PROGRESS, Deal.DealStatus.CLOSED_WON, Deal.DealStatus.TERMINATED),
            'скан подписанного документа',
        ),
        'termination': (
            'termination_document_scan',
            (Deal.DealStatus.TERMINATED,),
            'скан документа о расторжении',
        ),
    }

    def post(self, request, deal_pk, kind, *args, **kwargs):
        if kind not in self.SCANS:
            return Response({"error": "Неизвестный вид документа."}, status=status.HTTP_404_NOT_FOUND)
        field, statuses, label = self.SCANS[kind]

        try:
            deal = Deal.objects.get(pk=deal_pk)
        except Deal.DoesNotExist:
            return Response({"error": "Сделка не найдена."}, status=status.HTTP_404_NOT_FOUND)

        if not can_user_perform_action(request.user, 'EDIT', 'DEAL', obj=deal):
            return Response({"error": "У вас нет доступа к этой сделке."}, status=status.HTTP_403_FORBIDDEN)

        if deal.status not in statuses:
            allowed = ', '.join(f"«{Deal.DealStatus(s).label}»" for s in statuses)
            word = 'статусе' if len(statuses) == 1 else 'статусах'
            return Response(
                {"error": f"{label.capitalize()} меняется только у сделки в {word} {allowed}."},
                status=status.HTTP_400_BAD_REQUEST
            )

        upload = request.FILES.get('file')
        if not upload or not upload.size:
            return Response({"error": "Выберите файл скана."}, status=status.HTTP_400_BAD_REQUEST)
        file_error = upload_error(upload)
        if file_error:
            return Response({"error": file_error}, status=status.HTTP_400_BAD_REQUEST)

        scan = getattr(deal, field)
        old_name = os.path.basename(scan.name) if scan else None
        # Прежний файл не удаляется: если заменили не тот, его можно вернуть с диска
        scan.save(upload.name, upload, save=False)
        deal.save(update_fields=[field, 'updated_at'])

        new_name = os.path.basename(getattr(deal, field).name)
        action = (f"Заменён {label}: «{old_name}» → «{new_name}»." if old_name
                  else f"Загружен {label}: «{new_name}».")
        DealLog.objects.create(deal=deal, user=request.user, action=action)

        return Response(DealDetailSerializer(deal, context={'request': request}).data)


class DealDetailView(generics.RetrieveUpdateAPIView):
    # 'logs' здесь больше не нужен: DealDetailSerializer.get_logs берёт
    # последние 50 записей своим запросом с select_related('user'), а prefetch
    # грузил бы весь журнал сделки целиком, чтобы показать из него 50 строк
    queryset = Deal.objects.select_related(
        'client', 'property__building__project', 'created_by',
    ).prefetch_related('applied_discounts')
    serializer_class = DealDetailSerializer
    permission_classes = [IsAuthenticated, DealPermission]

    def get_queryset(self):
        queryset = super().get_queryset()
        return get_filtered_queryset(self.request.user, queryset, 'DEAL')

    @staticmethod
    def _discount_labels(deal):
        """Скидки сделки как «Название (5 %)»: в журнале должен быть виден размер."""
        return sorted(
            f"{name} ({percentage:g} %)"
            for name, percentage in deal.applied_discounts.values_list('name', 'percentage_value')
        )

    def perform_update(self, serializer):
        old_instance = self.get_object()
        old_discounts = self._discount_labels(old_instance)

        instance = serializer.save()
        new_discounts = self._discount_labels(instance)

        changes = []
        fields_to_check = {
            'contract_price': 'Стоимость по договору',
            'notes': 'Примечание',
            'contract_number': 'Номер договора',
            'contract_date': 'Дата договора',
            'organization': 'Организация',
            'previous_organization': 'Прежняя организация',
            'previous_contract_number': 'Номер прежнего договора',
            'organization_changed_on': 'Дата перевода договора',
            'client_signature_date': 'Дата подписания клиентом',
            'company_signature_date': 'Дата подписания компанией',
            # Смена плана оплаты и типа оплаты не попадала в журнал: по сделке
            # было видно «Рассрочка на 18 месяцев», но не то, кто и когда
            # это поставил
            'payment_plan': 'План оплаты',
            'payment_type': 'Тип оплаты',
            'purchase_purpose': 'Цель приобретения',
        }

        for field, name in fields_to_check.items():
            old_value = getattr(old_instance, field)
            new_value = getattr(instance, field)
            if old_value != new_value:
                changes.append(f"Поле '{name}' изменено с '{old_value or 'пусто'}' на '{new_value or 'пусто'}'")

        if old_discounts != new_discounts:
            changes.append(
                f"Скидки изменены с '[{', '.join(old_discounts) or 'пусто'}]' на '[{', '.join(new_discounts) or 'пусто'}]'")

        if old_instance.signed_document_scan != instance.signed_document_scan and instance.signed_document_scan:
            new_name = os.path.basename(instance.signed_document_scan.name)
            if old_instance.signed_document_scan:
                old_name = os.path.basename(old_instance.signed_document_scan.name)
                changes.append(f"Заменён скан подписанного документа: «{old_name}» → «{new_name}».")
            else:
                changes.append(f"Загружен скан подписанного документа: «{new_name}».")

        if changes:
            action_text = "Данные сделки обновлены. " + "; ".join(changes)
            DealLog.objects.create(
                deal=instance,
                user=self.request.user,
                action=action_text
            )

        # После смены стоимости график остаётся собранным под прежнюю сумму.
        # Он не сойдётся при следующей правке, поэтому предупреждаем сразу.
        if old_instance.contract_price != instance.contract_price and instance.payments.exists():
            scheduled = sum((p.amount for p in instance.payments.all()), Decimal(0))
            if scheduled != (instance.contract_price or Decimal(0)):
                DealLog.objects.create(
                    deal=instance,
                    user=self.request.user,
                    action=(
                        f"Внимание: график платежей собран на {scheduled} {instance.currency}, "
                        f"а стоимость по договору теперь {instance.contract_price} {instance.currency}. "
                        f"Пересоберите график."
                    )
                )

        if instance.status == Deal.DealStatus.IN_PROGRESS and instance.client_signature_date and instance.company_signature_date:
            # Смена статуса сделки и объекта — одной транзакцией
            with transaction.atomic():
                instance.status = Deal.DealStatus.CLOSED_WON
                # Фиксируем момент закрытия: отчёты считают выручку по нему,
                # а не по времени последнего редактирования записи
                instance.closed_at = timezone.now()
                instance.property.status = Property.PropertyStatus.SOLD
                instance.save(update_fields=['status', 'closed_at', 'updated_at'])
                instance.property.save(update_fields=['status', 'updated_at'])
                DealLog.objects.create(
                    deal=instance,
                    user=self.request.user,
                    action="Статус сделки изменен на 'Успешно закрыта'."
                )
                log_property(instance.property, self.request.user,
                             f"Объект продан по сделке №{instance.id}.")
                # Объект продан — ждать в очереди больше нечего: хвост
                # очереди снимается с причиной «другая бронь стала сделкой»,
                # неоплаченные взносы по этим броням снимаются вместе с ними
                cancelled = cancel_queue(
                    instance.property,
                    actor=self.request.user,
                    reason=f"Объект продан по сделке №{instance.id} — другая бронь стала сделкой.",
                )
                if cancelled:
                    DealLog.objects.create(
                        deal=instance,
                        user=self.request.user,
                        action=f"Очередь броней по объекту снята: {cancelled}."
                    )
                self._close_related_application(instance)

    def _close_related_application(self, deal):
        """
        Закрывает заявку, из которой выросла сделка.

        Раньше заявку приходилось закрывать руками, и воронка обрывалась:
        по данным нельзя было понять, чем закончилось обращение.
        """
        from apps.crm.models import Application, ApplicationLog

        application = deal.application
        if application is None:
            return
        final_statuses = (
            Application.ApplicationStatusChoices.CLOSED_WON,
            Application.ApplicationStatusChoices.CLOSED_LOST,
        )
        if application.status in final_statuses:
            return

        application.status = Application.ApplicationStatusChoices.CLOSED_WON
        application.save(update_fields=['status', 'updated_at'])
        ApplicationLog.objects.create(
            application=application,
            user=self.request.user,
            action=f"Заявка закрыта успешно: по ней проведена сделка №{deal.id}."
        )


class AvailableDiscountsView(generics.ListAPIView):
    """
    Возвращает список скидок, доступных для объекта в сделке.
    """
    serializer_class = DiscountListSerializer
    permission_classes = [IsAuthenticated, DiscountPermission]

    def get_queryset(self):
        deal_id = self.kwargs['deal_pk']
        try:
            deal = Deal.objects.select_related('property__building__project').get(pk=deal_id)
        except Deal.DoesNotExist:
            return Discount.objects.none()

        # Проверяем что пользователь имеет доступ к этой сделке
        if not can_user_perform_action(self.request.user, 'VIEW', 'DEAL', obj=deal):
            return Discount.objects.none()

        # Ограничение скидки планами оплаты возвращается вместе со скидкой:
        # интерфейс показывает такие скидки и не даёт применить их при другом плане
        return available_discounts(self.request.user, deal.property)
