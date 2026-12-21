// real_estate_crm/frontend-new/src/components/finances/AcceptPaymentDialog.tsx

import { useEffect, useState } from 'react';
import {
  Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle, FormControl,
  InputLabel, MenuItem, Select, Stack, Typography,
} from '@mui/material';
import { useTranslation } from 'react-i18next';
import type { Payment, PaymentUpdatePayload } from '../../api/finances';
import LocalizedDateField from '../common/LocalizedDateField';
import { formatMoney } from '../../utils/currency';

/**
 * Приём оплаты по строке графика: дата, когда деньги реально пришли, и вид оплаты.
 *
 * Раньше «Отметить оплаченным» ставило текущий день без вопросов: платёж,
 * поступивший 25-го, попадал в систему 30-м числом, и исправить это можно
 * было только отменой оплаты и повторной отметкой — снова сегодняшней.
 *
 * Суммы здесь нет намеренно: график обязан сходиться со стоимостью договора,
 * поэтому сумма правится в графике сделки, где эта проверка и выполняется.
 */

export type AcceptPaymentMode = 'accept' | 'edit';

/**
 * Что нужно окну от платежа. Строка графика, строка календаря и строка
 * списка дня несут эти поля одинаково — окно принимает любую из них
 */
export type AcceptablePayment = Pick<Payment, 'amount' | 'currency' | 'due_date' | 'payment_date' | 'method'>;

interface AcceptPaymentDialogProps {
  open: boolean;
  payment: AcceptablePayment | null;
  mode: AcceptPaymentMode;
  isPending?: boolean;
  onClose: () => void;
  onSubmit: (payload: PaymentUpdatePayload) => void;
}

/** Локальная дата: toISOString() до 05:00 по Ташкенту даёт вчерашний день */
const todayIso = () => {
  const now = new Date();
  return [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, '0'),
    String(now.getDate()).padStart(2, '0'),
  ].join('-');
};

export default function AcceptPaymentDialog({
  open, payment, mode, isPending = false, onClose, onSubmit,
}: AcceptPaymentDialogProps) {
  const { t, i18n } = useTranslation();
  const [paymentDate, setPaymentDate] = useState<string | null>(todayIso());
  const [method, setMethod] = useState<'CASH' | 'CASHLESS'>('CASHLESS');

  // Диалог переиспользуется для разных платежей — значения берём заново
  // при каждом открытии, иначе в нём оставались данные предыдущего платежа
  useEffect(() => {
    if (!open || !payment) return;
    setPaymentDate(payment.payment_date || todayIso());
    setMethod(payment.method === 'CASH' ? 'CASH' : 'CASHLESS');
  }, [open, payment]);

  if (!payment) return null;

  const title = mode === 'accept' ? t('finances.accept_payment') : t('finances.edit_fact_date');
  const changed = paymentDate !== payment.payment_date || method !== payment.method;

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="xs">
      <DialogTitle>{title}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ pt: 1 }}>
          <Typography>
            <b>{t('pages.finances.amount')}:</b>{' '}
            {formatMoney(payment.amount, payment.currency, i18n.language)}
          </Typography>
          <Typography variant="body2" color="text.secondary">
            {t('pages.finances.due_date')}: {new Date(payment.due_date).toLocaleDateString()}
          </Typography>

          <LocalizedDateField
            label={t('finances.fact_date')}
            value={paymentDate}
            onChange={setPaymentDate}
            maxDate={new Date()}
          />

          <FormControl fullWidth size="small">
            <InputLabel>{t('pages.payments.method')}</InputLabel>
            <Select
              value={method}
              label={t('pages.payments.method')}
              onChange={(event) => setMethod(event.target.value as 'CASH' | 'CASHLESS')}
            >
              <MenuItem value="CASH">{t('statuses.payment_method.CASH')}</MenuItem>
              <MenuItem value="CASHLESS">{t('statuses.payment_method.CASHLESS')}</MenuItem>
            </Select>
          </FormControl>

          <Alert severity="info">{t('finances.accept_payment_hint')}</Alert>
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={isPending}>{t('common.cancel')}</Button>
        <Button
          variant="contained"
          disabled={isPending || !paymentDate || (mode === 'edit' && !changed)}
          onClick={() => onSubmit({ payment_date: paymentDate, method })}
        >
          {t('common.save')}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
