// src/components/finances/DebtsTab.tsx
//
// Задолженность: должники по договорам.
//
// Строка — договор (или взнос по брони без сделки): клиент, телефон, сумма
// просроченных платежей, сколько дней длится просрочка, ответственный.
// Самые давние долги сверху. У каждого столбца свой отбор (окно «Фильтры»),
// выгрузка в Excel — с теми же отборами и выбором столбцов, как у других
// списков. Звонок клиенту — в одно касание по номеру.

import { useState } from 'react';
import {
  Alert, Box, Grid, IconButton, Link as MuiLink, MenuItem, Paper, TextField, Tooltip, Typography,
} from '@mui/material';
import type { GridColDef, GridSortModel } from '@mui/x-data-grid';
import PhoneIcon from '@mui/icons-material/Phone';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router-dom';
import LocalizedDataGrid from '../common/LocalizedDataGrid';
import FilterBar from '../common/FilterBar';
import ExportButton from '../common/ExportButton';
import PeopleFilter from '../common/PeopleFilter';
import { LocalizedDateField } from '../common/LocalizedDateField';
import { getDebts, type DebtFilters, type DebtRow } from '../../api/finances';
import { getProjects } from '../../api/projects';
import { formatMoney } from '../../utils/currency';
import { useDebouncedValue } from '../../hooks/useDebounce';
import { joinPeople, peopleNames, splitPeople, usePeopleOptions } from '../../hooks/usePeopleOptions';
import { getDateLocale } from '../../utils/dateLocale';
import { asDate, buildChips, byId } from '../../utils/filterChips';

// Столбец таблицы → сортировка на сервере: файл Excel идёт в порядке таблицы
const ORDERING_FIELDS: Record<string, string> = {
  debt_in_base: 'debt',
  days_overdue: 'days',
  client: 'client',
  oldest_due_date: 'oldest_due_date',
};

export default function DebtsTab() {
  const { t, i18n } = useTranslation();
  const [filters, setFilters] = useState<DebtFilters>({});
  const setFilter = <K extends keyof DebtFilters>(key: K, value: DebtFilters[K]) =>
    setFilters((current) => ({ ...current, [key]: value }));
  const debouncedFilters = useDebouncedValue(filters, 300);
  const [sortModel, setSortModel] = useState<GridSortModel>([{ field: 'days_overdue', sort: 'desc' }]);
  const sort = sortModel[0];
  const ordering = sort && ORDERING_FIELDS[sort.field]
    ? `${sort.sort === 'desc' ? '-' : ''}${ORDERING_FIELDS[sort.field]}`
    : undefined;

  const { data: projects } = useQuery({ queryKey: ['projects'], queryFn: () => getProjects() });
  const buildings = (projects ?? [])
    .filter((project) => !filters.project || project.id === filters.project)
    .flatMap((project) => project.buildings ?? []);
  // Ответственные — те же, что в списке платежей: долг состоит из его строк
  const people = usePeopleOptions('/finances/payments/');

  const { data, isFetching, isError } = useQuery({
    queryKey: ['debts', debouncedFilters],
    queryFn: () => getDebts(debouncedFilters),
    placeholderData: keepPreviousData,
  });
  const currency = data?.currency ?? '';

  const filterChips = buildChips(filters as Record<string, unknown>, [
    { key: 'contract', label: t('finance_tabs.contract') },
    { key: 'client', label: t('table.client') },
    { key: 'phone', label: t('common.phone') },
    { key: 'project', label: t('finance_tabs.project'), format: byId(projects, (row) => row.name) },
    { key: 'building', label: t('list_filters.building'), format: byId(buildings, (row) => row.name) },
    { key: 'unit', label: t('finance_tabs.unit') },
    { key: 'debt_min', label: t('finance_tabs.debt_min') },
    { key: 'debt_max', label: t('finance_tabs.debt_max') },
    { key: 'days_min', label: t('finance_tabs.days_min') },
    { key: 'days_max', label: t('finance_tabs.days_max') },
    { key: 'since_after', label: t('finance_tabs.since_after'), format: asDate },
    { key: 'since_before', label: t('finance_tabs.since_before'), format: asDate },
    { key: 'count_min', label: t('finance_tabs.count_min') },
    { key: 'count_max', label: t('finance_tabs.count_max') },
    { key: 'manager', label: t('people.responsible'), format: (value) => peopleNames(people, value) },
  ], (key) => setFilters((current) => ({ ...current, [key]: '' })));

  const textField = (key: keyof DebtFilters, label: string, type: 'text' | 'number' = 'text', helperText?: string) => (
    <Grid size={{ xs: 12, sm: 6, md: 4 }}>
      <TextField
        fullWidth size="small" type={type} label={label} helperText={helperText}
        value={filters[key] ?? ''}
        onChange={(event) => setFilter(key, event.target.value as never)}
        slotProps={type === 'number' ? { htmlInput: { min: 0 } } : undefined}
      />
    </Grid>
  );

  const columns: GridColDef<DebtRow>[] = [
    {
      field: 'contract', headerName: t('finance_tabs.contract'), width: 140,
      valueGetter: (_, row) => row.deal ? (row.deal.contract_number || `№${row.deal.id}`) : `${t('finance_tabs.booking')} №${row.booking_id}`,
      renderCell: ({ row, value }) => row.deal
        ? <MuiLink component={RouterLink} to={`/deals/${row.deal.id}`} underline="hover">{value}</MuiLink>
        : row.booking_id
          ? <MuiLink component={RouterLink} to={`/bookings/${row.booking_id}`} underline="hover">{value}</MuiLink>
          : value,
    },
    {
      field: 'client', headerName: t('table.client'), flex: 1, minWidth: 180,
      valueGetter: (_, row) => row.client.full_name,
      renderCell: ({ row }) => (
        <MuiLink component={RouterLink} to={`/clients/${row.client.id}`} underline="hover" sx={{ fontWeight: 600 }}>
          {row.client.full_name}
        </MuiLink>
      ),
    },
    { field: 'phone', headerName: t('common.phone'), width: 150, valueGetter: (_, row) => row.client.phone ?? '' },
    { field: 'property', headerName: t('finance_tabs.property'), flex: 1, minWidth: 160 },
    {
      field: 'debt_in_base', headerName: t('finance_tabs.debt'), width: 170, type: 'number',
      renderCell: ({ row }) => (
        <Typography variant="body2" color="error" sx={{ fontWeight: 700, lineHeight: 'inherit' }}>
          {formatMoney(row.debt, row.currency, i18n.language)}
        </Typography>
      ),
    },
    {
      field: 'days_overdue', headerName: t('finance_tabs.days_overdue'), width: 120, type: 'number',
      renderCell: ({ value }) => (
        <Typography variant="body2" color="error" sx={{ lineHeight: 'inherit' }}>
          {t('finance_tabs.days', { count: value })}
        </Typography>
      ),
    },
    {
      field: 'oldest_due_date', headerName: t('finance_tabs.since'), width: 120,
      valueFormatter: (value: string) => new Date(value).toLocaleDateString(getDateLocale(i18n.language)),
    },
    { field: 'count', headerName: t('finance_tabs.overdue_payments'), width: 110, type: 'number' },
    { field: 'responsible', headerName: t('finance_tabs.responsible'), width: 170 },
    {
      field: 'call', headerName: '', width: 60, sortable: false, filterable: false,
      renderCell: ({ row }) => row.client.phone ? (
        <Tooltip title={t('finance_tabs.call')}>
          <IconButton size="small" component="a" href={`tel:${row.client.phone}`}><PhoneIcon fontSize="small" /></IconButton>
        </Tooltip>
      ) : null,
    },
  ];

  return (
    <Box>
      <FilterBar
        quick={(
          <TextField
            fullWidth size="small" label={t('finance_tabs.debt_search')}
            value={filters.search ?? ''}
            onChange={(event) => setFilter('search', event.target.value)}
          />
        )}
        // Кто выбран — видно на кнопке сотрудников; метка остаётся только в окне выгрузки
        chips={filterChips.filter((chip) => chip.key !== 'manager')}
        people={<PeopleFilter label={t('people.responsible')} options={people} value={splitPeople(filters.manager)}
          onChange={(keys) => setFilter('manager', joinPeople(keys) ?? '')} storageKey="debts" />}
        onReset={() => setFilters((current) => ({ search: current.search, manager: current.manager }))}
        resultCount={data?.count}
        title={t('finance_tabs.debt_filters_title')}
        actions={<ExportButton resource="PAYMENT" endpoint="/finances/debts/" filters={{ ...debouncedFilters, ordering }}
          storageKey="debts" chips={filterChips} search={filters.search} />}
      >
        {/* По полю на каждый столбец таблицы, в том же порядке */}
        <Grid container spacing={2}>
          {textField('contract', t('finance_tabs.contract'))}
          {textField('client', t('table.client'))}
          {textField('phone', t('common.phone'))}
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <TextField
              select fullWidth size="small" label={t('finance_tabs.project')}
              value={filters.project ?? ''}
              onChange={(event) => {
                const value = String(event.target.value);
                setFilters((current) => ({ ...current, project: value ? Number(value) : '', building: '' }));
              }}
            >
              <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
              {(projects ?? []).map((project) => <MenuItem key={project.id} value={project.id}>{project.name}</MenuItem>)}
            </TextField>
          </Grid>
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <TextField
              select fullWidth size="small" label={t('list_filters.building')}
              value={filters.building ?? ''}
              onChange={(event) => {
                const value = String(event.target.value);
                setFilter('building', value ? Number(value) : '');
              }}
            >
              <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
              {buildings.map((building) => <MenuItem key={building.id} value={building.id}>{building.name}</MenuItem>)}
            </TextField>
          </Grid>
          {textField('unit', t('finance_tabs.unit'))}
          {textField('debt_min', t('finance_tabs.debt_min'), 'number', currency ? t('finance_tabs.debt_currency_hint', { currency }) : undefined)}
          {textField('debt_max', t('finance_tabs.debt_max'), 'number', currency ? t('finance_tabs.debt_currency_hint', { currency }) : undefined)}
          <Grid size={{ xs: 12, sm: 6, md: 4 }} />
          {textField('days_min', t('finance_tabs.days_min'), 'number')}
          {textField('days_max', t('finance_tabs.days_max'), 'number')}
          <Grid size={{ xs: 12, sm: 6, md: 4 }} />
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <LocalizedDateField label={t('finance_tabs.since_after')} value={filters.since_after || null}
              onChange={(value) => setFilter('since_after', value ?? '')} />
          </Grid>
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <LocalizedDateField label={t('finance_tabs.since_before')} value={filters.since_before || null}
              onChange={(value) => setFilter('since_before', value ?? '')} />
          </Grid>
          <Grid size={{ xs: 12, sm: 6, md: 4 }} />
          {textField('count_min', t('finance_tabs.count_min'), 'number')}
          {textField('count_max', t('finance_tabs.count_max'), 'number')}
        </Grid>
      </FilterBar>

      {isError && <Alert severity="error" sx={{ mb: 2 }}>{t('errors.load_payments_error')}</Alert>}
      {data && data.missing_rates.length > 0 && (
        <Alert severity="warning" sx={{ mb: 2 }}>{t('pages.finances.missing_rates', { currencies: data.missing_rates.join(', ') })}</Alert>
      )}

      <Paper variant="outlined" sx={{ p: 1.5, mb: 2, display: 'flex', gap: 3, flexWrap: 'wrap' }}>
        <Typography>
          {t('finance_tabs.debtors', { count: data?.count ?? 0 })}
        </Typography>
        <Typography sx={{ fontWeight: 700 }} color="error">
          {t('finance_tabs.total_debt')}: {formatMoney(data?.total ?? 0, data?.currency, i18n.language)}
        </Typography>
        {data && (
          <Typography color="text.secondary">
            {t('finance_tabs.as_of', { date: new Date(data.as_of).toLocaleDateString(getDateLocale(i18n.language)) })}
          </Typography>
        )}
      </Paper>

      <LocalizedDataGrid
        rows={data?.results ?? []}
        columns={columns}
        getRowId={(row) => row.key}
        loading={isFetching}
        autoHeight
        sortModel={sortModel}
        onSortModelChange={setSortModel}
        initialState={{ pagination: { paginationModel: { pageSize: 50 } } }}
        pageSizeOptions={[25, 50, 100]}
        disableRowSelectionOnClick
      />
    </Box>
  );
}
