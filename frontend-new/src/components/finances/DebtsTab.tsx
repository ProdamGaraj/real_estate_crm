// src/components/finances/DebtsTab.tsx
//
// Задолженность: должники по договорам.
//
// Строка — договор (или взнос по брони без сделки): клиент, телефон, сумма
// просроченных платежей, сколько дней длится просрочка, ответственный.
// Самые давние долги сверху, выгрузка в Excel — с теми же фильтрами.
// Звонок клиенту — в одно касание по номеру.

import { useState } from 'react';
import {
  Alert, Box, Button, IconButton, Link as MuiLink, Paper, Stack, TextField, Tooltip, Typography,
} from '@mui/material';
import type { GridColDef } from '@mui/x-data-grid';
import FileDownloadIcon from '@mui/icons-material/FileDownload';
import PhoneIcon from '@mui/icons-material/Phone';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router-dom';
import LocalizedDataGrid from '../common/LocalizedDataGrid';
import { downloadDebts, getDebts, type DebtRow, type FinanceScopeFilters } from '../../api/finances';
import { formatMoney } from '../../utils/currency';
import { useDebouncedValue } from '../../hooks/useDebounce';
import { getDateLocale } from '../../utils/dateLocale';
import FinanceScopeSelects from './FinanceScopeSelects';

export default function DebtsTab() {
  const { t, i18n } = useTranslation();
  const [scope, setScope] = useState<FinanceScopeFilters>({});
  const [search, setSearch] = useState('');
  const debouncedSearch = useDebouncedValue(search.trim(), 300);
  const filters = { ...scope, search: debouncedSearch };

  const { data, isFetching, isError } = useQuery({
    queryKey: ['debts', filters],
    queryFn: () => getDebts(filters),
    placeholderData: keepPreviousData,
  });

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
      <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap sx={{ mb: 2 }}>
        <TextField
          size="small"
          label={t('finance_tabs.debt_search')}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          sx={{ minWidth: 260 }}
        />
        <FinanceScopeSelects value={scope} onChange={setScope} />
        <Box sx={{ flex: 1 }} />
        <Button variant="outlined" startIcon={<FileDownloadIcon />} onClick={() => downloadDebts(filters)}>Excel</Button>
      </Stack>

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
        initialState={{
          sorting: { sortModel: [{ field: 'days_overdue', sort: 'desc' }] },
          pagination: { paginationModel: { pageSize: 50 } },
        }}
        pageSizeOptions={[25, 50, 100]}
        disableRowSelectionOnClick
      />
    </Box>
  );
}
