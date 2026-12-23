import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Alert, Box, Card, CardContent, Chip, FormControl, Grid, InputLabel,
  Link as MuiLink, MenuItem, Select, Stack, TextField, Tooltip, Typography,
} from '@mui/material';
import { useQuery, keepPreviousData } from '@tanstack/react-query';
import { useDebouncedValue } from '../hooks/useDebounce';
import { Link as RouterLink, useNavigate } from 'react-router-dom';
import type { GridColDef } from '@mui/x-data-grid';
import { ResponsiveDataView } from '../components/common/ResponsiveDataView';
import type { MobileCardField } from '../components/common/MobileCardList';
import { getBookings, getBookingSummary } from '../api/bookings';
import type { BookingFilters, BookingListItem } from '../api/bookings';
import { formatMoney } from '../utils/currency';
import { formatDate } from '../utils/dateLocale';
import DetailPanel from '../components/common/DetailPanel';
import FilterBar from '../components/common/FilterBar';
import ExportButton from '../components/common/ExportButton';
import YesNoSelect from '../components/common/YesNoSelect';
import { LocalizedDateField } from '../components/common/LocalizedDateField';
import { useDetailOutlet } from '../hooks/useDetailOutlet';
import { getProjects } from '../api/projects';
import PeopleFilter from '../components/common/PeopleFilter';
import { joinPeople, peopleNames, splitPeople, usePeopleOptions } from '../hooks/usePeopleOptions';
import { asDate, buildChips, byId } from '../utils/filterChips';

const BOOKING_STATUSES = ['ACTIVE', 'PENDING_QUEUE', 'CONVERTED', 'EXPIRED', 'CANCELLED'] as const;
const PROPERTY_TYPES = ['APARTMENT', 'COMMERCIAL', 'PARKING', 'STORAGE', 'COTTAGE'] as const;
const FEE_STATES = ['paid', 'unpaid', 'overdue', 'none'] as const;

/**
 * Список броней.
 *
 * Бронь живёт отдельно от сделки, поэтому и список свой: в воронке сделок
 * брони только мешали — 279 из 724 «сделок» были бронями и мёртвыми
 * бронями без договора и без денег.
 *
 * Даты броней в очереди расчётные: конец предыдущей — начало следующей.
 * В таблице они помечены, чтобы менеджер не принимал их за обещание.
 */
const KpiCard = ({ title, value, color = 'text.primary' }: { title: string; value: number; color?: string }) => (
  <Card sx={{ height: '100%' }}>
    <CardContent sx={{ textAlign: 'center' }}>
      <Typography color="text.secondary">{title}</Typography>
      <Typography variant="h4" component="div" color={color}>{value}</Typography>
    </CardContent>
  </Card>
);

export default function BookingsPage() {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  // Карточка открывается панелью поверх списка (дочерний маршрут)
  const panel = useDetailOutlet('/bookings');
  const [filters, setFilters] = useState<BookingFilters>({ live: true });
  const setFilter = <K extends keyof BookingFilters>(key: K, value: BookingFilters[K]) =>
    setFilters((current) => ({ ...current, [key]: value }));

  // Справочники для окна фильтров: проекты с домами и сотрудники
  const { data: projects } = useQuery({ queryKey: ['projects'], queryFn: () => getProjects() });
  // Кружки менеджеров — из самих броней, которые видит сотрудник
  const people = usePeopleOptions('/bookings/');
  // Дома выбранного проекта, без проекта — все дома с названием проекта
  const buildings = (projects ?? [])
    .filter((project) => !filters.project_id || project.id === Number(filters.project_id))
    .flatMap((project) => (project.buildings ?? []).map((building) => ({
      id: building.id, name: filters.project_id ? building.name : `${project.name} · ${building.name}`,
    })));

  const { data: summary } = useQuery({
    queryKey: ['bookingSummary'],
    queryFn: () => getBookingSummary(),
  });
  // Поля фильтра меняют состояние сразу, а в запрос оно уходит с задержкой:
  // раньше каждый введённый символ в «Клиент» и «Номер договора» отправлял
  // свой запрос, потому что onChange писал прямо в ключ запроса
  const debouncedFilters = useDebouncedValue(filters);
  // isFetching покрывает и первую загрузку, и подгрузку при смене фильтра
  const { data: bookings, isFetching, isError } = useQuery({
    queryKey: ['bookings', debouncedFilters],
    queryFn: () => getBookings(debouncedFilters),
    // Смена фильтра — новый ключ запроса: без этого список на миг пустел
    placeholderData: keepPreviousData,
  });

  const dates = (row: BookingListItem) => {
    const start = row.start_date || row.projected_start_date;
    const end = row.end_date || row.projected_end_date;
    if (!start || !end) return t('pages.bookings.waiting_for_deal');
    const text = `${formatDate(start, i18n.language)} — ${formatDate(end, i18n.language)}`;
    return row.dates_projected ? `${text} (${t('pages.bookings.projected')})` : text;
  };

  const columns: GridColDef<BookingListItem>[] = [
    {
      field: 'id', headerName: t('table.id'), width: 90,
      renderCell: (params) => (
        <MuiLink component={RouterLink} to={`/bookings/${params.id}`} underline="hover">
          {params.id}
        </MuiLink>
      ),
    },
    {
      field: 'status', headerName: t('table.status'), flex: 1, minWidth: 130,
      renderCell: (params) => (
        <Stack direction="row" spacing={0.5} alignItems="center">
          <Typography variant="body2">{t(`statuses.booking.${params.row.status}`, params.row.status)}</Typography>
          {params.row.queue_position ? (
            <Tooltip title={t('pages.bookings.queue_position', { position: params.row.queue_position })}>
              <Chip size="small" label={`#${params.row.queue_position}`} />
            </Tooltip>
          ) : null}
        </Stack>
      ),
    },
    { field: 'client', headerName: t('table.client'), flex: 1, minWidth: 160 },
    { field: 'property', headerName: t('table.property'), flex: 1.4, minWidth: 180 },
    {
      field: 'duration_days', headerName: t('pages.bookings.duration'), width: 110,
      valueFormatter: (value: number) => t('pages.bookings.days', { count: value }),
    },
    {
      field: 'start_date', headerName: t('pages.bookings.dates'), flex: 1.4, minWidth: 220,
      valueGetter: (_value, row) => dates(row),
    },
    {
      field: 'price', headerName: t('pages.bookings.booked_price'), flex: 1, minWidth: 130,
      valueFormatter: (value: string | null, row: BookingListItem) =>
        value ? formatMoney(value, row.currency, i18n.language) : '—',
    },
    {
      field: 'fee_status', headerName: t('pages.bookings.fee'), flex: 1, minWidth: 150,
      renderCell: (params) => {
        const fee = params.row.fee_status;
        if (!fee) return <Typography variant="body2" color="text.secondary">—</Typography>;
        return (
          <MuiLink component={RouterLink} to={`/finances/${fee.id}`} underline="hover">
            {formatMoney(fee.amount, fee.currency, i18n.language)} ·{' '}
            {t(`statuses.payment.${fee.status}`, fee.status_display)}
          </MuiLink>
        );
      },
    },
    { field: 'contract_number', headerName: t('pages.bookings.contract_number'), flex: 1, minWidth: 140 },
    { field: 'created_by', headerName: t('table.manager'), flex: 1, minWidth: 140 },
  ];

  const mobileFields: MobileCardField<BookingListItem>[] = [
    { key: 'client', label: t('table.client'), primary: true },
    {
      key: 'status', label: t('table.status'), chip: true,
      render: (_value, row) => t(`statuses.booking.${row.status}`, row.status),
    },
    { key: 'property', label: t('table.property'), secondary: true },
    { key: 'duration_days', label: t('pages.bookings.dates'), render: (_value, row) => dates(row) },
    {
      key: 'fee_status', label: t('pages.bookings.fee'),
      render: (_value, row) => row.fee_status
        ? `${formatMoney(row.fee_status.amount, row.fee_status.currency, i18n.language)} · `
          + t(`statuses.payment.${row.fee_status.status}`, row.fee_status.status_display)
        : '—',
    },
    { key: 'created_by', label: t('table.manager') },
  ];

  const yesNo = (yes: string, no: string) => (value: unknown) => (value === 'true' ? yes : no);
  const filterChips = [
    // «Действующие» — вид по умолчанию, метка нужна только для другого отбора
    ...(filters.status || !filters.live ? [{
      key: 'status',
      label: `${t('table.status')}: ${filters.status ? t(`statuses.booking.${filters.status}`) : t('pages.bookings.filter_all')}`,
      onDelete: () => setFilters((f) => ({ ...f, status: undefined, live: true })),
    }] : []),
    ...buildChips(filters as Record<string, unknown>, [
      { key: 'contract_number', label: t('pages.bookings.contract_number') },
      { key: 'created_by_id', label: t('kanban.managers'), format: (value) => peopleNames(people, value) },
      { key: 'project_id', label: t('finance_tabs.project'), format: byId(projects, (row) => row.name) },
      { key: 'building_id', label: t('list_filters.building'), format: byId(buildings, (row) => row.name) },
      { key: 'property_type', label: t('list_filters.property_type'), format: (value) => t(`property_types.${value}`) },
      { key: 'fee_state', label: t('list_filters.fee_state'), format: (value) => t(`list_filters.fee_${value}`) },
      { key: 'has_contract', label: t('list_filters.booking_contract'),
        format: yesNo(t('list_filters.contract_yes'), t('list_filters.contract_no')) },
      { key: 'has_deal', label: t('list_filters.deal'), format: yesNo(t('list_filters.deal_yes'), t('list_filters.deal_no')) },
      { key: 'created_at_after', label: t('list_filters.created_from'), format: asDate },
      { key: 'created_at_before', label: t('list_filters.created_to'), format: asDate },
      { key: 'ends_after', label: t('list_filters.ends_from'), format: asDate },
      { key: 'ends_before', label: t('list_filters.ends_to'), format: asDate },
      { key: 'starts_after', label: t('list_filters.starts_from'), format: asDate },
      { key: 'starts_before', label: t('list_filters.starts_to'), format: asDate },
      { key: 'duration_min', label: t('list_filters.duration_from') },
      { key: 'duration_max', label: t('list_filters.duration_to') },
      { key: 'price_min', label: t('list_filters.price_from') },
      { key: 'price_max', label: t('list_filters.price_to') },
    ], (key) => setFilters((f) => ({ ...f, [key]: key.endsWith('_id') ? null : '' }))),
  ];

  // В окне выгрузки виден и отбор по умолчанию: «Действующие» тоже сужают файл
  const exportChips = filters.live && !filters.status
    ? [{ key: 'live', label: `${t('table.status')}: ${t('pages.bookings.filter_live')}`, onDelete: () => undefined },
      ...filterChips]
    : filterChips;

  const widgets = summary?.widgets;

  return (
    <Box>
      {/* Заголовок; поиск, «Фильтры», менеджеры и Excel — строкой ниже */}
      <Stack direction="row" alignItems="center" columnGap={3} rowGap={1} flexWrap="wrap" useFlexGap sx={{ mb: 1.5 }}>
        <Typography variant="h4">{t('pages.bookings.title')}</Typography>
      </Stack>

      <Grid container spacing={2} sx={{ mb: 2 }}>
        <Grid size={{ xs: 12, sm: 6, md: 2.4 }}>
          <KpiCard title={t('statuses.booking.ACTIVE')} value={widgets?.active_count || 0} color="primary.main" />
        </Grid>
        <Grid size={{ xs: 12, sm: 6, md: 2.4 }}>
          <KpiCard title={t('statuses.booking.PENDING_QUEUE')} value={widgets?.queued_count || 0} color="info.main" />
        </Grid>
        <Grid size={{ xs: 12, sm: 6, md: 2.4 }}>
          <KpiCard title={t('statuses.booking.CONVERTED')} value={widgets?.converted_count || 0} color="success.main" />
        </Grid>
        <Grid size={{ xs: 12, sm: 6, md: 2.4 }}>
          <KpiCard title={t('statuses.booking.EXPIRED')} value={widgets?.expired_count || 0} color="warning.main" />
        </Grid>
        <Grid size={{ xs: 12, sm: 6, md: 2.4 }}>
          <KpiCard title={t('statuses.booking.CANCELLED')} value={widgets?.cancelled_count || 0} color="error.main" />
        </Grid>
      </Grid>

      {/* Срок истёк, а ночной прогон ещё не прошёл: иначе «действующих»
          на экране больше, чем их есть на самом деле */}
      {Boolean(widgets?.overdue_count) && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          {t('pages.bookings.overdue_notice', { count: widgets?.overdue_count })}
        </Alert>
      )}

      {/* Фильтры одной строкой: поиск на виду, остальное — окном */}
      <FilterBar
        quick={(
          <TextField
            fullWidth size="small" label={t('filters_ext.client_phone_contract')}
            value={filters.search || ''}
            onChange={(event) => setFilter('search', event.target.value)}
          />
        )}
        // Кто выбран — видно на кнопке сотрудников; метка остаётся только в окне выгрузки
        chips={filterChips.filter((chip) => chip.key !== 'created_by_id')}
        people={<PeopleFilter label={t('kanban.managers')} options={people} value={splitPeople(filters.created_by_id)}
            onChange={(keys) => setFilter('created_by_id', joinPeople(keys) ?? null)} storageKey="bookings" />}
        onReset={() => setFilters((f) => ({ live: true, created_by_id: f.created_by_id }))}
        resultCount={bookings?.length}
        title={t('pages.bookings.filters_title')}
        actions={<ExportButton resource="BOOKING" endpoint="/bookings/" filters={debouncedFilters} storageKey="bookings"
          chips={exportChips} search={filters.search} />}
      >
          <Grid container spacing={2} sx={{ mt: 1 }}>
            <Grid size={{ xs: 12, sm: 6, md: 4 }}>
              <FormControl fullWidth size="small">
                <InputLabel>{t('table.status')}</InputLabel>
                <Select
                  label={t('table.status')}
                  value={filters.status ?? (filters.live ? 'LIVE' : 'ALL')}
                  onChange={(event) => {
                    const value = String(event.target.value);
                    if (value === 'LIVE') setFilters((f) => ({ ...f, status: undefined, live: true }));
                    else if (value === 'ALL') setFilters((f) => ({ ...f, status: undefined, live: undefined }));
                    else setFilters((f) => ({ ...f, status: value, live: undefined }));
                  }}
                >
                  <MenuItem value="LIVE">{t('pages.bookings.filter_live')}</MenuItem>
                  <MenuItem value="ALL">{t('pages.bookings.filter_all')}</MenuItem>
                  {BOOKING_STATUSES.map((status) => (
                    <MenuItem key={status} value={status}>{t(`statuses.booking.${status}`)}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4 }}>
              <TextField
                fullWidth size="small" label={t('pages.bookings.contract_number')}
                value={filters.contract_number || ''}
                onChange={(event) => setFilter('contract_number', event.target.value)}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4 }}>
              <FormControl fullWidth size="small">
                <InputLabel>{t('finance_tabs.project')}</InputLabel>
                <Select
                  label={t('finance_tabs.project')}
                  value={filters.project_id ?? ''}
                  onChange={(event) => {
                    const value = String(event.target.value);
                    setFilters((f) => ({ ...f, project_id: value ? Number(value) : null, building_id: null }));
                  }}
                >
                  <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                  {(projects ?? []).map((project) => (
                    <MenuItem key={project.id} value={project.id}>{project.name}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4 }}>
              <FormControl fullWidth size="small">
                <InputLabel>{t('list_filters.building')}</InputLabel>
                <Select
                  label={t('list_filters.building')}
                  value={filters.building_id ?? ''}
                  onChange={(event) => {
                    const value = String(event.target.value);
                    setFilter('building_id', value ? Number(value) : null);
                  }}
                >
                  <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                  {buildings.map((building) => (
                    <MenuItem key={building.id} value={building.id}>{building.name}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4 }}>
              <FormControl fullWidth size="small">
                <InputLabel>{t('list_filters.property_type')}</InputLabel>
                <Select
                  label={t('list_filters.property_type')}
                  value={filters.property_type ?? ''}
                  onChange={(event) => setFilter('property_type', String(event.target.value))}
                >
                  <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                  {PROPERTY_TYPES.map((type) => (
                    <MenuItem key={type} value={type}>{t(`property_types.${type}`)}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4 }}>
              <FormControl fullWidth size="small">
                <InputLabel>{t('list_filters.fee_state')}</InputLabel>
                <Select
                  label={t('list_filters.fee_state')}
                  value={filters.fee_state ?? ''}
                  onChange={(event) => setFilter('fee_state', event.target.value as BookingFilters['fee_state'])}
                >
                  <MenuItem value=""><em>{t('list_filters.any')}</em></MenuItem>
                  {FEE_STATES.map((state) => (
                    <MenuItem key={state} value={state}>{t(`list_filters.fee_${state}`)}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4 }}>
              <YesNoSelect
                label={t('list_filters.booking_contract')}
                value={filters.has_contract}
                onChange={(value) => setFilter('has_contract', value)}
                yesLabel={t('list_filters.contract_yes')}
                noLabel={t('list_filters.contract_no')}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4 }}>
              <YesNoSelect
                label={t('list_filters.deal')}
                value={filters.has_deal}
                onChange={(value) => setFilter('has_deal', value)}
                yesLabel={t('list_filters.deal_yes')}
                noLabel={t('list_filters.deal_no')}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <LocalizedDateField label={t('list_filters.created_from')} value={filters.created_at_after || null}
                onChange={(value) => setFilter('created_at_after', value ?? '')} />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <LocalizedDateField label={t('list_filters.created_to')} value={filters.created_at_before || null}
                onChange={(value) => setFilter('created_at_before', value ?? '')} />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <LocalizedDateField label={t('list_filters.ends_from')} value={filters.ends_after || null}
                onChange={(value) => setFilter('ends_after', value ?? '')} />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <LocalizedDateField label={t('list_filters.ends_to')} value={filters.ends_before || null}
                onChange={(value) => setFilter('ends_before', value ?? '')} />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <LocalizedDateField label={t('list_filters.starts_from')} value={filters.starts_after || null}
                onChange={(value) => setFilter('starts_after', value ?? '')} />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <LocalizedDateField label={t('list_filters.starts_to')} value={filters.starts_before || null}
                onChange={(value) => setFilter('starts_before', value ?? '')} />
            </Grid>
            {([
              ['duration_min', 'list_filters.duration_from'], ['duration_max', 'list_filters.duration_to'],
              ['price_min', 'list_filters.price_from'], ['price_max', 'list_filters.price_to'],
            ] as const).map(([key, label]) => (
              <Grid key={key} size={{ xs: 12, sm: 6, md: 3 }}>
                <TextField
                  fullWidth size="small" type="number" label={t(label)}
                  value={filters[key] ?? ''}
                  onChange={(event) => setFilter(key, event.target.value)}
                  slotProps={{ htmlInput: { min: 0 } }}
                />
              </Grid>
            ))}
          </Grid>
      </FilterBar>

      <ResponsiveDataView
        tableKey="bookings"
        data={bookings || []}
        columns={columns}
        mobileFields={mobileFields}
        // isFetching: при смене фильтра строки остаются на месте,
        // а загрузка показывается самой таблицей
        isLoading={isFetching}
        error={isError ? t('errors.load_error') : undefined}
        onRowClick={(row) => navigate(`/bookings/${row.id}`)}
      />
      <DetailPanel open={panel.open} onClose={panel.close}>{panel.outlet}</DetailPanel>
    </Box>
  );
}
