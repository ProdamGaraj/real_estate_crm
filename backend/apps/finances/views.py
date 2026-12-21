# real_estate_crm/backend/apps/finances/views.py

from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters as drf_filters
from rest_framework import generics, permissions, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from decimal import Decimal, InvalidOperation
from .models import PaymentLog
from .models import Payment, PaymentType, BeneficiaryAccount
from apps.common import excel_ready, format_field_change
from apps.deals.models import Deal, DealLog
from apps.realty.models import Property
from .serializers import (PaymentSerializer, PaymentRowSerializer, PaymentTypeSerializer,
                          BeneficiaryAccountSerializer, PaymentDetailSerializer)
from .services import (
    exclude_dead_deals,
    refresh_overdue_payments_throttled,
    resolve_unpaid_status,
)
from django.db import transaction
from django.utils import timezone
from django.shortcuts import get_object_or_404
from .filters import PaymentFilter
from .payment_rows import format_payment_rows, payment_row_values
from .exports import PAYMENTS_EXPORT
from apps.table_export import ExcelExportMixin
from apps.people_filter import PeopleOptionsMixin
import pandas as pd
from django.http import HttpResponse
from django.db.models import Sum, Count, Q
from permissions.permissions import PaymentPermission, PaymentTypePermission, BeneficiaryAccountPermission, ReportPermission
from permissions.backends import get_filtered_queryset, can_user_perform_action
from permissions.reference_scope import (
    CompanyScopedReferenceMixin, company_for_new_record, is_admin, with_shared_records,
)
from .currency import (
    CENT, Converter, RateUnavailable, company_base_currency, cross_rate, money, stored_rate,
    supported_currencies, user_company,
)


class ProtectedReferenceDeleteMixin:
    """
    Отказ вместо ошибки сервера, когда справочник ещё используется.

    Счёт получателя защищён от удаления на уровне базы (PROTECT), поэтому
    попытка убрать используемый счёт превращалась в 500-ю ошибку без
    объяснения. Показываем, сколько платежей на него ссылается.
    """

    protected_message = 'Запись используется и не может быть удалена.'

    def usage_count(self, instance):
        """
        Сколько записей ссылается на эту без защиты на уровне базы.

        Тип платежа связан с платежами через SET_NULL: удаление проходило и
        молча стирало тип у всех платежей графиков. Такие связи проверяем сами.
        """
        return 0

    def perform_destroy(self, instance):
        from django.db.models import ProtectedError
        from rest_framework.exceptions import ValidationError as DRFValidationError

        # Проверка «общесистемную запись меняет только администратор» живёт в
        # CompanyScopedReferenceMixin.perform_destroy, а этот метод стоит в MRO
        # раньше и её обходил — удалить общий тип мог любой с правом удаления
        ensure_editable = getattr(self, '_ensure_editable', None)
        if ensure_editable:
            ensure_editable(instance)
        used_by = self.usage_count(instance)
        if used_by:
            raise DRFValidationError({'detail': f'{self.protected_message} Связанных записей: {used_by}.'})

        try:
            instance.delete()
        except ProtectedError as error:
            used_by = len(getattr(error, 'protected_objects', []) or [])
            detail = self.protected_message
            if used_by:
                detail += f' Связанных записей: {used_by}.'
            raise DRFValidationError({'detail': detail}) from error


class FinanceSummaryView(APIView):
    permission_classes = [IsAuthenticated, ReportPermission]

    def get(self, request, *args, **kwargs):
        group_by = request.query_params.get('group_by', 'status')
        # Не «format»: этот параметр DRF забирает себе для выбора рендерера,
        # и ?format=excel отвечал 404 — выгрузка в Excel не работала
        export_format = request.query_params.get('export')

        # Date filters
        due_date_after = request.query_params.get('due_date_after')
        due_date_before = request.query_params.get('due_date_before')
        payment_date_after = request.query_params.get('payment_date_after')
        payment_date_before = request.query_params.get('payment_date_before')

        # Актуализируем просрочку до подсчёта витрин, иначе сумма зависит
        # от того, открывал ли кто-то сегодня список платежей
        refresh_overdue_payments_throttled(
            get_filtered_queryset(request.user, Payment.objects.all(), 'PAYMENT')
        )

        queryset = Payment.objects.all().select_related(
            'deal__property__building__project', 'responsible_employee'
        )
        # Фильтруем по разрешениям пользователя
        queryset = get_filtered_queryset(request.user, queryset, 'PAYMENT')

        if due_date_after:
            queryset = queryset.filter(due_date__gte=due_date_after)
        if due_date_before:
            queryset = queryset.filter(due_date__lte=due_date_before)
        if payment_date_after:
            queryset = queryset.filter(payment_date__gte=payment_date_after)
        if payment_date_before:
            queryset = queryset.filter(payment_date__lte=payment_date_before)

        # Просрочка считается только по действующим договорам: неоплаченный
        # остаток отменённой или расторгнутой сделки деньгами не станет,
        # а в витрине выглядел как долг клиента
        live = exclude_dead_deals(queryset)

        # Витрины считаются в разрезе валют: суммировать сумы с долларами
        # в одно число нельзя — цифра получалась бессмысленной
        widgets_rows = live.values('currency').annotate(
            overdue_sum=Sum('amount', filter=Q(status=Payment.PaymentStatus.OVERDUE)),
            paid_sum=Sum('amount', filter=Q(status=Payment.PaymentStatus.PAID)),
        ).order_by('currency')
        widgets_data = {
            'by_currency': [
                {
                    'currency': row['currency'],
                    'overdue_sum': row['overdue_sum'] or 0,
                    'paid_sum': row['paid_sum'] or 0,
                }
                for row in widgets_rows
            ]
        }
        # Те же витрины, приведённые к валюте сделок компании по курсу на дату
        # события: просрочка — на дату платежа по графику, оплата — на дату оплаты
        company = user_company(request.user)
        to_base = Converter(company_base_currency(company), company)
        widgets_data['in_base'] = {
            'currency': to_base.target,
            'overdue_sum': to_base.total(live.filter(status=Payment.PaymentStatus.OVERDUE)
                                         .values_list('amount', 'currency', 'due_date')),
            'paid_sum': to_base.total(live.filter(status=Payment.PaymentStatus.PAID)
                                      .values_list('amount', 'currency', 'payment_date')),
        }
        widgets_data['in_base']['missing_rates'] = sorted(to_base.missing)

        if group_by == 'status':
            summary = queryset.values('status', 'currency').annotate(
                total_amount=Sum('amount')).order_by('-total_amount')
            data_for_df = [
                {'Status': item['status'], 'Currency': item['currency'], 'Total Amount': item['total_amount']}
                for item in summary
            ]

        elif group_by == 'project':
            summary = queryset.values('deal__property__building__project__name', 'currency').annotate(
                total_amount=Sum('amount')).order_by('-total_amount')
            data_for_df = [{'Project': item['deal__property__building__project__name'] or "N/A",
                            'Currency': item['currency'],
                            'Total Amount': item['total_amount']} for item in summary]

        elif group_by == 'manager':
            summary = queryset.values('responsible_employee__first_name', 'responsible_employee__last_name',
                                      'responsible_employee__username', 'currency').annotate(
                total_amount=Sum('amount')).order_by('-total_amount')
            data_for_df = []
            for item in summary:
                full_name = f"{item['responsible_employee__first_name']} {item['responsible_employee__last_name']}".strip()
                data_for_df.append({
                    'Manager': full_name or item['responsible_employee__username'] or "N/A",
                    'Currency': item['currency'],
                    'Total Amount': item['total_amount'],
                })

        else:
            return Response({"error": "Invalid group_by parameter"}, status=status.HTTP_400_BAD_REQUEST)

        if export_format == 'excel':
            df = pd.DataFrame(data_for_df)
            response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            response['Content-Disposition'] = f'attachment; filename=finance_summary_{group_by}.xlsx'
            excel_ready(df).to_excel(response, index=False)
            return response

        response_data = {
            'summary': data_for_df,
            'widgets': widgets_data
        }

        return Response(response_data)


class PaymentListView(PeopleOptionsMixin, ExcelExportMixin, generics.ListAPIView):
    """
    Список платежей — постранично и без сборки объектов моделей.

    Раздел отдавал все платежи разом: на проде это несколько тысяч строк и
    около 3,6 с ожидания ответа, причём база отвечала за 40 мс, а остальное
    уходило на создание шести объектов модели на каждую строку. Теперь:

    * клиент запрашивает страницу (`?page=1&page_size=50`) — за раз
      сериализуется полсотни строк вместо нескольких тысяч;
    * строки собираются из `values()` (см. payment_rows.py), без объектов;
    * сортировка — на стороне сервера (`?ordering=`), поэтому щелчок по
      заголовку столбца сортирует все платежи выборки, а не только страницу.

    Запрос без `page` по-прежнему отдаёт список целиком (см.
    OptionalPageNumberPagination) — на случай старых клиентов и выгрузок.

    `?export=excel` — тот же отбор и та же сортировка файлом
    (apps/finances/exports.py).
    """
    export_table = PAYMENTS_EXPORT
    # ?people=options — кружки ответственных (apps/people_filter.py)
    people_field = 'responsible_employee'

    # Сериализатор не используется при сборке ответа и нужен только схеме:
    # список собирается в list() из values()
    serializer_class = PaymentRowSerializer
    permission_classes = [IsAuthenticated, PaymentPermission]
    filterset_class = PaymentFilter
    filter_backends = [DjangoFilterBackend, drf_filters.OrderingFilter]
    # По каким столбцам разрешено сортировать. Имена совпадают с полями
    # таблицы на экране, кроме клиента и типа платежа — у них сортировка
    # по названию, а не по идентификатору
    ordering_fields = ['id', 'amount', 'due_date', 'status', 'payment_date',
                       'client__full_name', 'payment_type__name', 'deal_id']
    # Порядок по умолчанию — как в модели, но с id вторым ключом: без него
    # платежи с одной датой могли повторяться и пропадать между страницами
    ordering = ['-due_date', '-id']

    def get_queryset(self):
        # Автоматически обновляем статусы просроченных платежей (только в рамках доступных пользователю)
        refresh_overdue_payments_throttled(
            get_filtered_queryset(self.request.user, Payment.objects.all(), 'PAYMENT')
        )

        # select_related здесь не нужен: values() в payment_rows подтягивает
        # нужные колонки связанных таблиц своими JOIN-ами
        queryset = Payment.objects.all()
        # Фильтруем по разрешениям пользователя
        return get_filtered_queryset(self.request.user, queryset, 'PAYMENT')

    def list(self, request, *args, **kwargs):
        exported = self.people_response(request) or self.export_response(request)
        if exported is not None:
            return exported
        queryset = self.filter_queryset(self.get_queryset())
        rows = payment_row_values(queryset)
        page = self.paginate_queryset(rows)
        if page is not None:
            return self.get_paginated_response(format_payment_rows(page))
        return Response(format_payment_rows(rows))


class PaymentTotalsView(generics.GenericAPIView):
    """
    Итоги под отфильтрованным списком платежей: план, оплачено, остаток.

    В «Финансах» 774 платежа и ни одной суммы под таблицей: бухгалтер
    отбирал платежи фильтрами и складывал их на калькуляторе. Итоги
    считаются по тем же фильтрам, что и сам список, поэтому цифра под
    таблицей всегда относится к тому, что на экране.

    Считается **по валютам**: складывать сумы с долларами в одно число
    нельзя. Дополнительно отдаётся итог, приведённый к валюте сделок
    компании по курсу на дату события (срок по графику — для плана и
    остатка, дата оплаты — для оплаченного), как в сводной вкладке.

    «Остаток» — это то, чего ещё ждут: «К оплате» и «Просрочен».
    Отменённые, возвращённые и платежи к возврату в остаток не входят,
    иначе остаток расторгнутого договора снова выглядел бы как долг.
    """

    serializer_class = PaymentSerializer
    permission_classes = [IsAuthenticated, PaymentPermission]
    filterset_class = PaymentFilter
    # Итог — одно число по всей выборке, страницами он не отдаётся
    pagination_class = None

    def get_queryset(self):
        return get_filtered_queryset(self.request.user, Payment.objects.all(), 'PAYMENT')

    def get(self, request, *args, **kwargs):
        # Просрочка актуализируется до подсчёта: иначе итог «просрочено»
        # зависел бы от того, открывал ли кто-то сегодня список платежей
        refresh_overdue_payments_throttled(
            get_filtered_queryset(request.user, Payment.objects.all(), 'PAYMENT')
        )
        queryset = self.filter_queryset(self.get_queryset())

        is_paid = Q(status=Payment.PaymentStatus.PAID)
        is_overdue = Q(status=Payment.PaymentStatus.OVERDUE)
        is_awaited = Q(status__in=Payment.UNPAID_STATUSES)

        rows = queryset.values('currency').annotate(
            count=Count('id'),
            total_sum=Sum('amount'),
            paid_sum=Sum('amount', filter=is_paid),
            remaining_sum=Sum('amount', filter=is_awaited),
            overdue_sum=Sum('amount', filter=is_overdue),
        ).order_by('currency')

        by_currency = [
            {
                'currency': row['currency'],
                'count': row['count'],
                'total_sum': row['total_sum'] or 0,
                'paid_sum': row['paid_sum'] or 0,
                'remaining_sum': row['remaining_sum'] or 0,
                'overdue_sum': row['overdue_sum'] or 0,
            }
            for row in rows
        ]

        company = user_company(request.user)
        to_base = Converter(company_base_currency(company), company)
        in_base = {
            'currency': to_base.target,
            'count': sum(row['count'] for row in by_currency),
            'total_sum': to_base.total(queryset.values_list('amount', 'currency', 'due_date')),
            'paid_sum': to_base.total(
                queryset.filter(is_paid).values_list('amount', 'currency', 'payment_date')
            ),
            'remaining_sum': to_base.total(
                queryset.filter(is_awaited).values_list('amount', 'currency', 'due_date')
            ),
            'overdue_sum': to_base.total(
                queryset.filter(is_overdue).values_list('amount', 'currency', 'due_date')
            ),
        }
        in_base['missing_rates'] = sorted(to_base.missing)

        return Response({'by_currency': by_currency, 'in_base': in_base})


class PaymentEditPermission(PaymentPermission):
    """POST на отметку возврата — это EDIT, а не ADD (как и у сделок)"""

    def _get_action_from_method(self, method):
        if method == 'POST':
            return 'EDIT'
        return super()._get_action_from_method(method)


class PaymentMarkAsReturnedView(APIView):
    permission_classes = [IsAuthenticated, PaymentEditPermission]

    def post(self, request, pk, *args, **kwargs):
        payment = get_object_or_404(Payment, pk=pk)
        # Проверяем доступ к этому платежу (scope-фильтрация)
        if not can_user_perform_action(request.user, 'EDIT', 'PAYMENT', obj=payment):
            return Response(
                {"error": "У вас нет доступа к этому платежу."},
                status=status.HTTP_403_FORBIDDEN
            )
        if payment.status == Payment.PaymentStatus.TO_BE_RETURNED:
            with transaction.atomic():
                payment.status = Payment.PaymentStatus.RETURNED
                payment.save()
                PaymentLog.objects.create(
                    payment=payment,
                    user=request.user,
                    action="Платеж отмечен как возвращенный."
                )
                self._release_property_if_settled(payment, request.user)
            return Response(PaymentSerializer(payment).data, status=status.HTTP_200_OK)
        return Response(
            {"error": "Платеж не может быть отмечен как возвращенный."},
            status=status.HTTP_400_BAD_REQUEST
        )

    @staticmethod
    def _release_property_if_settled(payment, user):
        """
        Освобождает объект расторгнутой сделки, когда возвращён последний платёж.

        До этого момента объект намеренно остаётся занятым: продавать квартиру,
        по которой ещё не рассчитались с прежним клиентом, нельзя.

        Это тот самый отказ по договору, после которого объект должен выйти
        в продажу **по новой цене**. Поэтому освобождение идёт через общую
        функцию занятости: она переносит ожидающую цену и активирует
        следующую бронь из очереди. Дописывать перенос цены здесь отдельно
        нельзя — именно так и теряется повышение прайса.
        """
        from apps.deals.booking import resettle_property

        deal = payment.deal
        if not deal or deal.status != Deal.DealStatus.TERMINATED:
            return
        if deal.payments.filter(status=Payment.PaymentStatus.TO_BE_RETURNED).exists():
            return

        property_obj = Property.objects.select_for_update().select_related(
            'building__project'
        ).get(pk=deal.property_id)
        following = resettle_property(
            property_obj, actor=user,
            reason=f"все платежи по расторгнутой сделке №{deal.id} возвращены",
        )
        action = "Все платежи возвращены — объект освобождён и снова доступен для продажи."
        if following is not None:
            action = (f"Все платежи возвращены — объект перешёл к следующей брони "
                      f"в очереди (№{following.id}).")
        DealLog.objects.create(deal=deal, user=user, action=action)


class PaymentTypeListView(CompanyScopedReferenceMixin, generics.ListCreateAPIView):
    queryset = PaymentType.objects.all()
    serializer_class = PaymentTypeSerializer
    permission_classes = [IsAuthenticated, PaymentTypePermission]


class BeneficiaryAccountListView(generics.ListCreateAPIView):
    serializer_class = BeneficiaryAccountSerializer
    permission_classes = [IsAuthenticated, BeneficiaryAccountPermission]

    def get_queryset(self):
        # Счета своей компании и общесистемные: без них менеджер не находил
        # в графике платежей счёт, заведённый администратором для всех
        return with_shared_records(
            self.request.user,
            BeneficiaryAccount.objects.all(),
            'BENEFICIARY_ACCOUNT'
        )

    def perform_create(self, serializer):
        # Системный администратор выбирает компанию счёта или делает его общим
        serializer.save(company=company_for_new_record(self.request), created_by=self.request.user)


class SchedulePermission(permissions.BasePermission):
    """
    Доступ к графику платежей: права на платежи **или** на сделки.

    График — это платежи, и бухгалтеру нужно их править, не имея права
    менять условия сделки. Проверка только по ресурсу PAYMENT не годится
    в обратную сторону: менеджер собирает график сам, а отдельного права
    на платежи у него может не быть.
    """

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        return (can_user_perform_action(user, 'EDIT', 'PAYMENT')
                or can_user_perform_action(user, 'ADD', 'PAYMENT')
                or can_user_perform_action(user, 'EDIT', 'DEAL'))


class DealPaymentScheduleCreateView(APIView):
    """
    Создаёт или обновляет график платежей сделки.

    Принимает список платежей — или объект ``{"payments": [...],
    "reason": "..."}``, когда правка требует причины. Строки с существующим
    `id` обновляются на месте, поэтому отметки об оплате и фактические даты
    не теряются при правке графика. Строки без `id` создаются заново,
    отсутствующие в запросе — удаляются. Удалить платёж, по которому уже
    прошли деньги, нельзя.

    Права: ``EDIT PAYMENT`` **или** ``EDIT DEAL``. Бухгалтеру нужно править
    график, не имея права менять условия сделки, — раньше проверялось
    только право на сделку, и бухгалтер был заблокирован.

    График правится **в любом статусе сделки**, включая отменённую и
    расторгнутую: по таким договорам идут возвраты и перерасчёты, а
    запрет означал, что исправить ошибку в графике уже нельзя. Для
    отменённой и расторгнутой сделки обязательна причина — она попадает
    в журнал сделки.
    """
    permission_classes = [IsAuthenticated, SchedulePermission]

    # Статусы, которые отражают реальное движение денег: такие платежи
    # нельзя молча удалить или сбросить при пересборке графика.
    PROTECTED_STATUSES = (
        Payment.PaymentStatus.PAID,
        Payment.PaymentStatus.TO_BE_RETURNED,
        Payment.PaymentStatus.RETURNED,
    )
    # Статусы сделки, в которых правка графика требует причины в журнале
    REASON_REQUIRED_STATUSES = (Deal.DealStatus.CANCELLED, Deal.DealStatus.TERMINATED)

    def post(self, request, deal_pk, *args, **kwargs):
        try:
            deal = Deal.objects.select_related('client', 'property').get(pk=deal_pk)
        except Deal.DoesNotExist:
            return Response({"error": "Сделка не найдена."}, status=status.HTTP_404_NOT_FOUND)

        # График — это платежи, поэтому права на платежи достаточно. Право
        # на сделку тоже подходит: менеджер собирает график сам
        if not (can_user_perform_action(request.user, 'EDIT', 'PAYMENT', obj=deal)
                or can_user_perform_action(request.user, 'EDIT', 'DEAL', obj=deal)):
            return Response({"error": "У вас нет доступа к графику платежей этой сделки."},
                            status=status.HTTP_403_FORBIDDEN)

        payments_data = request.data
        reason = ''
        if isinstance(payments_data, dict):
            reason = str(payments_data.get('reason') or '').strip()
            payments_data = payments_data.get('payments')
        if not isinstance(payments_data, list) or not all(isinstance(p, dict) for p in payments_data):
            return Response({"error": "Ожидается список платежей."}, status=status.HTTP_400_BAD_REQUEST)

        if deal.status in self.REASON_REQUIRED_STATUSES and not reason:
            return Response({
                "error": (
                    f"Сделка {deal.get_status_display().lower()} — для правки графика "
                    f"укажите причину: она записывается в журнал сделки."
                )
            }, status=status.HTTP_400_BAD_REQUEST)

        if not deal.contract_price:
            return Response({"error": "Для создания графика необходимо указать 'Стоимость по договору' в сделке."},
                            status=status.HTTP_400_BAD_REQUEST)

        existing_payments = {p.id: p for p in deal.payments.all()}

        # График хранится в валюте сделки. Строки можно вводить в любой
        # поддерживаемой валюте компании — при сохранении они пересчитываются
        # по курсу на сегодня, а введённая сумма и курс запоминаются.
        # Проведённые платежи не пересчитываются: деньги по ним уже учтены.
        company = deal.company or user_company(request.user)
        allowed = set(supported_currencies(company)) | {deal.currency}
        on_date = timezone.localdate()
        prepared, converted = [], []
        # Допустимое расхождение из-за округления: по копейке валюты ввода на
        # каждую пересчитанную строку. Доллар делится только до цента, а цент —
        # это больше сотни сумов, поэтому точную сумму договора в сумах
        # долларами набрать обычно нельзя.
        tolerance = Decimal(0)
        for index, row in enumerate(payments_data):
            row = dict(row)
            entered_currency = str(row.get('currency') or deal.currency).upper()
            try:
                # str() обязателен: Decimal(float) даёт двоичный «хвост»,
                # из-за которого корректная сумма не сходится со стоимостью по договору
                entered_amount = Decimal(str(row.get('amount', 0)))
            except (InvalidOperation, TypeError):
                return Response({"error": "Некорректная сумма платежа."}, status=status.HTTP_400_BAD_REQUEST)
            if entered_currency not in allowed:
                return Response({
                    "error": (
                        f"Валюта {entered_currency} не входит в поддерживаемые валюты компании "
                        f"({', '.join(sorted(allowed))})."
                    )
                }, status=status.HTTP_400_BAD_REQUEST)

            instance = existing_payments.get(row.get('id'))
            settled = instance is not None and instance.status in self.PROTECTED_STATUSES
            entered = None
            if entered_currency != deal.currency and not settled:
                try:
                    rate = cross_rate(entered_currency, deal.currency, on_date, company)
                except RateUnavailable as error:
                    return Response({"error": str(error)}, status=status.HTTP_400_BAD_REQUEST)
                entered = (money(entered_amount), entered_currency, stored_rate(rate))
                row['amount'] = str(money(entered_amount * rate))
                row['currency'] = deal.currency
                converted.append(index)
                tolerance += max(CENT, CENT * rate)
            else:
                row['currency'] = entered_currency
                # Строка, которую при правке графика не меняли, сохраняет
                # исходный ввод: иначе правка одного платежа стирала бы у
                # остальных сведения о том, что их вносили в долларах
                if (instance is not None and instance.entered_currency
                        and entered_currency == instance.currency
                        and money(entered_amount) == instance.amount):
                    entered = (instance.entered_amount, instance.entered_currency, instance.entered_rate)
            prepared.append((row, entered))

        total_amount = sum((Decimal(str(row['amount'])) for row, _ in prepared), Decimal(0))

        # Сумма пересчитанных строк расходится со стоимостью договора на
        # округление (см. tolerance). Такой хвост относим на последнюю
        # пересчитанную строку — график в валюте сделки сходится точно.
        difference = deal.contract_price - total_amount
        if difference and converted and abs(difference) <= tolerance:
            row, _ = prepared[converted[-1]]
            row['amount'] = str(Decimal(row['amount']) + difference)
            total_amount = deal.contract_price

        # Проведённый платёж в другой валюте (из графика до пересчётов) нельзя
        # сложить с остальными как одно число
        mixed = sorted({row['currency'] for row, _ in prepared} - {deal.currency})
        if mixed:
            return Response({
                "error": (
                    f"В графике есть проведённые платежи в валюте {', '.join(mixed)}, "
                    f"а договор — в {deal.currency}. Отмените оплату по ним и пересоберите график."
                )
            }, status=status.HTTP_400_BAD_REQUEST)

        if total_amount != deal.contract_price:
            return Response({
                "error": f"Сумма платежей ({total_amount} {deal.currency}) не совпадает "
                         f"со стоимостью по договору ({deal.contract_price} {deal.currency})."
            }, status=status.HTTP_400_BAD_REQUEST)

        submitted_id_list = [p.get('id') for p in payments_data if p.get('id') in existing_payments]
        if len(submitted_id_list) != len(set(submitted_id_list)):
            # Иначе одна строка перезаписала бы другую и график сошёлся бы не на всю сумму
            return Response({"error": "Один и тот же платёж передан в графике дважды."},
                            status=status.HTTP_400_BAD_REQUEST)

        submitted_ids = set(submitted_id_list)
        removed_payments = [p for pid, p in existing_payments.items() if pid not in submitted_ids]

        # Проведённые платежи из графика убрать нельзя — сначала отменяется оплата
        blocked = [p for p in removed_payments if p.status in self.PROTECTED_STATUSES]
        if blocked:
            details = "; ".join(
                f"{p.amount} {p.currency} от {p.due_date} ({p.get_status_display()})" for p in blocked
            )
            return Response({
                "error": (
                    f"Нельзя удалить из графика платежи, по которым уже прошли деньги: {details}. "
                    f"Сначала отмените оплату по ним."
                )
            }, status=status.HTTP_400_BAD_REQUEST)

        payment_company = deal.company
        if not payment_company and hasattr(request.user, 'profile') and request.user.profile.company:
            payment_company = request.user.profile.company

        # Ответственный за платежи — менеджер сделки. Без этого поле оставалось
        # пустым всегда, и отчёт по менеджерам показывал одну строку «N/A».
        responsible_employee = deal.created_by or request.user

        created_count = 0
        updated_count = 0
        resulting_payments = []

        with transaction.atomic():
            for payment_data, entered in prepared:
                instance = existing_payments.get(payment_data.get('id'))
                serializer = PaymentSerializer(instance=instance, data=payment_data)
                serializer.is_valid(raise_exception=True)
                due_date = serializer.validated_data.get('due_date')

                if instance is None:
                    payment = serializer.save(
                        deal=deal,
                        client=deal.client,
                        created_by=request.user,
                        company=payment_company,
                        responsible_employee=responsible_employee,
                        status=resolve_unpaid_status(due_date),
                    )
                    created_count += 1
                else:
                    # Проведённый платёж сохраняет свой статус и дату фактической оплаты.
                    # Для непроведённого пересчитываем «К оплате»/«Просрочен» по новому сроку.
                    new_status = instance.status
                    if instance.status not in self.PROTECTED_STATUSES:
                        new_status = resolve_unpaid_status(due_date)
                    payment = serializer.save(
                        deal=deal,
                        client=deal.client,
                        company=payment_company,
                        responsible_employee=instance.responsible_employee or responsible_employee,
                        status=new_status,
                    )
                    updated_count += 1

                # Исходный ввод храним только у пересчитанных строк; строка,
                # введённая сразу в валюте сделки, его сбрасывает
                if instance is None or instance.status not in self.PROTECTED_STATUSES:
                    payment.entered_amount, payment.entered_currency, payment.entered_rate = (
                        entered if entered else (None, '', None)
                    )
                    payment.save(update_fields=['entered_amount', 'entered_currency', 'entered_rate'])

                resulting_payments.append(PaymentSerializer(payment).data)

            for payment in removed_payments:
                if payment.booking_id:
                    # Взнос за бронь не удаляется вместе со строкой графика:
                    # это отдельный платёж брони, по которому могли ждать
                    # деньги до сделки. Он лишь выходит из графика сделки
                    payment.deal = None
                    payment.save(update_fields=['deal', 'updated_at'])
                    DealLog.objects.create(
                        deal=deal,
                        user=request.user,
                        action=(
                            f"Взнос по брони №{payment.booking_id} на {payment.amount} "
                            f"{payment.currency} выведен из графика сделки, но сохранён "
                            f"как платёж брони."
                        )
                    )
                    continue
                # Логи платежа удаляются каскадом, поэтому переносим суть
                # в журнал сделки — иначе история правки графика теряется
                DealLog.objects.create(
                    deal=deal,
                    user=request.user,
                    action=(
                        f"Из графика удалён платёж на {payment.amount} {payment.currency} "
                        f"со сроком {payment.due_date} (статус — {payment.get_status_display()})."
                    )
                )
                payment.delete()

            # Статус сделки сохранением графика больше не меняется. Раньше
            # первый сохранённый график сам переводил бронь в работу, и
            # поправить график, не закрыв бронь, было нельзя: из 184 броней
            # ни у одной не было ни одной строки графика. Теперь бронь —
            # отдельная сущность, а сделка создаётся сразу «В работе».
            changes = []
            if created_count:
                changes.append(f"добавлено {created_count}")
            if updated_count:
                changes.append(f"изменено {updated_count}")
            if removed_payments:
                changes.append(f"удалено {len(removed_payments)}")
            details = f" Платежей: {', '.join(changes)}." if changes else ""
            action = f"График платежей обновлен. Новая общая сумма: {total_amount}.{details}"
            if deal.status in self.REASON_REQUIRED_STATUSES:
                action += (f" Сделка {deal.get_status_display().lower()}, "
                           f"правка по причине: {reason}")
            elif reason:
                action += f" Причина правки: {reason}"
            DealLog.objects.create(deal=deal, user=request.user, action=action)

        return Response(resulting_payments, status=status.HTTP_201_CREATED)


class PaymentTypeDetailView(ProtectedReferenceDeleteMixin, CompanyScopedReferenceMixin,
                            generics.RetrieveUpdateDestroyAPIView):
    """Правка (название, план оплаты) и удаление типа платежа."""
    queryset = PaymentType.objects.all()
    serializer_class = PaymentTypeSerializer
    permission_classes = [IsAuthenticated, PaymentTypePermission]
    protected_message = (
        'Этот тип платежа есть в графиках платежей, поэтому удалить его нельзя: '
        'платежи потеряли бы тип. Переименуйте его или заведите новый.'
    )

    def usage_count(self, instance):
        return Payment.objects.filter(payment_type=instance).count()


class BeneficiaryAccountDetailView(ProtectedReferenceDeleteMixin, generics.RetrieveUpdateDestroyAPIView):
    """Правка (название, реквизиты) и удаление счёта получателя."""
    serializer_class = BeneficiaryAccountSerializer
    permission_classes = [IsAuthenticated, BeneficiaryAccountPermission]
    protected_message = (
        'По этому счёту получателя есть платежи, поэтому удалить его нельзя. '
        'Переименуйте его или заведите новый счёт, а этот оставьте для истории.'
    )

    def get_queryset(self):
        # Общие счета видны всем — иначе на попытку их изменить приходил
        # непонятный ответ «не найдено» вместо объяснения
        return with_shared_records(
            self.request.user,
            BeneficiaryAccount.objects.all(),
            'BENEFICIARY_ACCOUNT'
        )

    def _ensure_editable(self, instance):
        if instance.company_id is None and not is_admin(self.request.user):
            raise PermissionDenied(
                'Это общий счёт для всех компаний. Изменить или удалить его может только '
                'системный администратор.'
            )

    def perform_update(self, serializer):
        self._ensure_editable(serializer.instance)
        if is_admin(self.request.user) and 'company' in self.request.data:
            serializer.save(company=company_for_new_record(self.request))
        else:
            serializer.save()


class PaymentDetailView(generics.RetrieveUpdateAPIView):
    """
    View для обновления данных по конкретному платежу.
    Используется для проставления/отмены даты оплаты.
    """
    queryset = Payment.objects.all()
    permission_classes = [IsAuthenticated, PaymentPermission]

    def get_queryset(self):
        queryset = Payment.objects.select_related('client', 'deal', 'payment_type').all()
        return get_filtered_queryset(self.request.user, queryset, 'PAYMENT')

    def get_serializer_class(self):
        if self.request.method == 'GET':
            return PaymentDetailSerializer
        return PaymentSerializer

    def perform_update(self, serializer):
        instance_before_update = self.get_object()
        validated = serializer.validated_data
        new_payment_date = validated.get('payment_date')
        was_paid = bool(instance_before_update.payment_date)
        actions = []

        # Проверяем, было ли поле payment_date в запросе
        if 'payment_date' in validated:
            # Случай: ПЛАТЕЖ ОТМЕЧЕН КАК ОПЛАЧЕННЫЙ
            if new_payment_date and not was_paid:
                serializer.instance.status = Payment.PaymentStatus.PAID
                actions.append(f"Платеж отмечен как оплаченный. Дата оплаты: {new_payment_date}.")

            # Случай: ОПЛАТА ОТМЕНЕНА
            elif new_payment_date is None and was_paid:
                serializer.instance.status = resolve_unpaid_status(instance_before_update.due_date)
                actions.append(f"Оплата отменена. Предыдущая дата: {instance_before_update.payment_date}.")

            # Случай: ДАТУ ОПЛАТЫ ИСПРАВИЛИ. Деньги пришли 25-го, а в системе
            # стояло 30-е, потому что отметка оплаты всегда ставила «сегодня».
            # Правка такой даты раньше не попадала в журнал вообще: по журналу
            # нельзя было понять, что оплату передвинули на другой день
            elif new_payment_date and was_paid and new_payment_date != instance_before_update.payment_date:
                actions.append(
                    f"Дата фактической оплаты изменена с "
                    f"{instance_before_update.payment_date} на {new_payment_date}."
                )

        # Остальные правки платежа (вид оплаты, счёт, сумма, срок) тоже идут
        # в журнал: кто и что поменял, было видно только по дате оплаты
        for field in ('method', 'amount', 'due_date', 'beneficiary_account', 'payment_type'):
            if field not in validated:
                continue
            old_value, new_value = getattr(instance_before_update, field), validated[field]
            if old_value != new_value:
                actions.append(format_field_change(Payment, field, old_value, new_value))

        instance = serializer.save()

        for action in actions:
            PaymentLog.objects.create(
                payment=instance,
                user=self.request.user,
                action=action
            )
        if actions:
            self._log_full_payment(instance, self.request.user)
        if bool(instance.payment_date) != was_paid and instance.deal_id:
            # Первая оплата по договору — заявка «Успешная», снятая — снова «Купил»
            from apps.crm.funnel import on_deal_changed
            on_deal_changed(instance.deal, user=self.request.user)

    @staticmethod
    def _log_full_payment(payment, user):
        """
        Отмечает в журнале сделки момент, когда график оплачен полностью.

        Статус сделки при этом не меняется: успешное закрытие по-прежнему
        требует подписей обеих сторон. Но факт полной оплаты раньше нигде
        не фиксировался, и понять его можно было только вручную сверив график.
        """
        deal = payment.deal
        if not deal or deal.status != Deal.DealStatus.IN_PROGRESS:
            return
        if deal.payments.exclude(status=Payment.PaymentStatus.PAID).exists():
            return
        already_logged = DealLog.objects.filter(
            deal=deal, action__startswith='График платежей оплачен полностью'
        ).exists()
        if already_logged:
            return
        DealLog.objects.create(
            deal=deal,
            user=user,
            action=(
                'График платежей оплачен полностью. '
                'Для закрытия сделки осталось загрузить подписи сторон.'
            )
        )