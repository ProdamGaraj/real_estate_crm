// src/components/finances/PaymentCalendarTab.tsx
//
// Календарь платежей: месяц сеткой и список выбранного дня.
//
// Бухгалтерия спрашивала не «какие платежи есть в графиках», а «сколько и
// от кого ждём в этот день, что пришло, что просрочено». Раньше это
// собирали фильтрами списка и калькулятором.
//
// * Сверху итоги месяца: план, оплачено с долей, осталось, просрочено.
// * В клетке дня — сумма и число платежей; полоска показывает доли:
//   оплачено, ожидается, просрочено.
// * Щелчок по дню — список его платежей справа; Shift+щелчок — период.
//   Из списка — «Принять» (окно приёма оплаты) и выгрузка в Excel.
//
// Все суммы — в валюте сделок компании по курсу на дату платежа.

import { useMemo, useState, type MouseEvent } from 'react';
import {
  Alert, Box, Button, ButtonGroup, Chip, IconButton, LinearProgress, Link as MuiLink, Paper, Stack, Tab, Tabs,
  Tooltip, Typography,
} from '@mui/material';
import { alpha, useTheme } from '@mui/material/styles';
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft';
import ChevronRightIcon from '@mui/icons-material/ChevronRight';
import FileDownloadIcon from '@mui/icons-material/FileDownload';
import PhoneIcon from '@mui/icons-material/Phone';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router-dom';
import {
  downloadCalendarPayments, getCalendarPayments, getPaymentCalendar, updatePayment,
  type CalendarBucket, type CalendarPaymentRow, type CalendarStatusGroup, type FinanceScopeFilters,
  type PaymentUpdatePayload,
} from '../../api/finances';
import { formatMoney, formatNumber } from '../../utils/currency';
import { getDateLocale } from '../../utils/dateLocale';
import { translatePaymentStatus } from '../../utils/translations';
import { useAuthStore } from '../../store/authStore';
import { hasPermission } from '../../utils/permissions';
import { extractApiError } from '../../utils/apiError';
import FinanceScopeSelects from './FinanceScopeSelects';
import AcceptPaymentDialog from './AcceptPaymentDialog';
import HighlightBar from '../common/HighlightBar';
import { useDebouncedValue } from '../../hooks/useDebounce';

const pad = (value: number) => String(value).padStart(2, '0');
const iso = (date: Date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
const parseIso = (value: string) => {
  const [year, month, day] = value.split('-').map(Number);
  return new Date(year, month - 1, day);
};
const addDays = (date: Date, days: number) => new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);
/** Только первая буква заглавная: CSS capitalize делал «2026 Г.» */
const capitalize = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** «88,6 млн»: в клетке календаря полная сумма не помещается */
function useCompactMoney() {
  const { t, i18n } = useTranslation();
  return (value: number) => {
    const abs = Math.abs(value);
    const short = (divider: number, unit: string) =>
      `${formatNumber(value / divider, i18n.language, { maximumFractionDigits: 1 })} ${t(unit)}`;
    if (abs >= 1e9) return short(1e9, 'units.billion_short');
    if (abs >= 1e6) return short(1e6, 'units.million_short');
    if (abs >= 1e3) return short(1e3, 'units.thousand_short');
    return formatNumber(value, i18n.language, { maximumFractionDigits: 0 });
  };
}

interface Selection { from: string; to: string }

const STATUS_COLOR: Record<string, 'success' | 'warning' | 'error' | 'default'> = {
  PAID: 'success', PENDING: 'warning', OVERDUE: 'error',
};

function Kpi({ label, value, sub, color, progress }: {
  label: string; value: string; sub?: string; color?: string; progress?: number;
}) {
  return (
    // На телефоне плитки по две в ряд: иначе сетка месяца уезжала на второй экран
    // Плитки низкие: подпись и пояснение мелким шрифтом, чтобы сетка месяца
    // помещалась на экран ноутбука
    <Paper variant="outlined" sx={{ px: 1.5, py: 1, flex: 1, minWidth: { xs: 'calc(50% - 6px)', sm: 180 } }}>
      <Typography variant="caption" color="text.secondary" component="div" noWrap>{label}</Typography>
      <Typography sx={{ fontWeight: 700, color, lineHeight: 1.3, fontSize: { xs: '0.95rem', sm: '1.1rem' } }} noWrap>{value}</Typography>
      {/* На низком экране (ноутбук с панелями браузера) пояснение прячется — месяц важнее */}
      {sub && <Typography variant="caption" color="text.secondary" component="div" noWrap
        sx={{ lineHeight: 1.3, '@media (max-height: 720px)': { display: 'none' } }}>{sub}</Typography>}
      {progress !== undefined && (
        <LinearProgress variant="determinate" value={Math.min(100, progress)} color="success" sx={{ mt: 0.5, height: 4, borderRadius: 3 }} />
      )}
    </Paper>
  );
}

export default function PaymentCalendarTab() {
  const { t, i18n } = useTranslation();
  const theme = useTheme();
  const queryClient = useQueryClient();
  const compact = useCompactMoney();
  const { user } = useAuthStore();
  const canAccept = hasPermission(user, 'EDIT', 'PAYMENT');
  const locale = getDateLocale(i18n.language);

  const today = new Date();
  const [month, setMonth] = useState(() => new Date(today.getFullYear(), today.getMonth(), 1));
  const [selection, setSelection] = useState<Selection>({ from: iso(today), to: iso(today) });
  const [anchor, setAnchor] = useState(iso(today));
  const [scope, setScope] = useState<FinanceScopeFilters>({});
  const [group, setGroup] = useState<CalendarStatusGroup | 'all'>('all');
  const [acceptTarget, setAcceptTarget] = useState<CalendarPaymentRow | null>(null);
  const [acceptError, setAcceptError] = useState<string | null>(null);
  // Подсветка: дни с платежами найденного клиента или договора. Календарь
  // показывает весь месяц, совпадения выделяются, остальное гаснет
  const [highlight, setHighlight] = useState('');
  const highlightQuery = useDebouncedValue(highlight.trim(), 300);

  const monthStart = iso(month);
  const monthEnd = iso(new Date(month.getFullYear(), month.getMonth() + 1, 0));

  const { data: calendar, isFetching, isError } = useQuery({
    queryKey: ['paymentCalendar', monthStart, monthEnd, scope, highlightQuery],
    queryFn: () => getPaymentCalendar({ date_from: monthStart, date_to: monthEnd, ...scope, highlight: highlightQuery }),
    placeholderData: keepPreviousData,
  });
  const highlightActive = Boolean(highlightQuery);
  const highlightDays = new Set(calendar?.highlight_days ?? []);

  // Список выбранного дня или периода
  const listParams = {
    date_from: selection.from, date_to: selection.to, ...scope,
    ...(group === 'all' ? {} : { status: group }),
    // При подсветке список дня показывает только платежи найденного
    ...(highlightQuery ? { search: highlightQuery } : {}),
  };
  const { data: dayPayments, isFetching: isFetchingDay } = useQuery({
    queryKey: ['calendarPayments', listParams],
    queryFn: () => getCalendarPayments(listParams),
    placeholderData: keepPreviousData,
  });
  // Счётчики вкладок — по тому же периоду, без фильтра по статусу
  const { data: selectionTotals } = useQuery({
    queryKey: ['paymentCalendar', selection.from, selection.to, scope],
    queryFn: () => getPaymentCalendar({ date_from: selection.from, date_to: selection.to, ...scope }),
    placeholderData: keepPreviousData,
  });

  const acceptMutation = useMutation({
    mutationFn: ({ id, payload }: { id: number; payload: PaymentUpdatePayload }) => updatePayment({ id, payload }),
    onSuccess: () => {
      setAcceptTarget(null);
      setAcceptError(null);
      queryClient.invalidateQueries({ queryKey: ['paymentCalendar'] });
      queryClient.invalidateQueries({ queryKey: ['calendarPayments'] });
      queryClient.invalidateQueries({ queryKey: ['debts'] });
      queryClient.invalidateQueries({ queryKey: ['payments'] });
      queryClient.invalidateQueries({ queryKey: ['paymentTotals'] });
      queryClient.invalidateQueries({ queryKey: ['deal'] });
    },
    // Окно закрывается, причина отказа — над календарём
    onError: (error: unknown) => {
      setAcceptTarget(null);
      setAcceptError(extractApiError(error, t('errors.update_error')));
    },
  });

  const days = useMemo(() => new Map((calendar?.days ?? []).map((day) => [day.date, day])), [calendar]);

  // Сетка: с понедельника недели, в которую попало 1-е число, по воскресенье последней
  const cells = useMemo(() => {
    const first = new Date(month.getFullYear(), month.getMonth(), 1);
    const start = addDays(first, -((first.getDay() + 6) % 7));
    const last = new Date(month.getFullYear(), month.getMonth() + 1, 0);
    const end = addDays(last, 6 - ((last.getDay() + 6) % 7));
    const result: Date[] = [];
    for (let day = start; day <= end; day = addDays(day, 1)) result.push(day);
    return result;
  }, [month]);

  const weekdays = useMemo(() => {
    const monday = new Date(2024, 0, 1);
    return Array.from({ length: 7 }, (_, index) =>
      addDays(monday, index).toLocaleDateString(locale, { weekday: 'short' }));
  }, [locale]);

  const selectDay = (day: string, event: MouseEvent) => {
    if (event.shiftKey) {
      const [from, to] = [anchor, day].sort();
      setSelection({ from, to });
    } else {
      setAnchor(day);
      setSelection({ from: day, to: day });
    }
  };

  const setQuickRange = (kind: 'today' | 'week' | 'month') => {
    const now = new Date();
    if (kind === 'today') {
      setSelection({ from: iso(now), to: iso(now) });
      setAnchor(iso(now));
      setMonth(new Date(now.getFullYear(), now.getMonth(), 1));
    } else if (kind === 'week') {
      const monday = addDays(now, -((now.getDay() + 6) % 7));
      setSelection({ from: iso(monday), to: iso(addDays(monday, 6)) });
      setMonth(new Date(now.getFullYear(), now.getMonth(), 1));
    } else {
      setSelection({ from: monthStart, to: monthEnd });
    }
  };

  const shiftMonth = (delta: number) => {
    const next = new Date(month.getFullYear(), month.getMonth() + delta, 1);
    setMonth(next);
    // Выбор переезжает на новый месяц целиком: список рядом с сеткой
    // должен относиться к тому, что видно
    setSelection({ from: iso(next), to: iso(new Date(next.getFullYear(), next.getMonth() + 1, 0)) });
  };

  const totals = calendar?.totals;
  const currency = calendar?.currency ?? '';
  const paidShare = totals && totals.total > 0 ? Math.round((totals.paid / totals.total) * 100) : 0;
  const selectionLabel = selection.from === selection.to
    ? capitalize(parseIso(selection.from).toLocaleDateString(locale, { day: 'numeric', month: 'long', weekday: 'long' }))
    : `${parseIso(selection.from).toLocaleDateString(locale)} — ${parseIso(selection.to).toLocaleDateString(locale)}`;
  const tabCount = (bucket: CalendarBucket | undefined, key: 'count' | 'paid_count' | 'pending_count' | 'overdue_count') =>
    bucket ? bucket[key] : 0;
  const selTotals = selectionTotals?.totals;

  const dayTone = (bucket: CalendarBucket) => {
    if (bucket.overdue_count > 0) return theme.palette.error.main;
    if (bucket.paid_count > 0 && bucket.pending_count > 0) return theme.palette.warning.main;
    if (bucket.paid_count === bucket.count) return theme.palette.success.main;
    return theme.palette.info.main;
  };

  return (
    <Box>
      <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap sx={{ mb: 1.5 }}>
        <IconButton onClick={() => shiftMonth(-1)} aria-label={t('finance_tabs.prev_month')}><ChevronLeftIcon /></IconButton>
        <Typography variant="h6" sx={{ minWidth: 170, textAlign: 'center' }}>
          {capitalize(month.toLocaleDateString(locale, { month: 'long', year: 'numeric' }))}
        </Typography>
        <IconButton onClick={() => shiftMonth(1)} aria-label={t('finance_tabs.next_month')}><ChevronRightIcon /></IconButton>
        <ButtonGroup size="small" variant="outlined">
          <Button onClick={() => setQuickRange('today')}>{t('finance_tabs.today')}</Button>
          <Button onClick={() => setQuickRange('week')}>{t('finance_tabs.week')}</Button>
          <Button onClick={() => setQuickRange('month')}>{t('finance_tabs.whole_month')}</Button>
        </ButtonGroup>
        {/* Подсветка в той же строке, что и месяц: отдельная строка съедала высоту */}
        <HighlightBar
          search={highlight}
          onSearch={setHighlight}
          placeholder={t('highlight.payments_placeholder')}
          active={highlightActive}
          matchCount={highlightActive ? highlightDays.size : undefined}
          onClear={() => setHighlight('')}
          sx={{ mb: 0, flex: '1 1 180px', minWidth: 180 }}
        />
        <FinanceScopeSelects value={scope} onChange={setScope} />
      </Stack>

      {isError && <Alert severity="error" sx={{ mb: 2 }}>{t('errors.load_payments_error')}</Alert>}
      {acceptError && <Alert severity="error" sx={{ mb: 2 }} onClose={() => setAcceptError(null)}>{acceptError}</Alert>}
      {calendar && calendar.missing_rates.length > 0 && (
        <Alert severity="warning" sx={{ mb: 2 }}>{t('pages.finances.missing_rates', { currencies: calendar.missing_rates.join(', ') })}</Alert>
      )}

      <Stack direction="row" spacing={1.5} sx={{ mb: 1.5 }} flexWrap="wrap" useFlexGap>
        <Kpi label={t('finance_tabs.plan_month')} value={formatMoney(totals?.total ?? 0, currency, i18n.language)}
          sub={t('finance_tabs.payments_count', { count: totals?.count ?? 0 })} />
        <Kpi label={t('finance_tabs.paid')} value={formatMoney(totals?.paid ?? 0, currency, i18n.language)}
          color={theme.palette.success.main} sub={t('finance_tabs.paid_share', { percent: paidShare, count: totals?.paid_count ?? 0 })}
          progress={paidShare} />
        <Kpi label={t('finance_tabs.remaining')} value={formatMoney(totals?.remaining ?? 0, currency, i18n.language)}
          sub={t('finance_tabs.remaining_hint', { count: totals?.remaining_count ?? 0 })} />
        <Kpi label={t('finance_tabs.overdue')} value={formatMoney(totals?.overdue ?? 0, currency, i18n.language)}
          color={theme.palette.error.main} sub={t('finance_tabs.payments_count', { count: totals?.overdue_count ?? 0 })} />
      </Stack>

      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: 'minmax(0, 1fr)', lg: 'minmax(0, 1.45fr) minmax(0, 1fr)' }, alignItems: 'start' }}>
        <Paper variant="outlined" sx={{ p: { xs: 0.75, sm: 1.5 }, position: 'relative', minWidth: 0 }}>
          {isFetching && <LinearProgress sx={{ position: 'absolute', top: 0, left: 0, right: 0 }} />}
          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(7, minmax(0, 1fr))', gap: { xs: 0.4, sm: 0.75 } }}>
            {weekdays.map((name) => (
              <Typography key={name} variant="caption" color="text.secondary" sx={{ textAlign: 'center', fontWeight: 600, textTransform: 'capitalize' }}>
                {name}
              </Typography>
            ))}
            {cells.map((date) => {
              const key = iso(date);
              const inMonth = date.getMonth() === month.getMonth();
              const bucket = days.get(key);
              const isToday = key === iso(today);
              const selected = key >= selection.from && key <= selection.to;
              const tone = bucket ? dayTone(bucket) : 'transparent';
              const lit = highlightActive && highlightDays.has(key);
              const dim = highlightActive && !lit;
              return (
                <Box
                  key={key}
                  role="button"
                  tabIndex={0}
                  onClick={(event) => selectDay(key, event)}
                  onKeyDown={(event) => { if (event.key === 'Enter') setSelection({ from: key, to: key }); }}
                  sx={{
                    // Высота клетки подстраивается под экран: на ноутбуке месяц целиком виден
                    minHeight: { xs: 56, sm: `clamp(50px, calc((100vh - 470px) / ${cells.length / 7}), 84px)` },
                    p: { xs: 0.4, sm: 0.75 }, minWidth: 0, overflow: 'hidden',
                    borderRadius: 1.5, cursor: 'pointer', userSelect: 'none',
                    bgcolor: lit ? alpha(theme.palette.primary.main, 0.18)
                      : selected ? alpha(theme.palette.primary.main, 0.1) : 'background.paper',
                    border: lit ? 2 : 1, borderColor: lit || selected ? 'primary.main' : 'divider',
                    borderLeft: `4px solid ${tone}`,
                    opacity: !inMonth ? 0.45 : dim ? 0.35 : 1,
                    '&:hover': { borderColor: 'primary.light' },
                  }}
                >
                  <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <Typography
                      variant="caption"
                      sx={{
                        fontWeight: 700, px: isToday ? 0.75 : 0, borderRadius: 2,
                        bgcolor: isToday ? 'primary.main' : 'transparent',
                        color: isToday ? 'primary.contrastText' : 'text.secondary',
                      }}
                    >
                      {date.getDate()}
                    </Typography>
                    {bucket && <Typography variant="caption" color="text.secondary">{bucket.count}</Typography>}
                  </Box>
                  {bucket && (
                    <>
                      <Tooltip title={`${formatMoney(bucket.total, currency, i18n.language)} · ${t('finance_tabs.paid')}: ${formatMoney(bucket.paid, currency, i18n.language)}`}>
                        <Typography variant="body2" sx={{ fontWeight: 700, mt: 0.25, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', fontSize: { xs: '0.62rem', sm: '0.875rem' } }}>
                          {compact(bucket.total)}
                        </Typography>
                      </Tooltip>
                      <Box sx={{ display: 'flex', height: 4, borderRadius: 2, overflow: 'hidden', mt: 0.5, bgcolor: 'action.hover' }}>
                        <Box sx={{ width: `${(bucket.paid / (bucket.total || 1)) * 100}%`, bgcolor: 'success.main' }} />
                        <Box sx={{ width: `${(bucket.pending / (bucket.total || 1)) * 100}%`, bgcolor: 'warning.main' }} />
                        <Box sx={{ width: `${(bucket.overdue / (bucket.total || 1)) * 100}%`, bgcolor: 'error.main' }} />
                      </Box>
                    </>
                  )}
                </Box>
              );
            })}
          </Box>
          <Stack direction="row" spacing={2} sx={{ mt: 1.5 }} flexWrap="wrap" useFlexGap>
            {[
              ['success.main', t('finance_tabs.legend_paid')],
              ['warning.main', t('finance_tabs.legend_pending')],
              ['error.main', t('finance_tabs.legend_overdue')],
            ].map(([color, label]) => (
              <Stack key={label} direction="row" spacing={0.5} alignItems="center">
                <Box sx={{ width: 10, height: 10, borderRadius: 0.5, bgcolor: color }} />
                <Typography variant="caption" color="text.secondary">{label}</Typography>
              </Stack>
            ))}
            <Typography variant="caption" color="text.secondary">{t('finance_tabs.shift_hint')}</Typography>
          </Stack>
        </Paper>

        <Paper variant="outlined" sx={{ position: 'relative' }}>
          {isFetchingDay && <LinearProgress sx={{ position: 'absolute', top: 0, left: 0, right: 0 }} />}
          <Box sx={{ p: 1.5, pb: 0, display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 1 }}>
            <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>{selectionLabel}</Typography>
            <Typography variant="body2" color="text.secondary" sx={{ whiteSpace: 'nowrap' }}>
              {formatMoney(selTotals?.total ?? 0, currency, i18n.language)} · {selTotals?.count ?? 0}
            </Typography>
          </Box>
          <Tabs value={group} onChange={(_, value) => setGroup(value)} variant="scrollable" sx={{ px: 1 }}>
            <Tab value="all" label={`${t('finance_tabs.tab_all')} ${tabCount(selTotals, 'count')}`} />
            <Tab value="paid" label={`${t('finance_tabs.tab_paid')} ${tabCount(selTotals, 'paid_count')}`} />
            <Tab value="pending" label={`${t('finance_tabs.tab_pending')} ${tabCount(selTotals, 'pending_count')}`} />
            <Tab value="overdue" label={`${t('finance_tabs.tab_overdue')} ${tabCount(selTotals, 'overdue_count')}`} />
          </Tabs>
          <Box sx={{ maxHeight: 520, overflowY: 'auto', borderTop: 1, borderColor: 'divider' }}>
            {(dayPayments?.results ?? []).length === 0 && (
              <Typography color="text.secondary" sx={{ p: 2, textAlign: 'center' }}>{t('finance_tabs.no_payments')}</Typography>
            )}
            {(dayPayments?.results ?? []).map((row) => (
              <Box key={row.id} sx={{ px: 1.5, py: 1, borderBottom: 1, borderColor: 'divider', display: 'flex', gap: 1, alignItems: 'center' }}>
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <MuiLink component={RouterLink} to={`/clients/${row.client.id}`} underline="hover" sx={{ fontWeight: 600 }}>
                    {row.client.full_name}
                  </MuiLink>
                  <Typography variant="caption" color="text.secondary" component="div" noWrap>
                    {row.deal
                      ? <MuiLink component={RouterLink} to={`/deals/${row.deal.id}`} underline="hover" color="inherit">
                          {row.deal.contract_number || `№${row.deal.id}`}
                        </MuiLink>
                      : row.booking_id ? `${t('finance_tabs.booking')} №${row.booking_id}` : ''}
                    {row.property ? ` · ${row.property}` : ''}
                  </Typography>
                  <Typography variant="caption" color="text.secondary" component="div">
                    {selection.from !== selection.to && `${parseIso(row.due_date).toLocaleDateString(locale)} · `}
                    {row.status === 'PAID' && row.payment_date
                      ? t('finance_tabs.paid_on', { date: parseIso(row.payment_date).toLocaleDateString(locale) })
                      : row.client.phone}
                  </Typography>
                </Box>
                <Box sx={{ textAlign: 'right' }}>
                  <Typography variant="body2" sx={{ fontWeight: 700, whiteSpace: 'nowrap' }}>
                    {formatMoney(row.amount, row.currency, i18n.language)}
                  </Typography>
                  <Chip size="small" label={translatePaymentStatus(row.status)} color={STATUS_COLOR[row.status] ?? 'default'} sx={{ mt: 0.25 }} />
                </Box>
                <Stack spacing={0.5}>
                  {row.client.phone && (
                    <Tooltip title={t('finance_tabs.call')}>
                      <IconButton size="small" component="a" href={`tel:${row.client.phone}`}><PhoneIcon fontSize="small" /></IconButton>
                    </Tooltip>
                  )}
                  {canAccept && row.status !== 'PAID' && (
                    <Button size="small" variant="outlined" onClick={() => { setAcceptError(null); setAcceptTarget(row); }}>
                      {t('finance_tabs.accept')}
                    </Button>
                  )}
                </Stack>
              </Box>
            ))}
            {dayPayments?.truncated && (
              <Typography variant="caption" color="text.secondary" sx={{ p: 1.5, display: 'block' }}>{t('finance_tabs.truncated')}</Typography>
            )}
          </Box>
          <Box sx={{ p: 1.5, display: 'flex', justifyContent: 'flex-end' }}>
            <Button size="small" startIcon={<FileDownloadIcon />} onClick={() => downloadCalendarPayments(listParams)}>
              Excel
            </Button>
          </Box>
        </Paper>
      </Box>

      <AcceptPaymentDialog
        open={acceptTarget !== null}
        payment={acceptTarget}
        mode="accept"
        isPending={acceptMutation.isPending}
        onClose={() => setAcceptTarget(null)}
        onSubmit={(payload) => acceptTarget && acceptMutation.mutate({ id: acceptTarget.id, payload })}
      />
    </Box>
  );
}
