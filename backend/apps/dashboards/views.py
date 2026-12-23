"""
API настраиваемого дашборда.

* ``GET  /api/dashboard/catalog/`` — что сотруднику можно вывести на
  дашборд (наборы, списки, встроенные доски, шаблоны компании), с подписями
  на его языке. Наборы без права на раздел в каталог не попадают.
* ``GET/PUT/DELETE /api/dashboard/layout/`` — доски сотрудника; DELETE
  возвращает доски по умолчанию для его ролей.
* ``POST /api/dashboard/widget/`` — данные одного виджета по его настройке
  и фильтрам доски. Запрос только читает; POST — потому что настройка
  вложенная.
* ``/api/dashboard/templates/`` — доски-образцы компании для ролей.
  Видят все, у кого есть дашборд; создают и меняют — администраторы и
  роли с правом «Дашборд: редактирование» уровня компании.
"""

from __future__ import annotations

from django.db.models import Q
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.realty.models import Project
from apps.table_export import pick_lang
from permissions.models import Role
from permissions.permissions import DashboardPermission, ReportPermission

from .catalog import DATASETS, SECTIONS
from .conversion import ConversionError, build_items, build_report, clean_thresholds, load_thresholds
from .conversion import excel_response as conversion_excel
from .config import clean_board, clean_boards, clean_title, clean_widget, list_query, metric_query
from .engine import PERIODS, dataset_available, make_context, run, text
from .lists import LISTS, list_available, run_list
from .models import ConversionSettings, DashboardLayout, DashboardTemplate
from .presets import PRESETS, board_for_user, default_boards, is_admin, preset_board, widget_available
from .reports import ReportError, available_datasets, build_table, excel_response, quick_reports


def can_manage_templates(user) -> bool:
    if is_admin(user):
        return True
    profile = getattr(user, 'profile', None)
    if profile is None:
        return False
    return any(profile.has_permission_for_action('EDIT', 'DASHBOARD', scope) for scope in ('SYSTEM', 'COMPANY'))


def can_edit_conversion(user) -> bool:
    """Пороги общие на компанию — нужно право «Отчёты: редактирование» её уровня."""
    if is_admin(user):
        return True
    profile = getattr(user, 'profile', None)
    return profile is not None and any(
        profile.has_permission_for_action('EDIT', 'REPORT', scope) for scope in ('SYSTEM', 'COMPANY'))


def user_company_id(user):
    return getattr(getattr(user, 'profile', None), 'company_id', None)


def describe_dataset(dataset, lang, ctx):
    dimensions = []
    for dim in dataset.all_dimensions():
        entry = {'key': dim.key, 'title': text(dim.title, lang), 'kind': dim.kind, 'filterable': bool(dim.choices)}
        if dim.choices:
            entry['choices'] = [
                {'value': value, 'label': text(title, lang), 'color': color}
                for value, title, color in dim.choices(ctx.as_dict())
            ]
        dimensions.append(entry)
    return {
        'key': dataset.key, 'section': dataset.section,
        'title': text(dataset.title, lang), 'description': text(dataset.description, lang),
        'link': dataset.link, 'snapshot': dataset.snapshot,
        'has_project': dataset.project is not None,
        'owner_title': text(dataset.owner_title, lang) if dataset.owner else None,
        'measures': [{'key': m.key, 'title': text(m.title, lang), 'kind': m.kind, 'additive': m.additive}
                     for m in dataset.measures],
        'dimensions': dimensions,
        'date_fields': [{'key': d.key, 'title': text(d.title, lang)} for d in dataset.date_fields],
    }


def describe_list(item, lang):
    return {
        'key': item.key, 'section': item.section, 'title': text(item.title, lang),
        'description': text(item.description, lang), 'chart': item.chart,
        'has_period': item.has_period, 'default_period': item.default_period,
        'has_mine': item.has_mine, 'mine_default': item.mine_default,
        'options': {key: [{'value': value, 'label': text(title, lang)} for value, title in choices]
                    for key, choices in item.options.items()},
    }


def describe_template(template, user):
    return {
        'id': template.pk, 'name': template.name, 'order': template.order,
        'roles': list(template.roles.values_list('pk', flat=True)),
        'board': board_for_user(template.board, user),
        'widgets_total': len(template.board.get('widgets', [])),
    }


def company_templates(user):
    company_id = user_company_id(user)
    qs = DashboardTemplate.objects.prefetch_related('roles')
    return qs.filter(company_id=company_id) if company_id else qs.filter(company__isnull=True)


def visible_projects(user):
    from apps.realty.views import _filter_by_company_scope
    projects = _filter_by_company_scope(user, Project.objects.all(), 'company', 'PROJECT')
    return [{'id': p.pk, 'name': p.name} for p in projects.order_by('name').only('id', 'name')]


class DashboardView(APIView):
    permission_classes = [IsAuthenticated, DashboardPermission]


class CatalogView(DashboardView):
    """Каталог дашборда: наборы, списки, доски и шаблоны, доступные сотруднику."""

    def get(self, request):
        user = request.user
        lang = pick_lang(request)
        ctx = make_context(user, lang)
        datasets = [describe_dataset(d, lang, ctx) for d in DATASETS if dataset_available(user, d)]
        lists = [describe_list(item, lang) for item in LISTS if list_available(user, item)]
        presets = []
        for key, preset in PRESETS.items():
            available = sum(1 for w in preset['widgets'] if widget_available(user, w))
            if available:
                presets.append({'key': key, 'title': text(preset['title'], lang),
                                'description': text(preset['description'], lang), 'widgets': available})
        manage = can_manage_templates(user)
        roles = []
        if manage:
            company_id = user_company_id(user)
            role_qs = Role.objects.filter(is_active=True)
            if company_id:
                role_qs = role_qs.filter(Q(companies__isnull=True) | Q(companies=company_id))
            roles = [{'id': r.pk, 'name': r.name} for r in role_qs.distinct().order_by('name')]
        return Response({
            'sections': [{'key': k, 'title': text(v, lang)} for k, v in SECTIONS.items()],
            'datasets': datasets,
            'lists': lists,
            'periods': [{'key': k, 'title': text(v, lang)} for k, v in PERIODS.items()],
            'presets': presets,
            'templates': [describe_template(t, user) for t in company_templates(user)],
            'can_manage_templates': manage,
            'roles': roles,
            'projects': visible_projects(user),
            'currency': ctx.converter.target,
        })


class LayoutView(DashboardView):
    """Доски сотрудника: чтение, сохранение, возврат досок по умолчанию."""

    def get(self, request):
        layout = DashboardLayout.objects.filter(user=request.user).first()
        if layout and layout.boards:
            boards = clean_boards(layout.boards)
            active = layout.active_board if any(b['id'] == layout.active_board for b in boards) else boards[0]['id']
            return Response({'boards': boards, 'active': active, 'is_default': False})
        boards = default_boards(request.user)
        return Response({'boards': boards, 'active': boards[0]['id'] if boards else '', 'is_default': True})

    def put(self, request):
        boards = clean_boards(request.data.get('boards'))
        if not boards:
            return Response({'detail': 'boards required'}, status=status.HTTP_400_BAD_REQUEST)
        active = str(request.data.get('active') or '')
        if not any(b['id'] == active for b in boards):
            active = boards[0]['id']
        DashboardLayout.objects.update_or_create(
            user=request.user, defaults={'boards': boards, 'active_board': active},
        )
        return Response({'boards': boards, 'active': active, 'is_default': False})

    def delete(self, request):
        DashboardLayout.objects.filter(user=request.user).delete()
        return self.get(request)


class PresetBoardView(DashboardView):
    """Встроенная доска для добавления: собирается под права сотрудника."""

    def get(self, request, key):
        if key not in PRESETS:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(preset_board(key, request.user))


class WidgetDataView(DashboardView):
    """Данные одного виджета по его настройке и фильтрам доски."""

    def post(self, request):
        widget = clean_widget(request.data.get('widget'))
        if widget is None:
            return Response({'error': 'invalid'}, status=status.HTTP_400_BAD_REQUEST)
        board_raw = request.data.get('board') if isinstance(request.data.get('board'), dict) else {}
        board = clean_board(dict(board_raw, widgets=[]))
        if not widget_available(request.user, widget):
            return Response({'error': 'no_access'})
        ctx = make_context(request.user, pick_lang(request))
        if widget['type'] == 'list':
            return Response(run_list(list_query(widget, board), ctx))
        return Response(run(metric_query(widget, board), ctx))


def _template_roles(user, ids):
    if not isinstance(ids, list):
        return []
    ids = [i for i in ids if isinstance(i, int)]
    qs = Role.objects.filter(pk__in=ids, is_active=True)
    company_id = user_company_id(user)
    if company_id:
        qs = qs.filter(Q(companies__isnull=True) | Q(companies=company_id))
    return list(qs.distinct())


class TemplateListView(DashboardView):
    """Шаблоны досок компании для ролей: список и создание."""

    def get(self, request):
        return Response([describe_template(t, request.user) for t in company_templates(request.user)])

    def post(self, request):
        if not can_manage_templates(request.user):
            return Response(status=status.HTTP_403_FORBIDDEN)
        board = clean_board(request.data.get('board'))
        name = str(request.data.get('name') or '').strip()[:120]
        if board is None or not board['widgets'] or not name:
            return Response({'detail': 'name and board required'}, status=status.HTTP_400_BAD_REQUEST)
        board['title'] = clean_title(board.get('title')) or name
        template = DashboardTemplate.objects.create(
            company_id=user_company_id(request.user), name=name, board=board,
            order=int(request.data.get('order') or 0) if str(request.data.get('order') or '0').isdigit() else 0,
            created_by=request.user,
        )
        template.roles.set(_template_roles(request.user, request.data.get('roles')))
        return Response(describe_template(template, request.user), status=status.HTTP_201_CREATED)


class TemplateDetailView(DashboardView):
    """Шаблон досок компании: изменение названия, ролей, доски и удаление."""

    def _get(self, request, pk):
        return company_templates(request.user).filter(pk=pk).first()

    def patch(self, request, pk):
        if not can_manage_templates(request.user):
            return Response(status=status.HTTP_403_FORBIDDEN)
        template = self._get(request, pk)
        if template is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if 'name' in request.data:
            name = str(request.data.get('name') or '').strip()[:120]
            if name:
                template.name = name
        if 'board' in request.data:
            board = clean_board(request.data.get('board'))
            if board and board['widgets']:
                template.board = board
        template.save()
        if 'roles' in request.data:
            template.roles.set(_template_roles(request.user, request.data.get('roles')))
        return Response(describe_template(template, request.user))

    def delete(self, request, pk):
        if not can_manage_templates(request.user):
            return Response(status=status.HTTP_403_FORBIDDEN)
        template = self._get(request, pk)
        if template is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        template.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- Отчёты на данных дашборда (раздел «Отчёты») ------------------------------

class ReportCatalogView(APIView):
    """
    ``GET /api/reports/catalog/`` — наборы данных, быстрые отчёты, периоды и
    проекты для конструктора отчётов. Только наборы разделов, которые
    сотрудник видит (как на дашборде); сам раздел — по праву «Отчёты».
    """
    permission_classes = [IsAuthenticated, ReportPermission]

    def get(self, request):
        user = request.user
        lang = pick_lang(request)
        ctx = make_context(user, lang, scope='REPORT')
        return Response({
            'sections': [{'key': k, 'title': text(v, lang)} for k, v in SECTIONS.items()],
            'datasets': [describe_dataset(d, lang, ctx) for d in available_datasets(user)],
            'quick': quick_reports(user, lang),
            'periods': [{'key': k, 'title': text(v, lang)} for k, v in PERIODS.items()],
            'projects': visible_projects(user),
            'currency': ctx.converter.target,
        })


class ReportTableView(APIView):
    """
    ``GET /api/reports/table/?dataset=…&group_by=…&split=…&measure=…&period=…``
    — таблица отчёта; с ``export=excel`` — тот же отчёт файлом.
    Набор, к разделу которого нет права, — ``403``.
    """
    permission_classes = [IsAuthenticated, ReportPermission]

    def get(self, request):
        lang = pick_lang(request)
        params = request.query_params
        try:
            table = build_table(request.user, params, lang)
        except ReportError as error:
            code = str(error)
            return Response({'error': code}, status=status.HTTP_403_FORBIDDEN if code == 'no_access'
                            else status.HTTP_400_BAD_REQUEST)
        if params.get('export') == 'excel':
            title = (params.get('title') or '').strip()[:120] or table['dataset_title']
            project_name = None
            if params.get('project'):
                project_name = next((p['name'] for p in visible_projects(request.user)
                                     if str(p['id']) == str(params.get('project'))), None)
            return excel_response(table, title, lang, project_name)
        return Response(table)


class ConversionReportView(APIView):
    """
    ``GET /api/reports/conversion/?period=…&from=…&to=…&people=3,7,none&compare=prev|year`` —
    отчёты «Конверсия» и «Звонки по сотрудникам» (одни данные, два вида).
    С ``export=excel&kind=conversion|calls`` — тот же отчёт файлом.
    """
    permission_classes = [IsAuthenticated, ReportPermission]

    def get(self, request):
        lang = pick_lang(request)
        ctx = make_context(request.user, lang, scope='REPORT').as_dict()
        report = build_report(ctx, request.query_params)
        if request.query_params.get('export') == 'excel':
            kind = 'calls' if request.query_params.get('kind') == 'calls' else 'conversion'
            return conversion_excel(report, kind, lang)
        report['can_edit_thresholds'] = can_edit_conversion(request.user)
        return Response(report)


class ConversionSettingsView(APIView):
    """``PUT /api/reports/conversion/settings/`` — пороги цветов конверсий компании."""
    permission_classes = [IsAuthenticated]

    def put(self, request):
        if not can_edit_conversion(request.user):
            return Response(status=status.HTTP_403_FORBIDDEN)
        try:
            thresholds = clean_thresholds(request.data.get('thresholds'))
        except ConversionError as error:
            return Response({'error': str(error)}, status=status.HTTP_400_BAD_REQUEST)
        company_id = user_company_id(request.user)
        ConversionSettings.objects.update_or_create(
            # Доли закрытых для сотрудника разделов он не видит — их пороги не трогаем
            company_id=company_id, defaults={'thresholds': {**load_thresholds(company_id), **thresholds}, 'updated_by': request.user},
        )
        return Response({'thresholds': load_thresholds(company_id)})


class ConversionItemsView(APIView):
    """
    ``GET /api/reports/conversion/items/?metric=visits&user=12|none&period=…`` —
    записи, из которых сложилось число в отчёте.
    """
    permission_classes = [IsAuthenticated, ReportPermission]

    def get(self, request):
        lang = pick_lang(request)
        ctx = make_context(request.user, lang, scope='REPORT').as_dict()
        try:
            return Response(build_items(ctx, request.query_params))
        except ConversionError as error:
            code = str(error)
            return Response({'error': code}, status=status.HTTP_403_FORBIDDEN if code == 'no_access'
                            else status.HTTP_400_BAD_REQUEST)
