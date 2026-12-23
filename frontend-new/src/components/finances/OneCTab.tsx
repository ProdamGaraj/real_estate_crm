// src/components/finances/OneCTab.tsx
//
// Сверка с 1С: что разошлось и требует человека. Оплату, для которой CRM не
// нашла договор, здесь же привязывают к сделке.

import { useState } from 'react';
import {
  Alert, Autocomplete, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle,
  Link as MuiLink, Stack, TextField, Typography,
} from '@mui/material';
import type { GridColDef } from '@mui/x-data-grid';
import FileDownloadIcon from '@mui/icons-material/FileDownload';
import { useMutation, useQueryClient, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router-dom';
import LocalizedDataGrid from '../common/LocalizedDataGrid';
import {
  assignOneCReceipt, downloadOneCReconciliation, type OneCIssue, type OneCIssueType, type OneCReconciliation,
} from '../../api/onec';
import { getDeals, type DealListItem } from '../../api/deals';
import { useAuthStore } from '../../store/authStore';
import { extractApiError } from '../../utils/apiError';
import { formatMoney } from '../../utils/currency';
import { formatDateTime, getDateLocale } from '../../utils/dateLocale';
import { hasPermission } from '../../utils/permissions';

const COLORS: Record<OneCIssueType, 'error' | 'warning' | 'default'> = {
  UNMATCHED: 'error', AMOUNT: 'error', CURRENCY: 'error', TRANSFER: 'warning', ORGANIZATION: 'warning', REJECTED: 'warning', NOT_READY: 'default',
};

function AssignDialog({ issue, onClose }: { issue: OneCIssue; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [deal, setDeal] = useState<DealListItem | null>(null);
  const { data: deals, isLoading } = useQuery({ queryKey: ['deals', 'for-payment'], queryFn: () => getDeals({}) });
  const mutation = useMutation({
    mutationFn: () => assignOneCReceipt({ receipt: issue.receipt_id!, deal: deal!.id }),
    onSuccess: (result) => {
      for (const key of ['onecReconciliation', 'payments', 'paymentTotals', 'paymentCalendar', 'calendarPayments', 'debts', 'deal']) {
        queryClient.invalidateQueries({ queryKey: [key] });
      }
      // Привязана, но график не пересчитан: причину надо прочитать
      if (result.applied) onClose();
    },
  });

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>{t('onec.assign')}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ pt: 1 }}>
          <Typography>
            {formatMoney(issue.onec_amount, issue.currency, i18n.language)}
            {issue.date && ` · ${new Date(issue.date).toLocaleDateString(getDateLocale(i18n.language))}`}
            {issue.contract_number && ` · №${issue.contract_number}`}
          </Typography>
          <Typography variant="body2" color="text.secondary">{issue.note}</Typography>
          <Autocomplete
            options={deals ?? []}
            loading={isLoading}
            value={deal}
            onChange={(_, value) => setDeal(value)}
            getOptionKey={(row) => row.id}
            getOptionLabel={(row) => [row.contract_number || `№${row.id}`, row.client, row.property].filter(Boolean).join(' · ')}
            renderInput={(params) => <TextField {...params} autoFocus label={t('finance_tabs.choose_deal')} />}
          />
          {mutation.data?.note && <Alert severity="warning">{mutation.data.note}</Alert>}
          {mutation.isError && <Alert severity="error">{extractApiError(mutation.error, t('errors.update_error'))}</Alert>}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t('common.close')}</Button>
        <Button variant="contained" disabled={!deal || mutation.isPending || mutation.isSuccess} onClick={() => mutation.mutate()}>
          {t('onec.assign_submit')}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

export default function OneCTab({ data }: { data: OneCReconciliation }) {
  const { t, i18n } = useTranslation();
  const { user } = useAuthStore();
  const canAssign = hasPermission(user, 'EDIT', 'PAYMENT');
  const [assigning, setAssigning] = useState<OneCIssue | null>(null);
  const [type, setType] = useState<OneCIssueType | null>(null);

  const rows = data.results.map((row, index) => ({ ...row, id: index }));
  const present = (Object.keys(COLORS) as OneCIssueType[])
    .map((key) => ({ key, count: rows.filter((row) => row.type === key).length }))
    .filter((item) => item.count > 0);
  const amount = (value: string | null, row: OneCIssue) => (value === null ? '' : formatMoney(value, row.currency, i18n.language));

  const columns: GridColDef<OneCIssue & { id: number }>[] = [
    {
      field: 'type', headerName: t('onec.issue'), width: 200, valueGetter: (_, row) => t(`onec.types.${row.type}`),
      renderCell: ({ row, value }) => <Chip size="small" color={COLORS[row.type]} label={value} />,
    },
    {
      field: 'contract_number', headerName: t('finance_tabs.contract'), width: 105,
      renderCell: ({ row }) => row.deal_id
        ? <MuiLink component={RouterLink} to={`/deals/${row.deal_id}`} underline="hover">{row.contract_number || `№${row.deal_id}`}</MuiLink>
        : row.contract_number || '—',
    },
    { field: 'client', headerName: t('table.client'), flex: 1, minWidth: 130 },
    {
      field: 'crm_amount', headerName: t('onec.in_crm'), type: 'number', width: 145,
      valueGetter: (value) => (value === null ? null : Number(value)), renderCell: ({ row }) => amount(row.crm_amount, row),
    },
    {
      field: 'onec_amount', headerName: t('onec.in_1c'), type: 'number', width: 145,
      valueGetter: (value) => (value === null ? null : Number(value)), renderCell: ({ row }) => amount(row.onec_amount, row),
    },
    { field: 'note', headerName: t('onec.note'), flex: 2, minWidth: 210 },
    ...(canAssign ? [{
      field: 'actions', headerName: '', width: 165, sortable: false,
      renderCell: ({ row }: { row: OneCIssue }) => row.type === 'UNMATCHED'
        ? <Button size="small" onClick={() => setAssigning(row)}>{t('onec.assign_short')}</Button> : null,
    }] : []),
  ];

  return (
    <Box>
      <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap sx={{ mb: 1.5 }}>
        {present.map(({ key, count }) => (
          <Chip key={key} label={`${t(`onec.types.${key}`)}: ${count}`} color={COLORS[key]}
            variant={type === key ? 'filled' : 'outlined'} onClick={() => setType(type === key ? null : key)} />
        ))}
        <Box sx={{ flex: 1 }} />
        <Typography variant="body2" color="text.secondary">
          {t('onec.last_sync')}: {formatDateTime(data.last_sync_at ?? null, i18n.language) || '—'}
        </Typography>
        <Button size="small" startIcon={<FileDownloadIcon />} onClick={() => downloadOneCReconciliation()}>Excel</Button>
      </Stack>
      {data.last_error && <Alert severity="error" sx={{ mb: 1.5, whiteSpace: 'pre-line' }}>{data.last_error}</Alert>}
      {!data.is_active && <Alert severity="info" sx={{ mb: 1.5 }}>{t('onec.inactive')}</Alert>}
      {rows.length === 0
        ? <Alert severity="success">{t('onec.no_issues')}</Alert>
        : (
          <LocalizedDataGrid
            rows={type ? rows.filter((row) => row.type === type) : rows}
            columns={columns}
            autoHeight
            disableRowSelectionOnClick
          />
        )}
      {assigning && <AssignDialog issue={assigning} onClose={() => setAssigning(null)} />}
    </Box>
  );
}
