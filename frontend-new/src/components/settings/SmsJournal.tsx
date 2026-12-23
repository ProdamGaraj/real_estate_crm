// real_estate_crm/frontend-new/src/components/settings/SmsJournal.tsx

/**
 * Журнал SMS: что, кому и когда ушло и чем закончилось.
 *
 * Напоминания о платежах уходят сами, и журнал — единственное место, где
 * видно, что они дошли. Поэтому здесь страницы, отбор по каждому столбцу и
 * выгрузка: «кому за неделю не доставлено» — это список для обзвона.
 */

import { useEffect, useMemo, useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router-dom';
import {
  Alert, Box, Chip, FormControl, Grid, IconButton, InputLabel, Link as MuiLink, MenuItem, Select, TextField, Tooltip,
  Typography,
} from '@mui/material';
import RefreshIcon from '@mui/icons-material/Refresh';
import type { GridColDef } from '@mui/x-data-grid';

import { getSmsMessages, SMS_MESSAGES_KEY, type SmsMessage, type SmsMessageFilters, type SmsStatus } from '../../api/sms';
import { useDebouncedValue } from '../../hooks/useDebounce';
import { useGridPageSize } from '../../hooks/useGridPageSize';
import { formatDateTime } from '../../utils/dateLocale';
import { asDate, buildChips } from '../../utils/filterChips';
import ExportButton from '../common/ExportButton';
import FilterBar from '../common/FilterBar';
import LocalizedDataGrid from '../common/LocalizedDataGrid';
import LocalizedDateField from '../common/LocalizedDateField';

const STATUS_COLORS: Record<SmsStatus, 'default' | 'success' | 'error' | 'info'> = {
  PENDING: 'default', SENT: 'info', DELIVERED: 'success', UNDELIVERED: 'error', FAILED: 'error',
};
const STATUSES: SmsStatus[] = ['PENDING', 'SENT', 'DELIVERED', 'UNDELIVERED', 'FAILED'];
const PURPOSES = ['PAYMENT_REMINDER', 'MANUAL', 'TEST'] as const;
const PROVIDER_NAMES = { ESKIZ: 'Eskiz', PLAYMOBILE: 'SMS Xabar' } as const;

export default function SmsJournal({ company }: { company: number | null }) {
  const { t, i18n } = useTranslation();
  const [fields, setFields] = useState<SmsMessageFilters>({});
  const set = <K extends keyof SmsMessageFilters>(key: K, value: SmsMessageFilters[K]) =>
    setFields((current) => ({ ...current, [key]: value }));
  const debounced = useDebouncedValue(fields);
  const { pageSize, setPageSize } = useGridPageSize('sms-journal');
  const [page, setPage] = useState(0);

  const filters = useMemo<SmsMessageFilters>(() => ({
    ...(company ? { company } : {}),
    ...Object.fromEntries(Object.entries(debounced).filter(([, value]) => value)),
  }), [company, debounced]);
  // Другой отбор — другая выборка: прежняя третья страница к ней не относится
  useEffect(() => setPage(0), [filters]);

  const { data, isFetching, isError, refetch } = useQuery({
    queryKey: [...SMS_MESSAGES_KEY, filters, page, pageSize],
    queryFn: () => getSmsMessages(filters, page + 1, pageSize),
    placeholderData: keepPreviousData,
  });

  const chips = buildChips(fields as Record<string, unknown>, [
    { key: 'date_from', label: t('pages.sms.date_from'), format: asDate },
    { key: 'date_to', label: t('pages.sms.date_to'), format: asDate },
    { key: 'client_name', label: t('table.client') },
    { key: 'phone', label: t('common.phone') },
    { key: 'contract', label: t('pages.sms.col_contract') },
    { key: 'purpose', label: t('pages.sms.col_purpose'), format: (value) => t(`pages.sms.purpose.${value}`) },
    { key: 'text', label: t('pages.sms.text') },
    { key: 'provider', label: t('pages.sms.col_provider'),
      format: (value) => PROVIDER_NAMES[value as keyof typeof PROVIDER_NAMES] },
    { key: 'status', label: t('common.status'), format: (value) => t(`pages.sms.status.${value}`) },
    { key: 'result', label: t('pages.sms.col_result') },
  ], (key) => set(key as keyof SmsMessageFilters, undefined));

  const columns: GridColDef<SmsMessage>[] = [
    { field: 'created_at', headerName: t('pages.sms.col_created'), width: 150,
      valueFormatter: (value: string) => formatDateTime(value, i18n.language) },
    { field: 'client_name', headerName: t('table.client'), flex: 1, minWidth: 150,
      renderCell: ({ row }) => (row.client
        ? <MuiLink component={RouterLink} to={`/clients/${row.client}`} underline="hover">{row.client_name}</MuiLink>
        : '—') },
    { field: 'phone', headerName: t('common.phone'), width: 140 },
    { field: 'contract_number', headerName: t('pages.sms.col_contract'), width: 120,
      renderCell: ({ row }) => (row.deal
        ? <MuiLink component={RouterLink} to={`/deals/${row.deal}`} underline="hover">{row.contract_number || `№${row.deal}`}</MuiLink>
        : '—') },
    { field: 'purpose', headerName: t('pages.sms.col_purpose'), width: 170,
      valueFormatter: (value: string) => t(`pages.sms.purpose.${value}`) },
    { field: 'text', headerName: t('pages.sms.text'), flex: 2, minWidth: 220,
      renderCell: ({ row }) => <Tooltip title={row.text}><span>{row.text}</span></Tooltip> },
    { field: 'provider_label', headerName: t('pages.sms.col_provider'), width: 120,
      valueGetter: (_, row) => (row.provider ? PROVIDER_NAMES[row.provider] : '—') },
    { field: 'status', headerName: t('common.status'), width: 170,
      renderCell: ({ row }) => <Chip size="small" color={STATUS_COLORS[row.status]} label={t(`pages.sms.status.${row.status}`)} /> },
    { field: 'error', headerName: t('pages.sms.col_result'), flex: 1, minWidth: 180,
      renderCell: ({ row }) => (
        <Tooltip title={row.error || row.provider_status}>
          <Typography component="span" variant="body2" color={row.error ? 'error' : 'text.secondary'} noWrap>
            {row.error || row.provider_status || '—'}
          </Typography>
        </Tooltip>
      ) },
  ];

  const textField = (key: 'client_name' | 'contract' | 'text' | 'result', label: string) => (
    <Grid size={{ xs: 12, sm: 6, md: 4 }}>
      <TextField fullWidth size="small" label={label} value={fields[key] ?? ''} onChange={(event) => set(key, event.target.value)} />
    </Grid>
  );
  const choice = (key: 'purpose' | 'provider' | 'status', label: string, options: readonly (readonly [string, string])[]) => (
    <Grid size={{ xs: 12, sm: 6, md: 4 }}>
      <FormControl fullWidth size="small">
        <InputLabel>{label}</InputLabel>
        <Select value={fields[key] ?? ''} label={label} onChange={(event) => set(key, event.target.value as never)}>
          <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
          {options.map(([value, name]) => <MenuItem key={value} value={value}>{name}</MenuItem>)}
        </Select>
      </FormControl>
    </Grid>
  );

  return (
    <Box sx={{ mt: 4 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
        <Typography variant="subtitle1" fontWeight="medium">{t('pages.sms.journal')}</Typography>
        <Tooltip title={t('common.refresh')}>
          <span>
            <IconButton size="small" onClick={() => refetch()} disabled={isFetching} aria-label={t('common.refresh')}>
              <RefreshIcon fontSize="small" />
            </IconButton>
          </span>
        </Tooltip>
      </Box>
      <FilterBar
        quick={<TextField fullWidth size="small" label={t('common.phone')} value={fields.phone ?? ''}
          onChange={(event) => set('phone', event.target.value)} />}
        chips={chips} onReset={() => setFields({})} resultCount={data?.count}
        actions={<ExportButton resource="CLIENT" endpoint="/sms-messages/" filters={filters} storageKey="sms" chips={chips} />}
      >
        <Grid container spacing={2}>
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <LocalizedDateField label={t('pages.sms.date_from')} value={fields.date_from} onChange={(value) => set('date_from', value ?? '')} />
          </Grid>
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <LocalizedDateField label={t('pages.sms.date_to')} value={fields.date_to} onChange={(value) => set('date_to', value ?? '')} />
          </Grid>
          {textField('client_name', t('table.client'))}
          {textField('contract', t('pages.sms.col_contract'))}
          {choice('purpose', t('pages.sms.col_purpose'), PURPOSES.map((code) => [code, t(`pages.sms.purpose.${code}`)] as const))}
          {textField('text', t('pages.sms.text'))}
          {choice('provider', t('pages.sms.col_provider'), Object.entries(PROVIDER_NAMES))}
          {choice('status', t('common.status'), STATUSES.map((code) => [code, t(`pages.sms.status.${code}`)] as const))}
          {textField('result', t('pages.sms.col_result'))}
        </Grid>
      </FilterBar>
      {isError && !data && <Alert severity="error">{t('common.error')}</Alert>}
      <LocalizedDataGrid
        rows={data?.results ?? []}
        columns={columns}
        loading={isFetching}
        autoHeight
        disableColumnSorting
        paginationMode="server"
        rowCount={data?.count ?? 0}
        paginationModel={{ page, pageSize }}
        onPaginationModelChange={(model) => {
          setPage(model.pageSize !== pageSize ? 0 : model.page);
          if (model.pageSize !== pageSize) setPageSize(model.pageSize);
        }}
        pageSizeOptions={[25, 50, 100]}
        disableRowSelectionOnClick
      />
    </Box>
  );
}
