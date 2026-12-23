from django.db import transaction
from django.utils import timezone
from apps.finances.currency import Converter, company_base_currency, money, user_company
from rest_framework import generics
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from drf_spectacular.utils import extend_schema
from .models import Client, Application, ClientLog, RejectionReason, ApplicationLog, Meeting, MeetingLog, ClientFile, ApplicationStatus, ClientAccessLog
from .access_log import record_client_access
from .serializers import (
    ClientDetailSerializer, ClientRowSerializer,
    ApplicationListSerializer, ApplicationDetailSerializer,
    PublicApplicationSerializer, RejectionReasonSerializer, MeetingSerializer, ClientFileSerializer,
    ApplicationStatusSerializer
)
from .filters import ClientFilter, ApplicationFilter, MeetingFilter
# Формулировка записи журнала — общая для всех разделов
from apps.common import excel_ready, local_stamp
from apps.common import format_field_change as _format_change
from django.contrib.auth.models import User
from .serializers import UserSerializer
from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser
from datetime import timedelta
from django.db.models import BooleanField, Case, Count, F, Q, Value, When
import calendar

from apps.deals.contracting import contracted_deals
from apps.deals.models import Deal
from apps.finances.models import Payment
from apps.finances.services import (
    RECEIVED, exclude_booking_fees, exclude_dead_deals, refresh_overdue_payments_throttled,
)
import pandas as pd
from django.http import HttpResponse
from permissions.permissions import (
    ClientPermission, ApplicationPermission, MeetingPermission, 
    ReportPermission, DashboardPermission, SettingsPermission, UserPermission,
    HasPartnerCreateApplicationScope, ApplicationStatusPermission
)
from permissions.reference_scope import company_for_new_record
from permissions.backends import get_filtered_queryset, get_user_max_scope, can_user_perform_action
from permissions.reference_scope import CompanyScopedReferenceMixin
from apps.table_export import ExcelExportMixin
from apps.people_filter import PeopleOptionsMixin
from .exports import APPLICATIONS_EXPORT, CLIENTS_EXPORT, MEETINGS_EXPORT
from .funnel import LEAD_FIELDS, after_status_change, on_meeting_saved
from .models import LeadOption
from .transfer import after_transfer


class SoftDeleteMixin:
    """
    Удаление скрывает запись, но оставляет её в базе.

    Физическое удаление уносило с собой и журнал изменений (CASCADE),
    поэтому восстановить, кто и что делал с заявкой или встречей, было нельзя.
    Удалённые записи пропадают из выдачи; посмотреть их можно запросом
    с ``?include_deleted=true``.
    """

    log_model = None
    log_field = None

    def filter_deleted(self, queryset):
        if self.request.query_params.get('include_deleted') == 'true':
            return queryset
        return queryset.filter(is_deleted=False)

    def perform_destroy(self, instance):
        instance.soft_delete(user=self.request.user)
        if self.log_model and self.log_field:
            self.log_model.objects.create(
                **{self.log_field: instance},
                user=self.request.user,
                action="Запись удалена (перемещена в удалённые)."
            )


# Разрезы сводки по происхождению заявки: столбец отчёта → поле заявки.
# Кампания показывается вместе с источником: одна и та же идёт сразу в
# Instagram и Facebook, а сравнивают именно площадки
SOURCE_GROUPS = {
    'source': {'Source': 'source'},
    'lead_source': {'Lead Source': 'lead_source__name', 'Source': 'source'},
    'campaign': {'Campaign': 'precise_source__name', 'Lead Source': 'lead_source__name'},
}
SOURCE_OUTCOMES = {
    'Junk': Application.ApplicationStatusChoices.JUNK,
    'Rejected': Application.ApplicationStatusChoices.REJECTED,
    'Won': Application.ApplicationStatusChoices.CLOSED_WON,
}


class ApplicationSummaryView(APIView):
    permission_classes = [IsAuthenticated, ReportPermission]

    def get(self, request, *args, **kwargs):
        group_by = request.query_params.get('group_by', 'created_by')
        # Не «format»: этот параметр DRF забирает себе для выбора рендерера,
        # и ?format=excel отвечал 404 — выгрузка в Excel не работала
        export_format = request.query_params.get('export')
        days_since_update = request.query_params.get('days_since_update', 7)
        created_at_after = request.query_params.get('created_at_after')
        created_at_before = request.query_params.get('created_at_before')

        try:
            days_since_update = int(days_since_update)
        except (ValueError, TypeError):
            days_since_update = 7

        # Удалённые заявки в отчёт не попадают
        queryset = Application.objects.filter(is_deleted=False).select_related('created_by', 'client')
        # Фильтруем по разрешениям пользователя с учётом scope отчёта
        report_scope = get_user_max_scope(request.user, 'REPORT')
        queryset = get_filtered_queryset(request.user, queryset, 'APPLICATION', max_scope=report_scope)

        if created_at_after:
            queryset = queryset.filter(created_at__date__gte=created_at_after)
        if created_at_before:
            queryset = queryset.filter(created_at__date__lte=created_at_before)

        forgotten_applications_count = queryset.filter(
            updated_at__lt=timezone.now() - timedelta(days=days_since_update)
        ).count()

        if group_by == 'created_by':
            summary = queryset.values(
                'created_by__first_name', 'created_by__last_name', 'created_by__username'
            ).annotate(
                total_applications=Count('id')
            ).order_by('-total_applications')

            data_for_df = []
            for item in summary:
                full_name = f"{item['created_by__first_name']} {item['created_by__last_name']}".strip()
                data_for_df.append({
                    'User': full_name or item['created_by__username'] or "System",
                    'Total Applications': item['total_applications'],
                })

        elif group_by == 'status':
            summary = queryset.order_by().values('status').annotate(total_applications=Count('id')).order_by('-total_applications')
            data_for_df = [{'Status': item['status'], 'Total Applications': item['total_applications']} for item in
                           summary]

        elif group_by == 'project':
            summary = queryset.order_by().values('interested_projects__name').annotate(total_applications=Count('id')).order_by(
                '-total_applications')
            data_for_df = [{'Project': item['interested_projects__name'] or "N/A",
                            'Total Applications': item['total_applications']} for item in summary]

        elif group_by in SOURCE_GROUPS:
            # Число заявок само по себе о рекламе ничего не говорит: рядом
            # показываем, сколько из них оказались нецелевыми и сколько закрыто успешно
            groups = SOURCE_GROUPS[group_by]
            summary = queryset.order_by().values(*groups.values()).annotate(
                total_applications=Count('id'), **{
                    key: Count('id', filter=Q(status=code)) for key, code in SOURCE_OUTCOMES.items()
                },
            ).order_by('-total_applications')
            data_for_df = [
                {title: item[field] or 'N/A' for title, field in groups.items()}
                | {'Total Applications': item['total_applications']}
                | {key: item[key] for key in SOURCE_OUTCOMES}
                for item in summary
            ]

        else:
            return Response({"error": "Invalid group_by parameter"}, status=status.HTTP_400_BAD_REQUEST)

        if export_format == 'excel':
            df = pd.DataFrame(data_for_df)
            response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            response['Content-Disposition'] = f'attachment; filename=application_summary_{group_by}.xlsx'
            excel_ready(df).to_excel(response, index=False)
            return response

        response_data = {
            'summary': data_for_df,
            'forgotten_count': forgotten_applications_count
        }

        return Response(response_data)


class MeetingSummaryView(APIView):
    permission_classes = [IsAuthenticated, ReportPermission]

    def get(self, request, *args, **kwargs):
        group_by = request.query_params.get('group_by', 'executor')
        # Не «format»: этот параметр DRF забирает себе для выбора рендерера,
        # и ?format=excel отвечал 404 — выгрузка в Excel не работала
        export_format = request.query_params.get('export')

        # Get date filters from query params
        planned_date_after = request.query_params.get('planned_date_after')
        planned_date_before = request.query_params.get('planned_date_before')
        actual_date_after = request.query_params.get('actual_date_after')
        actual_date_before = request.query_params.get('actual_date_before')

        # Удалённые встречи в отчёт не попадают
        queryset = Meeting.objects.filter(is_deleted=False).select_related(
            'executor', 'interested_building__project', 'client'
        )
        # Фильтруем по разрешениям пользователя с учётом scope отчёта
        report_scope = get_user_max_scope(request.user, 'REPORT')
        queryset = get_filtered_queryset(request.user, queryset, 'MEETING', max_scope=report_scope)

        # Встречи, заведённые системой при регистрации клиента, — не работа
        # менеджера. Пока они попадали в отчёт, у каждого было ровно столько
        # «состоявшихся встреч», сколько заведённых клиентов.
        if request.query_params.get('include_auto') != 'true':
            queryset = queryset.filter(is_auto_created=False)

        # Apply date filters
        if planned_date_after:
            queryset = queryset.filter(planned_date__date__gte=planned_date_after)
        if planned_date_before:
            queryset = queryset.filter(planned_date__date__lte=planned_date_before)
        if actual_date_after:
            queryset = queryset.filter(actual_date__date__gte=actual_date_after)
        if actual_date_before:
            queryset = queryset.filter(actual_date__date__lte=actual_date_before)

        # Calculate overdue meetings from the filtered queryset
        overdue_meetings_count = queryset.filter(
            status=Meeting.MeetingStatus.NEW,
            planned_date__lt=timezone.now()
        ).count()

        if group_by == 'executor':
            summary = queryset.values(
                'executor__username', 'executor__first_name', 'executor__last_name'
            ).annotate(
                total_meetings=Count('id'),
                new_meetings=Count('id', filter=Q(status=Meeting.MeetingStatus.NEW)),
                completed_meetings=Count('id', filter=Q(status=Meeting.MeetingStatus.COMPLETED)),
                cancelled_meetings=Count('id', filter=Q(status=Meeting.MeetingStatus.CANCELLED)),
            ).order_by('-total_meetings')

            data_for_df = []
            for item in summary:
                full_name = f"{item['executor__first_name']} {item['executor__last_name']}".strip()
                data_for_df.append({
                    'Executor': full_name or item['executor__username'] or "System",
                    'Total Meetings': item['total_meetings'],
                    'New Meetings': item['new_meetings'],
                    'Completed Meetings': item['completed_meetings'],
                    'Cancelled Meetings': item['cancelled_meetings'],
                })

        elif group_by == 'project':
            summary = queryset.values(
                'interested_building__project__name'
            ).annotate(
                total_meetings=Count('id'),
                new_meetings=Count('id', filter=Q(status=Meeting.MeetingStatus.NEW)),
                completed_meetings=Count('id', filter=Q(status=Meeting.MeetingStatus.COMPLETED)),
                cancelled_meetings=Count('id', filter=Q(status=Meeting.MeetingStatus.CANCELLED)),
            ).order_by('-total_meetings')

            data_for_df = []
            for item in summary:
                data_for_df.append({
                    'Project': item['interested_building__project__name'] or "N/A",
                    'Total Meetings': item['total_meetings'],
                    'New Meetings': item['new_meetings'],
                    'Completed Meetings': item['completed_meetings'],
                    'Cancelled Meetings': item['cancelled_meetings'],
                })

        elif group_by == 'status':
            summary = queryset.values(
                'status'
            ).annotate(
                total_meetings=Count('id')
            ).order_by('-total_meetings')

            data_for_df = []
            for item in summary:
                data_for_df.append({
                    'Status': item['status'],
                    'Total Meetings': item['total_meetings']
                })

        else:
            return Response({"error": "Invalid group_by parameter"}, status=status.HTTP_400_BAD_REQUEST)

        if export_format == 'excel':
            df = pd.DataFrame(data_for_df)
            response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            response['Content-Disposition'] = f'attachment; filename=meeting_summary_{group_by}.xlsx'
            excel_ready(df).to_excel(response, index=False)
            return response

        response_data = {
            'summary': data_for_df,
            'overdue_count': overdue_meetings_count
        }

        return Response(response_data)


class DashboardAnalyticsView(APIView):
    permission_classes = [IsAuthenticated, DashboardPermission]

    def get(self, request, *args, **kwargs):
        today = timezone.localdate()
        start_of_month = today.replace(day=1)

        # Определяем scope дашборда — он ограничивает видимость данных
        dashboard_scope = get_user_max_scope(request.user, 'DASHBOARD')

        # KPIs - фильтруем по разрешениям с учётом scope дашборда
        clients_qs = get_filtered_queryset(request.user, Client.objects.all(), 'CLIENT', max_scope=dashboard_scope)
        apps_qs = get_filtered_queryset(request.user, Application.objects.filter(is_deleted=False), 'APPLICATION', max_scope=dashboard_scope)
        deals_qs = get_filtered_queryset(request.user, Deal.objects.all(), 'DEAL', max_scope=dashboard_scope)
        payments_qs = get_filtered_queryset(request.user, Payment.objects.all(), 'PAYMENT', max_scope=dashboard_scope)
        meetings_qs = get_filtered_queryset(request.user, Meeting.objects.filter(is_deleted=False), 'MEETING', max_scope=dashboard_scope)
        
        new_clients_today = clients_qs.filter(created_at__date=today).count()
        new_applications_today = apps_qs.filter(created_at__date=today).count()
        end_of_month = start_of_month.replace(day=calendar.monthrange(today.year, today.month)[1])

        # Клиенты, у которых сейчас есть сделка «В работе», — та же работа, что
        # отчёт по сотрудникам показывает в контрактации
        clients_in_progress = deals_qs.filter(
            status=Deal.DealStatus.IN_PROGRESS
        ).order_by().values('client').distinct().count()

        # Контрактация за месяц — сколько клиенты согласились заплатить: сделки
        # «В работе» и «Успешно закрыта» по дате договора (то же правило, что в
        # отчётах план-факт). Раньше здесь были только закрытые сделки («Продажи
        # за месяц»), и договоры без внесённых подписей в цифру не попадали
        contracted_this_month = contracted_deals(deals_qs, start_of_month, end_of_month)
        # Суммы сделок и платежей могут быть в разных валютах: приводим их к
        # валюте сделок компании по курсу на дату события (договора, платежа).
        # Раньше числа в сумах и долларах складывались в одно и подписывались «у.е.»
        company = user_company(request.user)
        to_base = Converter(company_base_currency(company), company)
        contracting_rows = list(contracted_this_month.values_list(
            'contract_price', 'currency', 'contracted_on',
            'created_by', 'created_by__first_name', 'created_by__last_name',
        ))
        monthly_contracting = to_base.total(
            (price, currency, contracted_on) for price, currency, contracted_on, *_ in contracting_rows
        )
        # Поступления за месяц — сколько клиенты реально заплатили (оплаченные
        # платежи по дате оплаты), как «Поступления» в отчётах. Взносы по
        # броням сюда не входят: бронь — не договор, и в отчётах план-факт
        # таких платежей нет (там выборка идёт по сделке). Иначе дашборд и
        # отчёт за один и тот же месяц расходились бы
        paid_this_month = payments_qs.filter(
            RECEIVED,
            payment_date__range=[start_of_month, end_of_month],
        )
        monthly_receipts = to_base.total(
            exclude_booking_fees(paid_this_month).values_list('amount', 'currency', 'payment_date')
        )
        # Взносы по броням показываются отдельной строкой
        booking_fees = to_base.total(
            paid_this_month.filter(booking__isnull=False, deal__isnull=True)
            .values_list('amount', 'currency', 'payment_date')
        )
        # Актуализируем просрочку, иначе цифра зависит от того, открывал ли
        # кто-то сегодня раздел «Финансы»
        refresh_overdue_payments_throttled(payments_qs)
        # Берём тот же признак, что и витрина «Финансы»: раньше дашборд
        # добавлял сюда ещё и PENDING, и две цифры просрочки не сходились.
        # Платежи отменённых и расторгнутых сделок в просрочку не входят:
        # по расторгнутому договору денег не ждут, а его неоплаченный
        # остаток раздувал цифру просрочки на дашборде
        overdue_payments = to_base.total(exclude_dead_deals(payments_qs).filter(
            status=Payment.PaymentStatus.OVERDUE
        ).values_list('amount', 'currency', 'due_date'))

        # Charts - используем отфильтрованный queryset
        # .order_by() сбрасывает Meta.ordering, иначе created_at попадает в GROUP BY и дублирует строки
        application_statuses = apps_qs.order_by().values('status').annotate(count=Count('id'))
        application_sources = apps_qs.order_by().values(
            'source', lead_source_name=F('lead_source__name'),
        ).annotate(count=Count('id')).order_by('-count')

        # Динамика заявок по дням за неделю. График с таким названием на дашборде
        # был, но рисовал распределение по статусам — то есть отвечал на другой вопрос.
        week_start = today - timedelta(days=6)
        per_day_rows = apps_qs.filter(created_at__date__gte=week_start).order_by().values(
            'created_at__date'
        ).annotate(count=Count('id'))
        counts_by_day = {row['created_at__date']: row['count'] for row in per_day_rows}
        applications_per_day = [
            {
                'date': (week_start + timedelta(days=offset)).isoformat(),
                'count': counts_by_day.get(week_start + timedelta(days=offset), 0),
            }
            for offset in range(7)
        ]

        # Рейтинг менеджеров — по контрактации месяца, суммы приведены к одной валюте
        by_manager = {}
        for price, currency, contracted_on, user_id, first_name, last_name in contracting_rows:
            if not user_id:
                continue
            entry = by_manager.setdefault(user_id, {
                'first_name': first_name or '', 'last_name': last_name or '', 'total_sales': 0,
            })
            entry['total_sales'] += to_base(price, currency, contracted_on)
        top_managers = sorted(by_manager.values(), key=lambda e: e['total_sales'], reverse=True)[:5]
        for entry in top_managers:
            entry['total_sales'] = money(entry['total_sales'])

        # Ближайшие встречи: назначенные на сегодня и дальше.
        # Сравнение поля с датой (`planned_date__gte=today`) Django считал
        # за наивное время и предупреждал: встречи раннего утра попадали
        # в выборку не по местному времени. `__date` сравнивает календарные
        # даты в часовом поясе компании.
        upcoming_meetings = meetings_qs.filter(
            planned_date__date__gte=today,
            status=Meeting.MeetingStatus.NEW
        ).select_related('client').order_by('planned_date')[:5]

        data = {
            'kpi': {
                'newClientsToday': new_clients_today,
                'newApplicationsToday': new_applications_today,
                'clientsInProgress': clients_in_progress,
                'monthlyContracting': monthly_contracting,
                'monthlyReceipts': monthly_receipts,
                # Взносы по броням за месяц: в контрактацию и план-факт они
                # не входят, поэтому стоят отдельной цифрой
                'bookingFees': booking_fees,
                'overduePayments': overdue_payments,
                # Валюта, в которой даны суммы, и валюты без курса (их суммы не учтены)
                'currency': to_base.target,
                'missingRates': sorted(to_base.missing),
            },
            'charts': {
                'applicationStatuses': list(application_statuses),
                'applicationSources': list(application_sources),
                'applicationsPerDay': applications_per_day,
            },
            'topManagers': list(top_managers),
            'upcomingMeetings': [
                {
                    'client': meeting.client.full_name,
                    'time': local_stamp(meeting.planned_date, '%Y-%m-%d %H:%M')
                } for meeting in upcoming_meetings
            ]
        }

        return Response(data)


class ClientFileView(APIView):
    permission_classes = [IsAuthenticated, ClientPermission]
    parser_classes = [MultiPartParser]

    def get(self, request, pk, format=None):
        # Проверяем доступ к клиенту через scope-фильтрацию
        client_qs = get_filtered_queryset(request.user, Client.objects.all(), 'CLIENT')
        if not client_qs.filter(pk=pk).exists():
            return Response({"error": "Клиент не найден или нет доступа."}, status=status.HTTP_404_NOT_FOUND)
        record_client_access(request, pk, ClientAccessLog.Section.FILES)
        files = ClientFile.objects.filter(client_id=pk)
        serializer = ClientFileSerializer(files, many=True)
        return Response(serializer.data)

    def post(self, request, pk, format=None):
        # Проверяем доступ к клиенту через scope-фильтрацию
        client_qs = get_filtered_queryset(request.user, Client.objects.all(), 'CLIENT')
        if not client_qs.filter(pk=pk).exists():
            return Response({"error": "Клиент не найден или нет доступа."}, status=status.HTTP_404_NOT_FOUND)
        file_serializer = ClientFileSerializer(data=request.data)
        if file_serializer.is_valid():
            file_serializer.save(client_id=pk, uploaded_by=request.user)
            return Response(file_serializer.data, status=status.HTTP_201_CREATED)
        else:
            return Response(file_serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class RejectionReasonListView(CompanyScopedReferenceMixin, generics.ListCreateAPIView):
    serializer_class = RejectionReasonSerializer
    queryset = RejectionReason.objects.filter(is_active=True)

    def get_permissions(self):
        # Причину указывает каждый, кто закрывает заявку. Пока список был
        # закрыт правом на «Настройки», у менеджера он был пуст, и отказ без
        # причины сервер не принимал
        if self.request.method == 'GET':
            return [IsAuthenticated()]
        return [IsAuthenticated(), SettingsPermission()]

    def get_queryset(self):
        queryset = super().get_queryset()
        reason_type = self.request.query_params.get('type')
        if reason_type:
            queryset = queryset.filter(reason_type=reason_type)
        return queryset


class ClientListView(PeopleOptionsMixin, ExcelExportMixin, generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated, ClientPermission]
    # ?export=excel — список с теми же фильтрами файлом (apps/crm/exports.py)
    export_table = CLIENTS_EXPORT
    # ?people=options — кружки менеджеров над списком (apps/people_filter.py)
    people_field = 'created_by'
    # Основной телефон берётся из связанных номеров: без prefetch список
    # клиентов делал отдельный запрос на каждую строку
    queryset = Client.objects.select_related('created_by').prefetch_related('phone_numbers').all()
    filterset_class = ClientFilter

    def get_queryset(self):
        queryset = super().get_queryset()
        # Архивные клиенты в общем списке не показываются
        if self.request.query_params.get('include_archived') != 'true':
            queryset = queryset.exclude(status=Client.ClientStatus.ARCHIVED)
        return get_filtered_queryset(self.request.user, queryset, 'CLIENT')

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return ClientDetailSerializer
        return ClientRowSerializer

    def perform_create(self, serializer):
        # Компания своя, но системный администратор может указать её явно
        # (`company` в запросе). Иначе его клиенты оседали в служебной
        # компании и рабочей компании были не видны
        client_instance = serializer.save(
            created_by=self.request.user, company=company_for_new_record(self.request))

        # Встреча при регистрации клиента больше не создаётся.
        # Регистрация карточки — не встреча: такие записи («Системой», с
        # плановой датой, равной моменту создания) копились сотнями,
        # искажали счётчик встреч и отчёт по встречам, а в «Ближайших
        # встречах» не показывались, потому что их дата всегда в прошлом.
        # Встречу назначает менеджер сам, в разделе «Встречи».

        ClientLog.objects.create(
            client=client_instance,
            user=self.request.user,
            action="Клиент создан."
        )


class ClientDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthenticated, ClientPermission]
    # Карточка клиента разворачивает его заявки, встречи и файлы. Встреча
    # внутри — это ещё и её клиент с телефонами, её журнал с авторами,
    # создатель, исполнитель и дом: без этих связей карточка клиента с
    # тридцатью встречами делала больше сотни запросов
    queryset = Client.objects.select_related('created_by').prefetch_related(
        'phone_numbers',
        'files',
        'applications__precise_source',
        'applications__lead_source',
        'applications__created_by',
        'meetings__client__phone_numbers',
        'meetings__logs__user',
        'meetings__creator',
        'meetings__executor',
        'meetings__interested_building',
    ).all()
    serializer_class = ClientDetailSerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.request.query_params.get('include_archived') != 'true':
            queryset = queryset.exclude(status=Client.ClientStatus.ARCHIVED)
        return get_filtered_queryset(self.request.user, queryset, 'CLIENT')

    def retrieve(self, request, *args, **kwargs):
        response = super().retrieve(request, *args, **kwargs)
        # Карточка содержит паспорт, ПИНФЛ и адрес: просмотр фиксируется
        record_client_access(request, self.kwargs['pk'], ClientAccessLog.Section.CARD)
        return response

    def perform_destroy(self, instance):
        """
        Клиент переводится в архив, а не удаляется.

        Физическое удаление уносило каскадом заявки, встречи, файлы и все
        журналы — вместе с историей работы по клиенту.
        """
        # По клиенту с незакрытой сделкой работа продолжается: спрятав его
        # карточку, менеджер потерял бы контакты и историю прямо посреди сделки
        from apps.deals.models import Booking, Deal
        from rest_framework.exceptions import ValidationError as DRFValidationError

        live_bookings = instance.bookings.filter(status__in=Booking.LIVE_STATUSES)
        if live_bookings.exists():
            numbers = ", ".join(f"№{booking.id}" for booking in live_bookings[:5])
            raise DRFValidationError({
                'detail': (
                    f'По клиенту есть брони: {numbers}. '
                    f'Сначала снимите их или оформите в сделку.'
                )
            })

        active_deals = instance.deals.filter(status=Deal.DealStatus.IN_PROGRESS)
        if active_deals.exists():
            numbers = ", ".join(f"№{deal.id}" for deal in active_deals[:5])
            raise DRFValidationError({
                'detail': (
                    f'По клиенту идут сделки: {numbers}. '
                    f'Сначала завершите, отмените или расторгните их.'
                )
            })

        instance.status = Client.ClientStatus.ARCHIVED
        instance.save(update_fields=['status', 'updated_at'])
        ClientLog.objects.create(
            client=instance,
            user=self.request.user,
            action="Клиент перемещён в архив."
        )

    def perform_update(self, serializer):
        old_instance = self.get_object()
        old_data = self.get_serializer(old_instance).data
        old_phones = sorted([p['phone_number'] for p in old_data.get('phone_numbers', [])])
        instance = serializer.save()
        new_data = self.get_serializer(instance).data
        new_phones = sorted([p['phone_number'] for p in new_data.get('phone_numbers', [])])
        changes = []
        skip_keys = {'updated_at', 'logs', 'applications', 'phone_numbers', 'meetings', 'id', 'created_at', 'created_by'}
        for key, value in old_data.items():
            if key not in skip_keys:
                new_value = new_data.get(key)
                if value != new_value:
                    changes.append(_format_change(Client, key, value, new_value))
        if old_phones != new_phones:
            old_phones_str = ", ".join(old_phones) or "пусто"
            new_phones_str = ", ".join(new_phones) or "пусто"
            changes.append(f"'Номера телефонов' изменено с '{old_phones_str}' на '{new_phones_str}'")
        if changes:
            action_text = "Данные клиента обновлены. " + "; ".join(changes)
            ClientLog.objects.create(
                client=instance,
                user=self.request.user,
                action=action_text
            )


def with_next_task(queryset):
    """
    Ближайшая незакрытая задача заявки и число таких задач.

    По ним доска заявок подписывает карточку: «Нет задач» и просроченная
    задача — красным, «Сегодня» — оранжевым. Считается подзапросами в том
    же запросе, что и список: по запросу на каждую карточку доска с сотней
    заявок открывалась бы заметно дольше.
    """
    from django.db.models import Count, OuterRef, Subquery
    from apps.tasks.models import Task

    open_tasks = Task.objects.filter(application=OuterRef('pk')).exclude(
        status__in=(Task.TaskStatus.COMPLETED, Task.TaskStatus.CANCELLED)
    )
    return queryset.annotate(
        next_task_deadline=Subquery(open_tasks.order_by('deadline').values('deadline')[:1]),
        open_tasks_count=Subquery(
            open_tasks.order_by().values('application').annotate(total=Count('id')).values('total')[:1]
        ),
    )


class ApplicationListView(PeopleOptionsMixin, ExcelExportMixin, generics.ListCreateAPIView):
    queryset = Application.objects.select_related('client', 'precise_source', 'lead_source', 'created_by').all()
    permission_classes = [IsAuthenticated, ApplicationPermission]
    filterset_class = ApplicationFilter
    # ?export=excel — список с теми же фильтрами файлом (apps/crm/exports.py)
    export_table = APPLICATIONS_EXPORT
    people_field = 'created_by'

    # Короче этого поиск по чужим заявкам не работает: по одной-двум буквам
    # находилась бы вся база
    FOREIGN_SEARCH_MIN = 3

    def get_queryset(self):
        # Удалённые заявки в списке не показываем
        queryset = super().get_queryset().filter(is_deleted=False)
        visible = get_filtered_queryset(self.request.user, queryset, 'APPLICATION')
        if self.request.method != 'GET':
            return visible
        return with_next_task(self._with_foreign(queryset, visible))

    def _with_foreign(self, queryset, visible):
        """
        К своим заявкам добавляет найденные поиском чужие.

        Менеджер, которому открыты только свои заявки, набирает телефон
        клиента и должен увидеть, что тот уже обращался и кто его ведёт, —
        иначе заведёт вторую карточку. Право отдельное («Поиск по чужим
        записям»); карточка чужой заявки не открывается, в выгрузку и в
        список менеджеров чужие заявки не попадают.
        """
        params = self.request.query_params
        search = params.get('search', '').strip()
        if len(search) < self.FOREIGN_SEARCH_MIN or params.get('export') or params.get('people'):
            return visible
        if not can_user_perform_action(self.request.user, 'SEARCH', 'APPLICATION'):
            return visible
        found = get_filtered_queryset(self.request.user, queryset, 'APPLICATION', action='SEARCH')
        own = visible.order_by().values('pk')
        return queryset.filter(Q(pk__in=own) | Q(pk__in=found.order_by().values('pk'))).annotate(
            is_foreign=Case(When(pk__in=own, then=Value(False)), default=Value(True),
                            output_field=BooleanField()))

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return ApplicationDetailSerializer
        return ApplicationListSerializer

    def perform_create(self, serializer):
        # Компания заявки — компания её клиента: заявка живёт там же, где
        # карточка. Прежде бралась из профиля автора, и заявка администратора
        # по клиенту другой компании уходила в его собственную
        client = serializer.validated_data.get('client')
        if client is None:
            client_id = serializer.validated_data.get('client_id')
            client = Client.objects.filter(pk=client_id).first() if client_id else None
        company = getattr(client, 'company', None) or company_for_new_record(self.request)
        # Всегда записываем created_by
        instance = serializer.save(created_by=self.request.user, company=company)

        # Логируем создание заявки
        ApplicationLog.objects.create(
            application=instance,
            user=self.request.user,
            action="Заявка создана."
        )
        after_status_change(instance, user=self.request.user)


class RejectionReasonDetailView(CompanyScopedReferenceMixin, generics.RetrieveUpdateAPIView):
    queryset = RejectionReason.objects.all()
    serializer_class = RejectionReasonSerializer
    permission_classes = [IsAuthenticated, SettingsPermission]


class ApplicationDetailView(SoftDeleteMixin, generics.RetrieveUpdateDestroyAPIView):
    # Карточка заявки разворачивает клиента целиком (с его заявками,
    # встречами и файлами) и свои встречи. Каждая встреча — это её клиент
    # с телефонами, журнал с авторами и справочники: без этих связей
    # карточка заявки делала около 150 запросов
    queryset = Application.objects.select_related(
        'client__created_by', 'rejection_reason', 'precise_source', 'lead_source', 'created_by',
    ).prefetch_related(
        'client__phone_numbers',
        'client__files',
        'client__applications__precise_source',
        'client__applications__lead_source',
        'client__applications__created_by',
        'client__meetings__client__phone_numbers',
        'client__meetings__logs__user',
        'client__meetings__creator',
        'client__meetings__executor',
        'client__meetings__interested_building',
        'meetings__client__phone_numbers',
        'meetings__logs__user',
        'meetings__creator',
        'meetings__executor',
        'meetings__interested_building',
    )
    serializer_class = ApplicationDetailSerializer
    permission_classes = [IsAuthenticated, ApplicationPermission]
    log_model = ApplicationLog
    log_field = 'application'

    def get_queryset(self):
        queryset = super().get_queryset()
        queryset = get_filtered_queryset(self.request.user, queryset, 'APPLICATION')
        return self.filter_deleted(queryset)

    def perform_update(self, serializer):
        old_instance = self.get_object()
        previous_responsible = old_instance.created_by
        old_data = self._journal_values(old_instance)
        with transaction.atomic():
            instance = serializer.save()
            new_data = self._journal_values(instance)
            changes = []
            # Источник и кампания в журнале — названием, а не номером записи
            skip_keys = {'updated_at', 'logs', 'logs_total', 'client', 'meetings', 'id', 'created_at', 'created_by',
                         'created_by_id', 'lead_source', 'precise_source', 'status_info', 'status_changed_at',
                         'missing_fields'}
            named = {'lead_source_name': 'lead_source', 'campaign': 'precise_source'}
            for key in old_data:
                if key not in skip_keys and old_data[key] != new_data[key]:
                    changes.append(_format_change(Application, named.get(key, key), old_data[key], new_data[key]))
            if changes:
                action_text = "Заявка обновлена. " + "; ".join(changes)
                ApplicationLog.objects.create(
                    application=instance,
                    user=self.request.user,
                    action=action_text
                )
            if instance.created_by != previous_responsible:
                after_transfer(instance, previous_responsible, instance.created_by, user=self.request.user)
            if instance.status != old_instance.status:
                after_status_change(instance, user=self.request.user)

    def _journal_values(self, application):
        """Значения карточки словами: этап и варианты меню — названиями, а не кодами."""
        data = dict(self.get_serializer(application).data)
        data['status'] = data['status_info']['name']
        names = dict(LeadOption.objects.filter(
            pk__in=[data[key] for key in LEAD_FIELDS if data[key]]).values_list('pk', 'name'))
        for key in LEAD_FIELDS:
            data[key] = names.get(data[key])
        if data['rejection_reason']:
            data['rejection_reason'] = data['rejection_reason']['name']
        return data


@extend_schema(
    tags=['Public API'],
    description='''
Создать заявку от партнёра.

**Требует API-ключ партнёра** в заголовке `X-API-Key` с разрешением CREATE_APPLICATION.

Создаёт нового клиента (если не существует по номеру телефона) и заявку.

Источник определяется по UTM-меткам: передайте `utm_source`, `utm_medium`,
`utm_campaign`, `utm_content`, `utm_term` либо адрес страницы целиком в `page_url`.
''',
    responses={
        201: {'description': 'Заявка успешно создана'},
        400: {'description': 'Ошибка валидации данных'},
        401: {'description': 'API-ключ отсутствует или недействителен'},
        403: {'description': 'API-ключ не имеет разрешения CREATE_APPLICATION'},
    }
)
class PublicApplicationCreateView(generics.CreateAPIView):
    """
    Публичный эндпоинт для создания заявок с сайтов партнёров.
    Требует валидный API-ключ с правом CREATE_APPLICATION.
    """
    serializer_class = PublicApplicationSerializer
    authentication_classes = []  # API-ключ проверяется в permission_classes
    permission_classes = [HasPartnerCreateApplicationScope]
    # Частоту запросов партнёра ограничивает его собственный ключ
    # (requests_per_minute / requests_per_day). Общий анонимный лимит
    # здесь снят: иначе настройки ключа не действовали бы — партнёр
    # упирался в 100 запросов в час независимо от того, что ему выдали.
    throttle_classes = []

    def create(self, request, *args, **kwargs):
        from .leads import register_lead

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # Определяем компанию из API-ключа партнёра
        partner_key = getattr(request, 'partner_api_key', None)
        partner_company = None
        if partner_key:
            # Порядок задаём явно, иначе при нескольких компаниях у ключа
            # заявки распределялись бы непредсказуемо
            partner_company = partner_key.companies.order_by('id').first()

        if partner_company is None:
            return Response(
                {'error': 'API-ключ не привязан ни к одной компании — заявку принять некуда.'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Поиск клиента по телефону и защита от повторной отправки формы —
        # общие для всех внешних источников, см. apps/crm/leads.py
        with transaction.atomic():
            result = register_lead(
                company=partner_company,
                phone_number=data.get('phone_number'),
                full_name=data.get('full_name', ''),
                source=data.get('source'),
                notes=data.get('notes', ''),
                utm=data,
                page_url=data.get('page_url', ''),
                via=f'через партнёрский API (партнёр: {partner_key.name})',
            )
            if not result.duplicate:
                # Кому отдать — решает очередь компании, как и для лидов Meta
                from apps.distribution.services import route_new
                route_new(result.application)

        return Response({'status': 'success'}, status=status.HTTP_201_CREATED)


# --- Views для Встреч ---
class MeetingListCreateView(PeopleOptionsMixin, ExcelExportMixin, generics.ListCreateAPIView):
    serializer_class = MeetingSerializer
    permission_classes = [IsAuthenticated, MeetingPermission]
    # Набор фильтров был описан, но к списку не подключён: исполнитель,
    # статус, период и поиск в разделе «Встречи» сервер пропускал, а
    # календарь получал все встречи сразу вместо одного месяца
    filterset_class = MeetingFilter
    export_table = MEETINGS_EXPORT
    people_field = 'executor'
    # ?people=options&field=creator — варианты «Кто назначил» в окне фильтров
    extra_people_fields = ('creator',)

    def get_queryset(self):
        client_id = self.request.query_params.get('client_id')
        # Телефон клиента в карточке встречи — тоже связанные номера,
        # поэтому они забираются одним запросом вместе со списком
        # logs__user — потому что MeetingSerializer отдаёт журнал изменений
        # каждой встречи: без этого список делал по запросу на встречу, плюс
        # по запросу на автора каждой записи журнала
        queryset = Meeting.objects.all().select_related(
            'client', 'creator', 'executor', 'interested_building'
        ).prefetch_related('client__phone_numbers', 'logs__user')
        if client_id:
            queryset = queryset.filter(client_id=client_id)
        # Удалённые встречи в списке не показываем
        queryset = queryset.filter(is_deleted=False)
        return get_filtered_queryset(self.request.user, queryset, 'MEETING')

    def perform_create(self, serializer):
        # Компания встречи — компания её клиента, как и у заявки.
        # Клиент приходит полем `client_id`, поэтому берём оба написания
        client = serializer.validated_data.get('client')
        if client is None:
            client_id = serializer.validated_data.get('client_id')
            client = Client.objects.filter(pk=client_id).first() if client_id else None
        company = getattr(client, 'company', None) or company_for_new_record(self.request)
        meeting = serializer.save(creator=self.request.user, company=company)
        # Заявка переходит на «Назначение встречи» (apps/crm/funnel.py)
        on_meeting_saved(meeting, user=self.request.user)


class MeetingDetailView(SoftDeleteMixin, generics.RetrieveUpdateDestroyAPIView):
    queryset = Meeting.objects.all()
    serializer_class = MeetingSerializer
    permission_classes = [IsAuthenticated, MeetingPermission]
    log_model = MeetingLog
    log_field = 'meeting'

    def get_queryset(self):
        queryset = super().get_queryset()
        queryset = get_filtered_queryset(self.request.user, queryset, 'MEETING')
        return self.filter_deleted(queryset)

    def perform_update(self, serializer):
        old_instance = self.get_object()
        tracked = ['status', 'planned_date', 'actual_date', 'executor',
                   'comment', 'result_comment', 'interested_building']
        before = {field: getattr(old_instance, field) for field in tracked}

        instance = serializer.save()

        # Раньше в журнал попадало безликое «Встреча обновлена» — по нему нельзя
        # было понять, что именно изменилось, в отличие от клиентов и заявок
        changes = []
        for field in tracked:
            new_value = getattr(instance, field)
            if before[field] != new_value:
                changes.append(_format_change(Meeting, field, before[field], new_value))

        action_text = "Встреча обновлена."
        if changes:
            action_text += " " + "; ".join(changes)
        MeetingLog.objects.create(
            meeting=instance,
            user=self.request.user,
            action=action_text
        )
        # Состоялась — «Пришёл», сорвалась — «Не пришёл в офис»
        on_meeting_saved(instance, user=self.request.user, previous_status=before['status'])


class ApplicationRestoreView(APIView):
    """Возвращает удалённую заявку в работу."""
    permission_classes = [IsAuthenticated, ApplicationPermission]

    def post(self, request, pk, *args, **kwargs):
        queryset = get_filtered_queryset(request.user, Application.objects.all(), 'APPLICATION')
        application = queryset.filter(pk=pk, is_deleted=True).first()
        if application is None:
            return Response(
                {'error': 'Удалённая заявка не найдена или недоступна.'},
                status=status.HTTP_404_NOT_FOUND
            )
        application.restore()
        ApplicationLog.objects.create(
            application=application,
            user=request.user,
            action="Заявка восстановлена из удалённых."
        )
        return Response(ApplicationDetailSerializer(application).data, status=status.HTTP_200_OK)


class MeetingRestoreView(APIView):
    """Возвращает удалённую встречу в работу."""
    permission_classes = [IsAuthenticated, MeetingPermission]

    def post(self, request, pk, *args, **kwargs):
        queryset = get_filtered_queryset(request.user, Meeting.objects.all(), 'MEETING')
        meeting = queryset.filter(pk=pk, is_deleted=True).first()
        if meeting is None:
            return Response(
                {'error': 'Удалённая встреча не найдена или недоступна.'},
                status=status.HTTP_404_NOT_FOUND
            )
        meeting.restore()
        MeetingLog.objects.create(
            meeting=meeting,
            user=request.user,
            action="Встреча восстановлена из удалённых."
        )
        return Response(MeetingSerializer(meeting).data, status=status.HTTP_200_OK)


class UserListView(generics.ListAPIView):
    queryset = User.objects.filter(is_active=True)
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated, UserPermission]

    def get_queryset(self):
        """Фильтрация пользователей по scope-разрешениям."""
        qs = super().get_queryset()
        user = self.request.user

        if user.is_superuser:
            return qs

        try:
            profile = user.profile
            if profile.is_system_admin:
                return qs

            if profile.has_permission_for_action('VIEW', 'USER', 'SYSTEM'):
                return qs
            if profile.has_permission_for_action('VIEW', 'USER', 'COMPANY') and profile.company:
                return qs.filter(profile__company=profile.company)
            if profile.has_permission_for_action('VIEW', 'USER', 'DEPARTMENT') and profile.department:
                return qs.filter(profile__department=profile.department)
            if profile.has_permission_for_action('VIEW', 'USER', 'OWN'):
                return qs.filter(id=user.id)
            return qs.none()
        except Exception:
            return qs.none()


# --- Views для статусов заявок ---
class ApplicationStatusListCreateView(CompanyScopedReferenceMixin, generics.ListCreateAPIView):
    """
    GET: Список всех статусов заявок (доступно всем авторизованным пользователям)
    POST: Создание нового статуса заявки (требует разрешение APPLICATION_STATUS)
    """
    queryset = ApplicationStatus.objects.all()
    serializer_class = ApplicationStatusSerializer

    def get_permissions(self):
        """
        Чтение списка статусов - для всех авторизованных.
        Создание - требует разрешение ApplicationStatusPermission.
        """
        if self.request.method == 'GET':
            return [IsAuthenticated()]
        return [IsAuthenticated(), ApplicationStatusPermission()]

    def get_queryset(self):
        # super() уже ограничил выборку компанией пользователя
        queryset = super().get_queryset()
        # Фильтр по активным статусам (опционально)
        is_active = self.request.query_params.get('is_active')
        if is_active is not None:
            queryset = queryset.filter(is_active=is_active.lower() == 'true')
        return queryset


class ApplicationStatusDetailView(CompanyScopedReferenceMixin, generics.RetrieveUpdateDestroyAPIView):
    """
    GET: Детали статуса заявки (доступно всем авторизованным пользователям)
    PUT/PATCH: Обновление статуса заявки (требует разрешение APPLICATION_STATUS)
    DELETE: Удаление статуса заявки (требует разрешение APPLICATION_STATUS)
    """
    queryset = ApplicationStatus.objects.all()
    serializer_class = ApplicationStatusSerializer

    def get_permissions(self):
        """
        Чтение статуса - для всех авторизованных.
        Редактирование/удаление - требует разрешение ApplicationStatusPermission.
        """
        if self.request.method == 'GET':
            return [IsAuthenticated()]
        return [IsAuthenticated(), ApplicationStatusPermission()]
