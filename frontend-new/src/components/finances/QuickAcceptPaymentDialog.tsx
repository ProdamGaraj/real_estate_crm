// src/components/finances/QuickAcceptPaymentDialog.tsx
//
// «Принять платёж» из «Финансов»: окно поверх списка.
//
// Раньше, чтобы отметить оплату, бухгалтер искал сделку, открывал её,
// переходил к шагу «График платежей» и там нажимал «Принять». Здесь —
// выбрал договор, и окно само подсказывает, какой платёж по графику
// ожидается: ближайший неоплаченный. Сумма не правится: график обязан
// сходиться со стоимостью договора (см. AcceptPaymentDialog).

import { useEffect, useMemo, useState } from 'react';
import {
  Alert, Autocomplete, Button, Dialog, DialogActions, DialogContent, DialogTitle, FormControl,
  InputLabel, MenuItem, Select, Stack, TextField, Typography,
} from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { getDealById, getDeals, type DealListItem } from '../../api/deals';
import { updatePayment } from '../../api/finances';
import { formatMoney } from '../../utils/currency';
import { getDateLocale } from '../../utils/dateLocale';
import { extractApiError } from '../../utils/apiError';
import LocalizedDateField from '../common/LocalizedDateField';

interface Props {
  open: boolean;
  onClose: () => void;
  /** Сделка, выбранная заранее (из карточки сделки) */
  dealId?: number | null;
}

const UNPAID = ['PENDING', 'OVERDUE'];

/** Локальная дата: toISOString() до 05:00 по Ташкенту даёт вчерашний день */
const todayIso = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
};

export default function QuickAcceptPaymentDialog({ open, onClose, dealId: presetDealId = null }: Props) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [deal, setDeal] = useState<DealListItem | null>(null);
  const [paymentId, setPaymentId] = useState<number | ''>('');
  const [paymentDate, setPaymentDate] = useState<string | null>(todayIso());
  const [method, setMethod] = useState<'CASH' | 'CASHLESS'>('CASHLESS');

  const { data: deals, isLoading: isLoadingDeals } = useQuery({
    queryKey: ['deals', 'for-payment'],
    queryFn: () => getDeals({}),
    enabled: open && !presetDealId,
  });
  const liveDeals = useMemo(
    () => (deals ?? []).filter((row) => !['CANCELLED', 'TERMINATED'].includes(row.status)),
    [deals],
  );
  const selectedDealId = presetDealId ?? deal?.id ?? null;
  const { data: dealDetail, isFetching: isLoadingDeal } = useQuery({
    queryKey: ['deal', String(selectedDealId)],
    queryFn: () => getDealById(Number(selectedDealId)),
    enabled: open && selectedDealId !== null,
  });

  // График по сроку: номер платежа — его место в графике
  const schedule = useMemo(
    () => [...(dealDetail?.payments ?? [])].sort((a, b) => a.due_date.localeCompare(b.due_date) || a.id - b.id),
    [dealDetail],
  );
  const unpaid = schedule.filter((row) => UNPAID.includes(row.status));
  const target = unpaid.find((row) => row.id === paymentId) ?? unpaid[0] ?? null;
  const overdue = unpaid.filter((row) => row.status === 'OVERDUE');
  const overdueSum = overdue.reduce((sum, row) => sum + Number(row.amount), 0);

  useEffect(() => {
    if (!open) return;
    setPaymentId('');
    setPaymentDate(todayIso());
    setMethod('CASHLESS');
    if (!presetDealId) setDeal(null);
  }, [open, presetDealId]);

  const mutation = useMutation({
    mutationFn: () => updatePayment({ id: target!.id, payload: { payment_date: paymentDate, method } }),
    onSuccess: () => {
      for (const key of ['payments', 'paymentTotals', 'paymentCalendar', 'calendarPayments', 'debts', 'deal']) {
        queryClient.invalidateQueries({ queryKey: [key] });
      }
      onClose();
    },
  });

  const locale = getDateLocale(i18n.language);
  const dueLabel = (row: { due_date: string; amount: string; currency: string }) =>
    `${new Date(row.due_date).toLocaleDateString(locale)} — ${formatMoney(row.amount, row.currency, i18n.language)}`;

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>{t('finances.accept_payment')}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ pt: 1 }}>
          {presetDealId ? (
            <Typography>
              <b>{t('finance_tabs.contract')}:</b>{' '}
              {dealDetail ? `${dealDetail.contract_number || `№${dealDetail.id}`} · ${dealDetail.client.full_name}` : '…'}
            </Typography>
          ) : (
            <Autocomplete
              options={liveDeals}
              loading={isLoadingDeals}
              value={deal}
              onChange={(_, value) => { setDeal(value); setPaymentId(''); }}
              getOptionLabel={(row) => [row.contract_number || `№${row.id}`, row.client, row.property].filter(Boolean).join(' · ')}
              renderInput={(params) => <TextField {...params} autoFocus label={t('finance_tabs.choose_deal')} />}
            />
          )}

          {selectedDealId !== null && !isLoadingDeal && dealDetail && (
            unpaid.length === 0 ? (
              <Alert severity="success">{t('finance_tabs.nothing_to_accept')}</Alert>
            ) : (
              <>
                <Alert severity={overdue.length ? 'warning' : 'info'}>
                  {t('finance_tabs.expected_payment', {
                    number: schedule.findIndex((row) => row.id === target?.id) + 1,
                    due: target ? dueLabel(target) : '',
                  })}{' '}
                  {overdue.length
                    ? t('finance_tabs.debt_hint', { count: overdue.length, sum: formatMoney(overdueSum, dealDetail.currency, i18n.language) })
                    : t('finance_tabs.no_debt')}
                </Alert>
                {unpaid.length > 1 && (
                  <FormControl fullWidth size="small">
                    <InputLabel>{t('finance_tabs.schedule_row')}</InputLabel>
                    <Select
                      value={target?.id ?? ''}
                      label={t('finance_tabs.schedule_row')}
                      onChange={(event) => setPaymentId(Number(event.target.value))}
                    >
                      {unpaid.map((row) => (
                        <MenuItem key={row.id} value={row.id}>
                          №{schedule.findIndex((item) => item.id === row.id) + 1} · {dueLabel(row)}
                          {row.status === 'OVERDUE' ? ` · ${t('statuses.payment.overdue')}` : ''}
                        </MenuItem>
                      ))}
                    </Select>
                  </FormControl>
                )}
                <LocalizedDateField
                  label={t('finances.fact_date')}
                  value={paymentDate}
                  onChange={setPaymentDate}
                  maxDate={new Date()}
                />
                <FormControl fullWidth size="small">
                  <InputLabel>{t('pages.payments.method')}</InputLabel>
                  <Select value={method} label={t('pages.payments.method')} onChange={(event) => setMethod(event.target.value as 'CASH' | 'CASHLESS')}>
                    <MenuItem value="CASH">{t('statuses.payment_method.CASH')}</MenuItem>
                    <MenuItem value="CASHLESS">{t('statuses.payment_method.CASHLESS')}</MenuItem>
                  </Select>
                </FormControl>
                <Typography variant="body2" color="text.secondary">{t('finances.accept_payment_hint')}</Typography>
              </>
            )
          )}
          {mutation.isError && <Alert severity="error">{extractApiError(mutation.error, t('errors.update_error'))}</Alert>}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={mutation.isPending}>{t('common.cancel')}</Button>
        <Button variant="contained" disabled={!target || !paymentDate || mutation.isPending} onClick={() => mutation.mutate()}>
          {t('finance_tabs.accept_submit')}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
