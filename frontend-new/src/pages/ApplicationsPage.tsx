// src/pages/ApplicationsPage.tsx
import { useState, useEffect } from 'react';
import {
  Box, Typography, Button, Dialog, DialogTitle, DialogContent, Link as MuiLink, Grid, TextField, Stack,
  FormControl, InputLabel, Select, MenuItem, Tabs, Tab, ToggleButton, ToggleButtonGroup, FormControlLabel, Checkbox,
  Alert, Snackbar
} from '@mui/material';
import ViewListIcon from '@mui/icons-material/ViewList';
import ViewKanbanIcon from '@mui/icons-material/ViewKanban';
import FilterBar from '../components/common/FilterBar';
import ExportButton from '../components/common/ExportButton';
import { asDate, buildChips, byId } from '../utils/filterChips';
import { useTranslation } from 'react-i18next';
import { applicationSourceLabel, translateApplicationStatus } from '../utils/translations';
import type { GridColDef } from '@mui/x-data-grid';
import ResponsiveDataView from '../components/common/ResponsiveDataView';
import type { MobileCardField } from '../components/common/MobileCardList';
import { useQuery, useQueryClient, keepPreviousData } from '@tanstack/react-query';
import { useDebouncedWatch } from '../hooks/useDebounce';
import { getApplications } from '../api/applications';
import type { ApplicationFilters, Application } from '../api/applications';
import { getLeadSources } from '../api/leadSources';
import { getApplicationStatuses } from '../api/settings';
import PeopleFilter from '../components/common/PeopleFilter';
import { joinPeople, peopleNames, splitPeople, usePeopleOptions } from '../hooks/usePeopleOptions';
import ApplicationForm from '../components/applications/ApplicationForm';
import { Link as RouterLink, useLocation, useNavigate } from 'react-router-dom';
import { useForm, Controller } from 'react-hook-form';
import ApplicationSummary from '../components/applications/ApplicationSummary';
import ApplicationsKanban from '../components/applications/ApplicationsKanban';
import { LocalizedDateField } from '../components/common/LocalizedDateField';
import { useAuthStore } from '../store/authStore';
import { hasPermission } from '../utils/permissions';
import { useIsMobile } from '../hooks/useMobile';
import DetailPanel from '../components/common/DetailPanel';
import TransferDialog from '../components/applications/TransferDialog';
import { LEAD_FIELDS, type LeadField } from '../api/leadOptions';
import { optionLabel, useLeadOptions } from '../hooks/useLeadOptions';
import SwapHorizIcon from '@mui/icons-material/SwapHoriz';
import LockIcon from '@mui/icons-material/LockOutlined';
import { useDetailOutlet } from '../hooks/useDetailOutlet';

// Доска или таблица. По умолчанию — доска; выбор пользователя запоминается,
// чтобы не переключать каждый раз
const VIEW_MODE_KEY = 'applications:viewMode';

interface TabPanelProps {
  children?: React.ReactNode;
  index: number;
  value: number;
}

function TabPanel(props: TabPanelProps) {
  const { children, value, index, ...other } = props;
  return (
    <div
      role="tabpanel"
      hidden={value !== index}
      {...other}
    >
      {value === index && (
        <Box sx={{ pt: 1.5, pb: 2 }}>
          {children}
        </Box>
      )}
    </div>
  );
}


// Название статуса — из справочника компании: у своих статусов («Думают»,
// «Недозвон») встроенного перевода нет, и в таблице был виден код
const getColumns = (
  t: (key: string) => string, statusNames: Map<string, string>, optionName: (id: number | null | undefined) => string,
): GridColDef[] => [
  {
    field: 'id',
    headerName: t('table.id'),
    width: 90,
    // Чужая заявка, найденная поиском: карточка закрыта, ссылки нет
    renderCell: (params) => (params.row.is_foreign
      ? <Stack direction="row" alignItems="center" spacing={0.5} height="100%"><LockIcon fontSize="inherit" /><span>{params.id}</span></Stack>
      : (
        <MuiLink component={RouterLink} to={`/applications/${params.id}`} underline="hover">
          {params.id}
        </MuiLink>
      ))
  },
  { field: 'status', headerName: t('table.status'), width: 150, valueFormatter: (value) => statusNames.get(value) ?? translateApplicationStatus(value) },
  { field: 'source', headerName: t('table.source'), width: 150, valueGetter: (_, row) => applicationSourceLabel(row) },
  { field: 'precise_source', headerName: t('pages.lead_sources.campaign'), width: 180 },
  { field: 'client', headerName: t('table.client'), width: 250 },
  ...(['lead_quality', 'client_type'] as LeadField[]).map((field): GridColDef => ({
    field, headerName: t(`lead_fields.${field}`), width: field === 'client_type' ? 120 : 190,
    valueGetter: (value: number | null) => optionName(value),
  })),
  { field: 'created_by', headerName: t('lead_fields.responsible'), width: 200 },
  {
    field: 'created_at',
    headerName: t('table.created_at'),
    type: 'dateTime',
    width: 200,
    valueGetter: (value) => new Date(value),
  },
];

// Mobile card fields
const getMobileFields = (t: (key: string) => string, statusNames: Map<string, string>): MobileCardField<Application>[] => [
  {
    key: 'client',
    label: 'table.client',
    primary: true,
  },
  {
    key: 'source',
    label: 'table.source',
    secondary: true,
    render: (_: string, row: Application) => applicationSourceLabel(row),
  },
  {
    key: 'status',
    label: 'table.status',
    chip: true,
    chipColor: (value: string) => {
      switch (value) {
        case 'CLOSED_WON': return 'success';
        case 'REJECTED':
        case 'JUNK': return 'error';
        case 'IN_PROGRESS': return 'warning';
        case 'NEW': return 'info';
        default: return 'default';
      }
    },
    render: (value: string) => statusNames.get(value) ?? translateApplicationStatus(value),
  },
  {
    key: 'created_by',
    label: 'lead_fields.responsible',
  },
  {
    key: 'created_at',
    label: 'table.created_at',
    render: (value: string) => new Date(value).toLocaleDateString(),
  },
];

export default function ApplicationsPage() {
  const { t, i18n } = useTranslation();
  const { user } = useAuthStore();
  const navigate = useNavigate();
  const isMobile = useIsMobile();
  // Все статусы, вместе с отключёнными: в них остались старые заявки. Со
  // значением false сервер отдавал бы только отключённые — в таблице были
  // видны коды, а отбор по статусу был пуст
  const { data: statusOptions } = useQuery({ queryKey: ['applicationStatuses', 'all'], queryFn: () => getApplicationStatuses() });
  const statusNames = new Map((statusOptions ?? []).map((row) => [row.code, row.name]));
  const { label: optionName, optionsFor } = useLeadOptions();
  const columns = getColumns(t, statusNames, optionName);
  const mobileFields = getMobileFields(t, statusNames);
  const location = useLocation();
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [rawTab, setTabValue] = useState(location.state?.tab || 0);
  // «Сводная таблица» — отчёт: без права «Отчёты» сервер отвечает отказом,
  // поэтому вкладки у такой роли нет (раньше она открывалась с ошибкой)
  const canSummary = hasPermission(user, 'VIEW', 'REPORT');
  const tabValue = canSummary ? rawTab : 0;
  const [viewMode, setViewModeState] = useState<'table' | 'kanban'>(() => {
    if (isMobile) return 'kanban';
    return localStorage.getItem(VIEW_MODE_KEY) === 'table' ? 'table' : 'kanban';
  });
  const setViewMode = (mode: 'table' | 'kanban') => {
    setViewModeState(mode);
    localStorage.setItem(VIEW_MODE_KEY, mode);
  };
  // Карточка заявки открывается панелью справа, список и фильтры остаются
  const panel = useDetailOutlet('/applications');
  const [filters, setFilters] = useState<ApplicationFilters>(location.state?.filters || {});
  // На доске фильтры свёрнуты: иначе колонки уезжают под край экрана
  const queryClient = useQueryClient();
  const { register, watch, control, reset, setValue } = useForm<ApplicationFilters>({
    defaultValues: filters,
  });

  const canCreate = hasPermission(user, 'ADD', 'APPLICATION');
  // Раздать новые лиды менеджерам: строки отмечают галочками и передают пачкой
  const canTransfer = hasPermission(user, 'ASSIGN', 'APPLICATION');
  const [selected, setSelected] = useState<number[]>([]);
  const [isTransferOpen, setTransferOpen] = useState(false);
  const [notice, setNotice] = useState<{ text: string; severity: 'success' | 'warning' | 'info' } | null>(null);

  // В фильтре нужны и отключённые источники: по ним остались заявки
  const { data: leadSources } = useQuery({ queryKey: ['leadSources'], queryFn: () => getLeadSources() });
  // Статусы фильтра — из справочника компании («Недозвон», «Думают»…), а не пять встроенных (запрос выше)
  // Кружки менеджеров — из самих заявок, которые видит сотрудник (раньше — список пользователей,
  // а его без права на раздел «Пользователи» не видно)
  const people = usePeopleOptions('/applications/');

  useEffect(() => {
    if (location.state) {
      setTabValue(location.state.tab || 0);
      setFilters(location.state.filters || {});
      reset(location.state.filters || {});
    }
  }, [location.state, reset]);


  // Значения формы частичные (DeepPartial): список статусов приходит как есть
  useDebouncedWatch(watch, (value) => setFilters(value as ApplicationFilters));

  const { data, isLoading, isError } = useQuery({
    queryKey: ['applications', filters], // ключ запроса теперь зависит от фильтров
    queryFn: () => getApplications(filters), // передаем фильтры в API
    // Смена фильтра — это новый ключ запроса и новые данные. Без этой
    // строки список на миг становился пустым, а разделы с крутилкой
    // во всю страницу подменялись целиком
    placeholderData: keepPreviousData,
  });

  const handleSuccess = () => {
    setIsModalOpen(false);
    queryClient.invalidateQueries({ queryKey: ['applications'] });
  };

  // Метки включённых отборов: снять — крестиком на метке
  const NO_LEAD_FILTERS = Object.fromEntries(LEAD_FIELDS.map((field) => [field, []]));
  const EMPTY: Record<string, unknown> = { status: [], include_deleted: false, ...NO_LEAD_FILTERS };
  const filterChips = buildChips(filters as Record<string, unknown>, [
    { key: 'status', label: t('forms.status'),
      format: (value) => (value as string[]).map((code) => statusNames.get(code) ?? code).join(', ') },
    { key: 'created_by', label: t('kanban.managers'), format: (value) => peopleNames(people, value) },
    { key: 'task_state', label: t('filters_ext.tasks'),
      format: (value) => ({ none: t('kanban.no_tasks'), overdue: t('filters_ext.task_overdue'), today: t('filters_ext.task_today') } as Record<string, string>)[String(value)] ?? String(value) },
    { key: 'source', label: t('pages.lead_sources.type'),
      format: (value) => t(`statuses.application_source.${String(value).toLowerCase()}`) },
    { key: 'lead_source', label: t('pages.lead_sources.source'), format: byId(leadSources, (row) => row.name) },
    { key: 'campaign', label: t('pages.lead_sources.campaign') },
    { key: 'client_id', label: t('pages.applications.client_id') },
    { key: 'interested_projects', label: t('pages.applications.project_id') },
    { key: 'created_at_after', label: t('pages.applications.date_from'), format: asDate },
    { key: 'created_at_before', label: t('pages.applications.date_to'), format: asDate },
    { key: 'include_deleted', label: t('pages.applications.show_deleted'), format: () => '' },
    ...LEAD_FIELDS.map((field) => ({
      key: field, label: t(`lead_fields.${field}`),
      format: (value: unknown) => (value as number[]).map((id) => optionName(id)).join(', '),
    })),
  ], (key) => setValue(key as keyof ApplicationFilters, (EMPTY[key] ?? '') as never));
  const resetFilters = () => {
    // «Сбросить все» не трогает отбор по сотрудникам: его снимают в меню кнопки («Все»)
    reset({ search: '', status: [], created_by: watch('created_by') ?? '', task_state: '', source: '', lead_source: '', campaign: '',
      client_id: null, interested_projects: null, created_at_after: '', created_at_before: '', include_deleted: false, ...NO_LEAD_FILTERS } as ApplicationFilters);
  };

  const handleApplicationClick = (app: Application) => {
    if (app.is_foreign) {
      setNotice({ text: t('foreign.closed', { name: app.created_by }), severity: 'info' });
      return;
    }
    navigate(`/applications/${app.id}`);
  };
  // Отмеченное, но скрытое новым отбором, не передаём: этих строк не видно
  const visibleSelected = selected.filter((id) => data?.some((app) => app.id === id));

  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2, flexWrap: 'wrap', gap: 1 }}>
        <Typography variant={isMobile ? 'h5' : 'h4'}>{t('pages.applications.title')}</Typography>
        <Stack direction="row" spacing={1}>
          {canCreate && (
            <Button 
              variant="contained" 
              onClick={() => setIsModalOpen(true)}
              size={isMobile ? 'small' : 'medium'}
            >
              {isMobile ? '+' : t('pages.applications.create_application')}
            </Button>
          )}
        </Stack>
      </Box>

      {/* Вкладки и вид; поиск, «Фильтры», менеджеры и Excel — строкой ниже */}
      <Box sx={{ borderBottom: 1, borderColor: 'divider', display: 'flex', alignItems: 'center', columnGap: 2,
        rowGap: 1, flexWrap: 'wrap' }}>
        <Tabs 
          value={tabValue} 
          onChange={(_, newValue) => setTabValue(newValue)}
          variant={isMobile ? 'fullWidth' : 'standard'}
          sx={isMobile ? { width: '100%' } : undefined}
        >
          <Tab label={t('pages.applications.application_list')} />
          {canSummary && <Tab label={t('pages.applications.summary_table')} />}
        </Tabs>
        <Box sx={{ flex: 1 }} />
        {tabValue === 0 && !isMobile && (
          <ToggleButtonGroup
            value={viewMode}
            exclusive
            onChange={(_, newMode) => newMode && setViewMode(newMode)}
            size="small"
            sx={{ mr: 2 }}
          >
            <ToggleButton value="table" title={t('pages.applications.view_table')}>
              <ViewListIcon />
            </ToggleButton>
            <ToggleButton value="kanban" title={t('pages.applications.view_kanban')}>
              <ViewKanbanIcon />
            </ToggleButton>
          </ToggleButtonGroup>
        )}
      </Box>

      <TabPanel value={tabValue} index={0}>
        <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 1.5 }}>
          {/* Фильтры одной строкой: поиск на виду, остальное — окном, включённые отборы — метками */}
          <FilterBar
            quick={<TextField label={t('filters_ext.client_or_phone')} fullWidth size="small" {...register('search')} />}
            // Кто выбран — видно на кнопке сотрудников; метка остаётся только в окне выгрузки
            chips={filterChips.filter((chip) => chip.key !== 'created_by')}
            people={<PeopleFilter label={t('kanban.managers')} options={people}
                value={splitPeople(watch('created_by'))}
                onChange={(keys) => setValue('created_by', (joinPeople(keys) ?? '') as never)} storageKey="applications" />}
            onReset={resetFilters}
            resultCount={data?.length}
            title={t('pages.applications.filters_title')}
            actions={<ExportButton resource="APPLICATION" endpoint="/applications/" filters={filters} storageKey="applications"
              chips={filterChips} search={filters.search} />}
          >
              <Grid container spacing={2} alignItems="center">
                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                  <Controller
                    name="status"
                    control={control}
                    defaultValue={[]}
                    render={({ field }) => {
                      const value = Array.isArray(field.value) ? field.value : field.value ? [field.value] : [];
                      return (
                        <FormControl fullWidth size="small">
                          <InputLabel>{t('forms.status')}</InputLabel>
                          <Select
                            multiple
                            value={value}
                            onChange={(event) => field.onChange(event.target.value as string[])}
                            label={t('forms.status')}
                            renderValue={(selected) => (selected as string[])
                              .map((code) => statusOptions?.find((row) => row.code === code)?.name ?? code).join(', ')}
                          >
                            {(statusOptions ?? []).map((row) => (
                              <MenuItem key={row.code} value={row.code}>
                                <Checkbox size="small" checked={value.includes(row.code)} sx={{ p: 0.5, mr: 1 }} />
                                <Box component="span" sx={{ width: 10, height: 10, borderRadius: '50%', bgcolor: row.color, mr: 1 }} />
                                {row.name}
                              </MenuItem>
                            ))}
                          </Select>
                        </FormControl>
                      );
                    }}
                  />
                </Grid>
                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                  <Controller
                    name="task_state"
                    control={control}
                    defaultValue=""
                    render={({ field }) => (
                      <FormControl fullWidth size="small">
                        <InputLabel>{t('filters_ext.tasks')}</InputLabel>
                        <Select {...field} value={field.value ?? ''} label={t('filters_ext.tasks')}>
                          <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                          <MenuItem value="none">{t('kanban.no_tasks')}</MenuItem>
                          <MenuItem value="overdue">{t('filters_ext.task_overdue')}</MenuItem>
                          <MenuItem value="today">{t('filters_ext.task_today')}</MenuItem>
                        </Select>
                      </FormControl>
                    )}
                  />
                </Grid>
                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                  <Controller
                    name="source"
                    control={control}
                    defaultValue=""
                    render={({ field }) => (
                      <FormControl fullWidth size="small">
                        <InputLabel>{t('pages.lead_sources.type')}</InputLabel>
                        <Select {...field} label={t('pages.lead_sources.type')}>
                          <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                          <MenuItem value="INTERNET">{t('statuses.application_source.internet')}</MenuItem>
                          <MenuItem value="SOCIAL_MEDIA">{t('statuses.application_source.social_media')}</MenuItem>
                          <MenuItem value="OFFICE">{t('statuses.application_source.office')}</MenuItem>
                          <MenuItem value="CALL">{t('statuses.application_source.call')}</MenuItem>
                        </Select>
                      </FormControl>
                    )}
                  />
                </Grid>
                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                  <Controller
                    name="lead_source"
                    control={control}
                    defaultValue=""
                    render={({ field }) => (
                      <FormControl fullWidth size="small">
                        <InputLabel>{t('pages.lead_sources.source')}</InputLabel>
                        <Select {...field} value={field.value ?? ''} label={t('pages.lead_sources.source')}>
                          <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                          {leadSources?.map((row) => <MenuItem key={row.id} value={row.id}>{row.name}</MenuItem>)}
                        </Select>
                      </FormControl>
                    )}
                  />
                </Grid>
                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                  <TextField label={t('pages.lead_sources.campaign')} fullWidth size="small" {...register('campaign')} />
                </Grid>
                {(
                  <>
                    {LEAD_FIELDS.map((name) => (
                      <Grid key={name} size={{ xs: 12, sm: 6, md: 3 }}>
                        <Controller
                          name={name}
                          control={control}
                          defaultValue={[]}
                          render={({ field }) => {
                            const value = Array.isArray(field.value) ? field.value : [];
                            return (
                              <FormControl fullWidth size="small">
                                <InputLabel>{t(`lead_fields.${name}`)}</InputLabel>
                                <Select
                                  multiple value={value} label={t(`lead_fields.${name}`)}
                                  onChange={(event) => field.onChange(event.target.value as number[])}
                                  renderValue={(ids) => (ids as number[]).map((id) => optionName(id)).join(', ')}
                                >
                                  {optionsFor(name).map((option) => (
                                    <MenuItem key={option.id} value={option.id}>
                                      <Checkbox size="small" checked={value.includes(option.id)} sx={{ p: 0.5, mr: 1 }} />
                                      {optionLabel(option, i18n.language)}
                                    </MenuItem>
                                  ))}
                                </Select>
                              </FormControl>
                            );
                          }}
                        />
                      </Grid>
                    ))}
                    <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                      <TextField type="number" label={t('pages.applications.client_id')} fullWidth size="small" {...register('client_id')} />
                    </Grid>
                    <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                      <TextField type="number" label={t('pages.applications.project_id')} fullWidth size="small" {...register('interested_projects')} />
                    </Grid>
                    <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                      <Controller
                        name="created_at_after"
                        control={control}
                        render={({ field }) => (
                          <LocalizedDateField
                            label={t('pages.applications.date_from')}
                            value={field.value || null}
                            onChange={field.onChange}
                          />
                        )}
                      />
                    </Grid>
                    <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                      <Controller
                        name="created_at_before"
                        control={control}
                        render={({ field }) => (
                          <LocalizedDateField
                            label={t('pages.applications.date_to')}
                            value={field.value || null}
                            onChange={field.onChange}
                          />
                        )}
                      />
                    </Grid>
                  </>
                )}
                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                  <Controller
                    name="include_deleted"
                    control={control}
                    defaultValue={false}
                    render={({ field }) => (
                      <FormControlLabel
                        control={
                          <Checkbox
                            size="small"
                            checked={Boolean(field.value)}
                            onChange={(event) => field.onChange(event.target.checked)}
                          />
                        }
                        // Удаление мягкое: удалённые заявки остаются в базе,
                        // и через этот флажок их можно найти и восстановить
                        label={t('pages.applications.show_deleted')}
                      />
                    )}
                  />
                </Grid>
              </Grid>
          </FilterBar>

          <Dialog 
            open={isModalOpen} 
            onClose={() => setIsModalOpen(false)} 
            maxWidth="sm" 
            fullWidth
            fullScreen={isMobile}
          >
            <DialogTitle>{t('pages.applications.new_application')}</DialogTitle>
            <DialogContent>
              <ApplicationForm onSuccess={handleSuccess} />
            </DialogContent>
          </Dialog>

          {viewMode === 'table' && !isMobile ? (
            <Box sx={{ flex: 1, width: '100%', minHeight: 0 }}>
              {canTransfer && visibleSelected.length > 0 && (
                <Stack direction="row" spacing={1.5} alignItems="center" sx={{ mb: 1 }}>
                  <Typography variant="body2">{t('transfer.selected', { count: visibleSelected.length })}</Typography>
                  <Button size="small" variant="contained" startIcon={<SwapHorizIcon />} onClick={() => setTransferOpen(true)}>
                    {t('transfer.action')}
                  </Button>
                  <Button size="small" onClick={() => setSelected([])}>{t('transfer.clear')}</Button>
                </Stack>
              )}
              <ResponsiveDataView
                tableKey="applications"
                data={data || []}
                columns={columns}
                mobileFields={mobileFields}
                isLoading={isLoading}
                error={isError ? t('errors.load_applications_error') : undefined}
                onRowClick={handleApplicationClick}
                dataGridProps={{
                  initialState: { sorting: { sortModel: [{ field: 'id', sort: 'desc' }] } },
                  ...(canTransfer ? {
                    checkboxSelection: true,
                    isRowSelectable: ({ row }) => !row.is_foreign,
                    rowSelectionModel: { type: 'include', ids: new Set<number | string>(visibleSelected) },
                    onRowSelectionModelChange: (model) => setSelected(
                      model.type === 'include'
                        ? [...model.ids].map(Number)
                        // «Выбрать все» приходит списком исключений
                        : (data ?? []).filter((app) => !app.is_foreign && !model.ids.has(app.id)).map((app) => app.id)),
                  } : {}),
                }}
              />
            </Box>
          ) : (
            <ApplicationsKanban applications={data || []} isLoading={isLoading} searching={Boolean(filters.search?.trim())} />
          )}
        </Box>
      </TabPanel>
      <TabPanel value={tabValue} index={1}>
        <ApplicationSummary />
      </TabPanel>
      <DetailPanel open={panel.open} onClose={panel.close}>{panel.outlet}</DetailPanel>
      {isTransferOpen && (
        <TransferDialog
          ids={visibleSelected} onClose={() => setTransferOpen(false)}
          onDone={(moved, denied) => {
            setTransferOpen(false);
            setSelected([]);
            setNotice({
              text: [t('transfer.done_many', { count: moved }), denied ? t('transfer.denied', { count: denied }) : '']
                .filter(Boolean).join(' '),
              severity: denied ? 'warning' : 'success',
            });
          }}
        />
      )}
      <Snackbar open={notice !== null} autoHideDuration={4000} onClose={() => setNotice(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'left' }}>
        {notice ? <Alert severity={notice.severity} variant="filled" onClose={() => setNotice(null)}>{notice.text}</Alert> : undefined}
      </Snackbar>
    </Box>
  );
}