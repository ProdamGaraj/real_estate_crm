// real_estate_crm/frontend-new/src/components/finances/PaymentTotalsBar.tsx

import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Alert, Box, Divider, Paper, Stack, Typography } from '@mui/material';
import { getPaymentTotals, type PaymentFilters, type PaymentTotalsRow } from '../../api/finances';
import { formatMoney } from '../../utils/currency';

/**
 * Итоги под списком платежей: план, оплачено, остаток, просрочено.
 *
 * Заказчик: «В разделе "Финансы" 774 платежа, но общая сумма не
 * отображается». Итоги приходят с сервера по тем же фильтрам, что и
 * список, поэтому цифра всегда относится к тому, что на экране,
 * а не к первой странице таблицы.
 *
 * Суммы разных валют не складываются в одно число: по строке на валюту
 * плюс общий итог в валюте сделок компании, когда валют больше одной.
 */

interface PaymentTotalsBarProps {
  filters: PaymentFilters;
}

const Figure = ({ label, value, currency, color }: {
  label: string; value: number; currency: string; color?: string;
}) => {
  const { i18n } = useTranslation();
  return (
    <Box sx={{ minWidth: 0 }}>
      <Typography variant="caption" color="text.secondary" display="block">{label}</Typography>
      <Typography variant="subtitle1" fontWeight="bold" color={color}
                  sx={{ overflowWrap: 'anywhere' }}>
        {formatMoney(value, currency, i18n.language)}
      </Typography>
    </Box>
  );
};

export default function PaymentTotalsBar({ filters }: PaymentTotalsBarProps) {
  const { t } = useTranslation();
  const { data, isLoading, isError } = useQuery({
    queryKey: ['paymentTotals', filters],
    queryFn: () => getPaymentTotals(filters),
  });

  // Пока итоги считаются или не сошлись — список остаётся рабочим,
  // поэтому ошибка здесь не должна рушить страницу
  if (isLoading || isError || !data) return null;

  const row = (totals: PaymentTotalsRow, title: string, key: string) => (
    <Stack key={key} direction="row" spacing={3} flexWrap="wrap" useFlexGap
           alignItems="flex-start">
      <Box sx={{ minWidth: 120 }}>
        <Typography variant="caption" color="text.secondary" display="block">
          {t('finances.totals_count', { count: totals.count })}
        </Typography>
        <Typography variant="subtitle1" fontWeight="bold">{title}</Typography>
      </Box>
      <Figure label={t('finances.total_plan')} value={totals.total_sum} currency={totals.currency} />
      <Figure label={t('finances.total_paid')} value={totals.paid_sum} currency={totals.currency}
              color="success.main" />
      <Figure label={t('finances.total_remaining')} value={totals.remaining_sum}
              currency={totals.currency} />
      <Figure label={t('finances.total_overdue')} value={totals.overdue_sum}
              currency={totals.currency} color="error.main" />
    </Stack>
  );

  const manyCurrencies = data.by_currency.length > 1;

  return (
    <Paper sx={{ p: 2 }}>
      <Stack spacing={2} divider={<Divider flexItem />}>
        {data.by_currency.length === 0 && (
          <Typography color="text.secondary">{t('finances.totals_empty')}</Typography>
        )}
        {data.by_currency.map((totals) => row(totals, totals.currency, totals.currency))}
        {manyCurrencies && row(
          data.in_base,
          t('finances.totals_in_base', { currency: data.in_base.currency }),
          'in_base',
        )}
      </Stack>
      {manyCurrencies && data.in_base.missing_rates.length > 0 && (
        <Alert severity="warning" sx={{ mt: 2 }}>
          {t('pages.finances.missing_rates', {
            currencies: data.in_base.missing_rates.join(', '),
          })}
        </Alert>
      )}
    </Paper>
  );
}
