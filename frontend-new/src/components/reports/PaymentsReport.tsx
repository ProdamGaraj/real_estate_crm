// src/components/reports/PaymentsReport.tsx
//
// «Отчёты → Платежи»: простой список платежей, оплаченных и нет, за период
// по выбранной дате — оплаты, создания строки графика или сроку по графику.
// Заказчик искал его в отчётах: в «Финансах» список есть, но дата оплаты там
// спрятана в окне фильтров, а по дате создания отбора не было вовсе.
//
// Данные — тот же адрес, что у «Финансов» (/finances/payments/): права,
// границы компаний, итоги и Excel работают так же, как там.

import { useEffect, useMemo, useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router-dom';
import {
  Alert, Box, Chip, FormControl, Grid, InputLabel, Link as MuiLink, MenuItem, Select, TextField, Typography,
} from '@mui/material';
import type { GridColDef, GridSortModel } from '@mui/x-data-grid';
import { getPayments, getPaymentTypes, type Payment, type PaymentFilters, type PaymentListRow } from '../../api/finances';
import { getProjects } from '../../api/projects';
import LocalizedDataGrid from '../common/LocalizedDataGrid';
import LocalizedDateField from '../common/LocalizedDateField';
import ExportButton from '../common/ExportButton';
import FilterBar, { type FilterChip } from '../common/FilterBar';
import PeopleFilter from '../common/PeopleFilter';
import PaymentTotalsBar from '../finances/PaymentTotalsBar';
import { useDebouncedValue } from '../../hooks/useDebounce';
import { useGridPageSize } from '../../hooks/useGridPageSize';
import { joinPeople, peopleNames, splitPeople, usePeopleOptions } from '../../hooks/usePeopleOptions';
import { formatMoney } from '../../utils/currency';
import { formatDate, formatDateTime } from '../../utils/dateLocale';
import { asDate, buildChips, byId } from '../../utils/filterChips';
import { translatePaymentStatus } from '../../utils/translations';

type DateKind = 'payment' | 'created' | 'due';
type PaidState = '' | 'paid' | 'unpaid';

/** Отборы по столбцам таблицы — окном «Фильтры»; период и вид даты — на виду */
type ColumnFilters = Pick<PaymentFilters, 'deal_id' | 'status' | 'amount_min' | 'amount_max' | 'payment_type' | 'manager'>;

const STATUSES = ['PENDING', 'PAID', 'OVERDUE', 'TO_BE_RETURNED', 'RETURNED', 'CANCELLED'] as const;

/** Какими параметрами сервера отбирается период и по какому полю сортировать */
const DATE_KINDS: Record<DateKind, { after: keyof PaymentFilters; before: keyof PaymentFilters; field: string }> = {
  payment: { after: 'payment_date_after', before: 'payment_date_before', field: 'payment_date' },
  created: { after: 'created_at_after', before: 'created_at_before', field: 'created_at' },
  due: { after: 'due_date_after', before: 'due_date_before', field: 'due_date' },
};

/** Столбец таблицы → поле сортировки на сервере (ordering_fields у PaymentListView) */
const ORDERING: Record<string, string> = {
  id: 'id', client: 'client__full_name', deal: 'deal_id', amount: 'amount', due_date: 'due_date',
  payment_date: 'payment_date', created_at: 'created_at', status: 'status', payment_type: 'payment_type__name',
};

const STATUS_COLOR: Partial<Record<Payment['status'], 'success' | 'error' | 'warning' | 'info'>> = {
  PAID: 'success', OVERDUE: 'error', TO_BE_RETURNED: 'warning', RETURNED: 'info',
};

const isoDay = (day: Date) =>
  `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')}`;

/** По умолчанию — текущий месяц */
const monthBounds = () => {
  const now = new Date();
  return [isoDay(new Date(now.getFullYear(), now.getMonth(), 1)), isoDay(new Date(now.getFullYear(), now.getMonth() + 1, 0))];
};

export default function PaymentsReport() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [dateKind, setDateKind] = useState<DateKind>('payment');
  const [from, setFrom] = useState(() => monthBounds()[0]);
  const [to, setTo] = useState(() => monthBounds()[1]);
  const [paid, setPaid] = useState<PaidState>('');
  const [project, setProject] = useState<number | ''>('');
  const [columnFilters, setColumnFilters] = useState<ColumnFilters>({});
  const setColumnFilter = <K extends keyof ColumnFilters>(key: K, value: ColumnFilters[K]) =>
    setColumnFilters((current) => ({ ...current, [key]: value }));
  const debouncedColumns = useDebouncedValue(columnFilters);
  const [search, setSearch] = useState('');
  const debouncedSearch = useDebouncedValue(search.trim());
  const { pageSize, setPageSize } = useGridPageSize('payments-report');
  const [page, setPage] = useState(0);
  const [sortModel, setSortModel] = useState<GridSortModel>([]);

  const { data: projects } = useQuery({ queryKey: ['projects'], queryFn: () => getProjects() });
  const { data: paymentTypes } = useQuery({ queryKey: ['paymentTypes'], queryFn: getPaymentTypes });
  const people = usePeopleOptions('/finances/payments/');

  const kind = DATE_KINDS[dateKind];
  const filters: PaymentFilters = useMemo(() => ({
    ...(from ? { [kind.after]: from } : {}),
    ...(to ? { [kind.before]: to } : {}),
    ...(paid ? { paid } : {}),
    ...(project ? { project } : {}),
    ...(debouncedSearch ? { search: debouncedSearch } : {}),
    ...Object.fromEntries(Object.entries(debouncedColumns).filter(([, value]) => value !== '' && value != null)),
  }), [kind, from, to, paid, project, debouncedSearch, debouncedColumns]);
  // Пока столбец не выбран — свежие сверху по той дате, по которой отбор
  const ordering = sortModel.length
    ? `${sortModel[0].sort === 'desc' ? '-' : ''}${ORDERING[sortModel[0].field] ?? sortModel[0].field}`
    : `-${kind.field}`;

  // Другой отбор — другая выборка: прежняя третья страница к ней не относится
  useEffect(() => setPage(0), [filters]);

  const { data, isFetching, isError } = useQuery({
    queryKey: ['payments', 'report', filters, page, pageSize, ordering],
    queryFn: () => getPayments(filters, { page: page + 1, pageSize, ordering }),
    placeholderData: keepPreviousData,
  });

  const kindLabel = (value: DateKind) => t(`payments_report.by_${value}`);
  const chips: FilterChip[] = [
    ...(from || to ? [{ key: 'period', label: `${kindLabel(dateKind)}: ${from ? asDate(from) : '…'} — ${to ? asDate(to) : '…'}`,
      onDelete: () => { setFrom(''); setTo(''); } }] : []),
    ...(paid ? [{ key: 'paid', label: t(`payments_report.${paid}`), onDelete: () => setPaid('') }] : []),
    ...(project ? [{ key: 'project', label: `${t('finance_tabs.project')}: ${projects?.find((row) => row.id === project)?.name ?? project}`,
      onDelete: () => setProject('') }] : []),
    ...buildChips(columnFilters as Record<string, unknown>, [
      { key: 'deal_id', label: t('pages.finances.deal_id_filter') },
      { key: 'status', label: t('table.status'), format: (value) => translatePaymentStatus(String(value)) },
      { key: 'amount_min', label: t('filters_ext.amount_from') },
      { key: 'amount_max', label: t('filters_ext.amount_to') },
      { key: 'payment_type', label: t('table.payment_type'), format: byId(paymentTypes, (row) => row.name) },
      { key: 'manager', label: t('payments_report.responsible'), format: (value) => peopleNames(people, value) },
    ], (key) => setColumnFilter(key as keyof ColumnFilters, (key === 'deal_id' ? null : '') as never)),
  ];

  const columns: GridColDef<PaymentListRow>[] = [
    { field: 'id', headerName: t('table.id'), width: 80,
      renderCell: ({ row }) => <MuiLink component={RouterLink} to={`/finances/${row.id}`} underline="hover">{row.id}</MuiLink> },
    { field: 'client', headerName: t('table.client'), flex: 1, minWidth: 180,
      renderCell: ({ row }) => (row.client
        ? <MuiLink component={RouterLink} to={`/clients/${row.client.id}`} underline="hover">{row.client.full_name}</MuiLink>
        : '—') },
    { field: 'deal', headerName: t('table.deal'), width: 100,
      renderCell: ({ row }) => (row.deal
        ? <MuiLink component={RouterLink} to={`/deals/${row.deal.id}`} underline="hover">№{row.deal.id}</MuiLink>
        : '—') },
    { field: 'amount', headerName: t('table.amount'), width: 170, align: 'right', headerAlign: 'right',
      valueFormatter: (value: string, row: PaymentListRow) => formatMoney(value, row.currency, lang) },
    { field: 'payment_date', headerName: t('payments_report.paid_on'), width: 120,
      valueFormatter: (value: string | null) => formatDate(value, lang) || '—' },
    { field: 'created_at', headerName: t('payments_report.created'), width: 160,
      valueFormatter: (value: string | null) => formatDateTime(value, lang) },
    { field: 'due_date', headerName: t('payments_report.due'), width: 120,
      valueFormatter: (value: string | null) => formatDate(value, lang) },
    { field: 'status', headerName: t('table.status'), width: 140,
      renderCell: ({ row }) => <Chip size="small" label={translatePaymentStatus(row.status)} color={STATUS_COLOR[row.status] ?? 'default'} /> },
    { field: 'payment_type', headerName: t('table.payment_type'), flex: 1, minWidth: 140 },
    { field: 'responsible_employee', headerName: t('payments_report.responsible'), flex: 1, minWidth: 140, sortable: false },
  ];

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
      <Typography variant="body2" color="text.secondary">{t('payments_report.hint')}</Typography>
      <Grid container spacing={2} alignItems="center">
        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
          <FormControl fullWidth size="small">
            <InputLabel>{t('payments_report.date_kind')}</InputLabel>
            <Select value={dateKind} label={t('payments_report.date_kind')}
              onChange={(event) => { setDateKind(event.target.value as DateKind); setSortModel([]); }}>
              {(['payment', 'created', 'due'] as DateKind[]).map((value) => (
                <MenuItem key={value} value={value}>{kindLabel(value)}</MenuItem>
              ))}
            </Select>
          </FormControl>
        </Grid>
        <Grid size={{ xs: 6, md: 2 }}>
          <LocalizedDateField label={t('report_builder.from')} value={from || null} onChange={(value) => setFrom(value ?? '')} size="small" fullWidth />
        </Grid>
        <Grid size={{ xs: 6, md: 2 }}>
          <LocalizedDateField label={t('report_builder.to')} value={to || null} onChange={(value) => setTo(value ?? '')} size="small" fullWidth />
        </Grid>
      </Grid>

      <FilterBar
        quick={<TextField fullWidth size="small" label={t('filters_ext.client_phone_contract')} value={search}
          onChange={(event) => setSearch(event.target.value)} />}
        // Кто выбран — видно на кнопке сотрудников; метка остаётся только в окне выгрузки
        chips={chips.filter((chip) => chip.key !== 'manager' && chip.key !== 'period')}
        people={<PeopleFilter label={t('payments_report.responsible')} options={people} value={splitPeople(columnFilters.manager)}
          onChange={(keys) => setColumnFilter('manager', joinPeople(keys) ?? '')} storageKey="payments-report" />}
        onReset={() => { setPaid(''); setProject(''); setColumnFilters((current) => ({ manager: current.manager })); }}
        resultCount={data?.count}
        // Файл — со всеми платежами отбора, не только с видимой страницей
        actions={<ExportButton resource="PAYMENT" endpoint="/finances/payments/" filters={{ ...filters, ordering }}
          storageKey="payments-report" chips={chips} search={debouncedSearch} />}
      >
        {/* По полю на каждый столбец таблицы; даты — вид и период над строкой */}
        <Grid container spacing={2}>
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <TextField fullWidth size="small" type="number" label={t('pages.finances.deal_id_filter')}
              value={columnFilters.deal_id ?? ''}
              onChange={(event) => setColumnFilter('deal_id', event.target.value ? Number(event.target.value) : null)} />
          </Grid>
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <TextField fullWidth size="small" type="number" label={t('filters_ext.amount_from')}
              value={columnFilters.amount_min ?? ''}
              onChange={(event) => setColumnFilter('amount_min', event.target.value === '' ? '' : Number(event.target.value))} />
          </Grid>
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <TextField fullWidth size="small" type="number" label={t('filters_ext.amount_to')}
              value={columnFilters.amount_max ?? ''}
              onChange={(event) => setColumnFilter('amount_max', event.target.value === '' ? '' : Number(event.target.value))} />
          </Grid>
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <FormControl fullWidth size="small">
              <InputLabel>{t('payments_report.paid_state')}</InputLabel>
              <Select value={paid} label={t('payments_report.paid_state')} onChange={(event) => setPaid(event.target.value as PaidState)}>
                <MenuItem value="">{t('common.all')}</MenuItem>
                <MenuItem value="paid">{t('payments_report.paid')}</MenuItem>
                <MenuItem value="unpaid">{t('payments_report.unpaid')}</MenuItem>
              </Select>
            </FormControl>
          </Grid>
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <FormControl fullWidth size="small">
              <InputLabel>{t('table.status')}</InputLabel>
              <Select value={columnFilters.status ?? ''} label={t('table.status')}
                onChange={(event) => setColumnFilter('status', String(event.target.value))}>
                <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                {STATUSES.map((code) => <MenuItem key={code} value={code}>{translatePaymentStatus(code)}</MenuItem>)}
              </Select>
            </FormControl>
          </Grid>
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <FormControl fullWidth size="small">
              <InputLabel>{t('table.payment_type')}</InputLabel>
              <Select value={columnFilters.payment_type ?? ''} label={t('table.payment_type')}
                onChange={(event) => setColumnFilter('payment_type', event.target.value === '' ? '' : Number(event.target.value))}>
                <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                {(paymentTypes ?? []).map((type) => <MenuItem key={type.id} value={type.id}>{type.name}</MenuItem>)}
              </Select>
            </FormControl>
          </Grid>
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <FormControl fullWidth size="small">
              <InputLabel>{t('finance_tabs.project')}</InputLabel>
              <Select value={project} label={t('finance_tabs.project')} onChange={(event) => setProject(event.target.value as number | '')}>
                <MenuItem value="">{t('common.all')}</MenuItem>
                {(projects ?? []).map((row) => <MenuItem key={row.id} value={row.id}>{row.name}</MenuItem>)}
              </Select>
            </FormControl>
          </Grid>
        </Grid>
      </FilterBar>

      {/* Без даты оплаты неоплаченный платёж в отбор «по дате оплаты» не попадёт */}
      {dateKind === 'payment' && paid !== 'paid' && (from || to) && (
        <Typography variant="caption" color="text.secondary">{t('payments_report.payment_date_note')}</Typography>
      )}
      {isError && !data && <Alert severity="error">{t('errors.load_payments_error')}</Alert>}

      <LocalizedDataGrid
        rows={data?.results ?? []}
        columns={columns}
        loading={isFetching}
        autoHeight
        paginationMode="server"
        sortingMode="server"
        rowCount={data?.count ?? 0}
        sortModel={sortModel}
        onSortModelChange={(model) => { setSortModel(model); setPage(0); }}
        paginationModel={{ page, pageSize }}
        onPaginationModelChange={(model) => {
          setPage(model.pageSize !== pageSize ? 0 : model.page);
          if (model.pageSize !== pageSize) setPageSize(model.pageSize);
        }}
        pageSizeOptions={[25, 50, 100]}
        disableRowSelectionOnClick
      />

      {/* Итоги — по тем же отборам, по всей выборке, а не по странице */}
      <PaymentTotalsBar filters={filters} />
    </Box>
  );
}
