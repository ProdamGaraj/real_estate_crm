// src/components/deals/DealOverview.tsx
//
// Итоги сделки плитками и блоки «Клиент» и «Объект».
//
// Чтобы ответить клиенту «сколько вы уже заплатили и когда следующий
// платёж», менеджер и бухгалтер раньше листали график платежей и
// складывали строки. Плитки отвечают сразу: сумма договора, первый взнос,
// оплачено с долей, остаток, просрочено, следующий платёж.

import { useState } from 'react';
import { Avatar, Box, Button, Chip, LinearProgress, Link as MuiLink, Paper, Stack, Typography } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import PhoneIcon from '@mui/icons-material/Phone';
import PersonIcon from '@mui/icons-material/Person';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router-dom';
import type { Deal } from '../../api/deals';
import { formatMoney } from '../../utils/currency';
import { getDateLocale } from '../../utils/dateLocale';
import type { DealTotals } from '../../utils/dealTotals';

function Tile({ label, value, sub, color, progress }: {
  label: string; value: string; sub?: string; color?: string; progress?: number;
}) {
  return (
    <Paper variant="outlined" sx={{ p: 1.5, minWidth: 0 }}>
      <Typography variant="caption" color="text.secondary">{label}</Typography>
      <Typography variant="subtitle1" sx={{ fontWeight: 700, color, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
        {value}
      </Typography>
      {sub && <Typography variant="caption" color="text.secondary" component="div" noWrap>{sub}</Typography>}
      {progress !== undefined && (
        <LinearProgress variant="determinate" value={Math.min(100, progress)} color="success" sx={{ mt: 0.5, height: 4, borderRadius: 2 }} />
      )}
    </Paper>
  );
}

export function DealTiles({ deal, totals }: { deal: Deal; totals: DealTotals }) {
  const { t, i18n } = useTranslation();
  const theme = useTheme();
  const locale = getDateLocale(i18n.language);
  const money = (value: number | string) => formatMoney(value, deal.currency, i18n.language);
  const share = (value: number) => (totals.contractPrice > 0 ? Math.round((value / totals.contractPrice) * 100) : 0);
  const date = (value: string) => new Date(value).toLocaleDateString(locale);
  // У отменённой и расторгнутой сделки денег по графику не ждут: «всё
  // оплачено» под следующим платежом вводило бы в заблуждение
  const isClosed = deal.status === 'CANCELLED' || deal.status === 'TERMINATED';

  return (
    <Box sx={{ display: 'grid', gap: 1, gridTemplateColumns: { xs: 'repeat(2, minmax(0, 1fr))', md: 'repeat(3, minmax(0, 1fr))', lg: 'repeat(6, minmax(0, 1fr))' } }}>
      <Tile
        label={t('deal_card.contract_sum')}
        value={money(totals.contractPrice)}
        sub={totals.months ? t('deal_card.term_months', { count: totals.months }) : deal.currency}
      />
      <Tile
        label={t('deal_card.first_payment')}
        value={totals.first ? money(totals.first.amount) : '—'}
        sub={totals.first ? `${share(Number(totals.first.amount))}% · ${date(totals.first.due_date)}` : undefined}
      />
      <Tile
        label={t('deal_card.paid')}
        value={money(totals.paid)}
        color={theme.palette.success.main}
        sub={`${share(totals.paid)}% · ${t('deal_card.payments', { count: totals.paidCount })}`}
        progress={share(totals.paid)}
      />
      <Tile
        label={t('deal_card.remaining')}
        value={money(totals.remaining)}
        sub={t('deal_card.payments', { count: totals.remainingCount })}
      />
      <Tile
        label={t('deal_card.overdue')}
        value={money(totals.overdue)}
        color={totals.overdue > 0 ? theme.palette.error.main : theme.palette.success.main}
        sub={totals.overdueCount ? t('deal_card.payments', { count: totals.overdueCount }) : t('deal_card.no_debt')}
      />
      <Tile
        label={t('deal_card.next_payment')}
        value={totals.next ? date(totals.next.due_date) : '—'}
        sub={totals.next ? money(totals.next.amount) : isClosed ? t(`statuses.deal.${deal.status}`) : t('deal_card.nothing_due')}
        color={totals.next?.status === 'OVERDUE' ? theme.palette.error.main : undefined}
      />
    </Box>
  );
}

export function DealSideCards({ deal }: { deal: Deal }) {
  const { t } = useTranslation();
  // Файла планировки может не быть на диске: битую картинку не показываем
  const [imageFailed, setImageFailed] = useState(false);
  const phone = deal.client.primary_phone_number;
  const layoutImage = deal.property.layout?.main_layout_image;
  const location = deal.property_location;

  return (
    <Stack spacing={1.5}>
      <Paper variant="outlined" sx={{ p: 1.5 }}>
        <Typography variant="overline" color="text.secondary">{t('deal_card.client')}</Typography>
        <Stack direction="row" spacing={1.5} alignItems="center" sx={{ mt: 0.5 }}>
          <Avatar sx={{ bgcolor: 'primary.main' }}><PersonIcon /></Avatar>
          <Box sx={{ minWidth: 0 }}>
            <MuiLink component={RouterLink} to={`/clients/${deal.client.id}`} underline="hover" sx={{ fontWeight: 700 }}>
              {deal.client.full_name}
            </MuiLink>
            {phone && <Typography variant="body2" color="text.secondary">{phone}</Typography>}
          </Box>
        </Stack>
        {phone && (
          <Button size="small" variant="outlined" startIcon={<PhoneIcon />} href={`tel:${phone}`} sx={{ mt: 1 }}>
            {t('deal_card.call')}
          </Button>
        )}
      </Paper>
      <Paper variant="outlined" sx={{ p: 1.5 }}>
        <Typography variant="overline" color="text.secondary">{t('deal_card.property')}</Typography>
        <Typography sx={{ fontWeight: 700 }}>
          {t(`property_types.${deal.property.property_type}`, { defaultValue: deal.property.property_type })} №{deal.property.unit_number}
        </Typography>
        {location && (
          <Typography variant="body2" color="text.secondary">
            {[location.project, location.building].filter(Boolean).join(', ')}
          </Typography>
        )}
        <Stack direction="row" spacing={1} sx={{ mt: 0.75 }} flexWrap="wrap" useFlexGap>
          <Chip size="small" label={`${t('deal_card.floor')} ${deal.property.floor}`} />
          <Chip size="small" label={`${deal.property.area} ${t('common.sqm')}`} />
          {deal.property.entrance && <Chip size="small" label={`${t('deal_card.entrance')} ${deal.property.entrance}`} />}
        </Stack>
        {layoutImage && !imageFailed && (
          <Box
            component="img"
            onError={() => setImageFailed(true)}
            src={layoutImage}
            alt={deal.property.layout?.name || ''}
            sx={{ mt: 1, width: '100%', maxHeight: 180, objectFit: 'contain', borderRadius: 1, border: 1, borderColor: 'divider', bgcolor: 'background.paper' }}
          />
        )}
        {deal.created_by && (
          <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 1 }}>
            {t('deal_card.manager')}: {deal.created_by}
          </Typography>
        )}
      </Paper>
    </Stack>
  );
}

/** История платежей: только поступившие деньги, по дате оплаты */
export function PaymentHistory({ deal, totals }: { deal: Deal; totals: DealTotals }) {
  const { t, i18n } = useTranslation();
  const locale = getDateLocale(i18n.language);
  const paid = totals.schedule
    .filter((row) => row.status === 'PAID')
    .sort((a, b) => (b.payment_date || '').localeCompare(a.payment_date || ''));
  if (paid.length === 0) {
    return <Typography color="text.secondary" sx={{ py: 2 }}>{t('deal_card.no_history')}</Typography>;
  }
  return (
    <Box component="table" sx={{ width: '100%', borderCollapse: 'collapse', '& td, & th': { py: 1, px: 1, borderBottom: 1, borderColor: 'divider', textAlign: 'left' }, '& th': { color: 'text.secondary', fontWeight: 600, fontSize: 13 } }}>
      <thead>
        <tr>
          <th>№</th>
          <th>{t('deal_card.paid_on')}</th>
          <th>{t('deal_card.due')}</th>
          <th style={{ textAlign: 'right' }}>{t('deal_card.amount')}</th>
          <th>{t('pages.payments.method')}</th>
          <th>{t('pages.finances.payment_type')}</th>
        </tr>
      </thead>
      <tbody>
        {paid.map((row) => (
          <tr key={row.id}>
            <td>{totals.schedule.findIndex((item) => item.id === row.id) + 1}</td>
            <td>{row.payment_date ? new Date(row.payment_date).toLocaleDateString(locale) : '—'}</td>
            <td>{new Date(row.due_date).toLocaleDateString(locale)}</td>
            <td style={{ textAlign: 'right', fontWeight: 600 }}>{formatMoney(row.amount, deal.currency, i18n.language)}</td>
            <td>{t(`statuses.payment_method.${row.method}`, { defaultValue: row.method })}</td>
            <td>{row.payment_type}</td>
          </tr>
        ))}
      </tbody>
    </Box>
  );
}
