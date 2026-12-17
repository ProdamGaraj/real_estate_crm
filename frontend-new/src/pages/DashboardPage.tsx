import { Avatar, Box, Card, CardContent, CardHeader, Grid, Paper, Typography, List, ListItem, ListItemText, Stack, CircularProgress, Alert } from '@mui/material';
import PeopleIcon from '@mui/icons-material/People';
import AssignmentIcon from '@mui/icons-material/Assignment';
import MonetizationOnIcon from '@mui/icons-material/MonetizationOn';
import EventBusyIcon from '@mui/icons-material/EventBusy';
import BookmarkIcon from '@mui/icons-material/Bookmark';
import HandshakeIcon from '@mui/icons-material/Handshake';
import AccountBalanceWalletIcon from '@mui/icons-material/AccountBalanceWallet';
import LeaderboardIcon from '@mui/icons-material/Leaderboard';
import EventIcon from '@mui/icons-material/Event';
import { Link as RouterLink } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { getDashboardData } from '../api/dashboard';
import { BarChart } from '@mui/x-charts/BarChart';
import { PieChart } from '@mui/x-charts/PieChart';
import { useTheme } from '@mui/material/styles';
import { useIsMobile } from '../hooks/useMobile';
import { formatMoney } from '../utils/currency';


/**
 * Карточка KPI. С `to` открывает раздел с теми же фильтрами, по которым
 * посчитана цифра: заказчик просил, «чтобы при нажатии на сумму
 * открывался список» — просрочку в 64 млрд иначе нечем расшифровать.
 */
const KpiCard = ({ title, value, icon, color = 'primary.main', compact = false, to, state }: {
    title: string, value: string, icon: React.ReactElement, color?: string, compact?: boolean,
    to?: string, state?: object,
}) => {
    const linkProps = to
        ? { component: RouterLink, to, state, sx: { textDecoration: 'none', display: 'block', '&:hover': { borderColor: 'primary.main' } } }
        : {};
    return (
        <Card variant="outlined" {...linkProps}>
            <CardContent sx={{ p: compact ? 1.5 : 2 }}>
                <Stack direction="row" spacing={compact ? 1 : 2} alignItems="center">
                    <Avatar sx={{ bgcolor: color, width: compact ? 40 : 56, height: compact ? 40 : 56, flexShrink: 0 }}>{icon}</Avatar>
                    {/* minWidth и перенос: суммы в миллиарды обрезались краем карточки */}
                    <Box sx={{ minWidth: 0 }}>
                        <Typography variant={compact ? 'h6' : 'h5'} fontWeight="bold" sx={{ overflowWrap: 'anywhere' }}>{value}</Typography>
                        <Typography color="text.secondary" variant={compact ? 'body2' : 'body1'}>{title}</Typography>
                    </Box>
                </Stack>
            </CardContent>
        </Card>
    );
};

/** Границы текущего месяца в локальных датах — ими фильтруются поступления */
const monthRange = () => {
    const now = new Date();
    const iso = (date: Date) => [
        date.getFullYear(),
        String(date.getMonth() + 1).padStart(2, '0'),
        String(date.getDate()).padStart(2, '0'),
    ].join('-');
    return {
        from: iso(new Date(now.getFullYear(), now.getMonth(), 1)),
        to: iso(new Date(now.getFullYear(), now.getMonth() + 1, 0)),
    };
};

// Цвета для статусов заявок
const statusColors: Record<string, string> = {
    'new': '#2196f3',
    'in_progress': '#ff9800',
    'qualified': '#4caf50',
    'rejected': '#f44336',
    'converted': '#9c27b0',
};

// Цвета для источников
const sourceColors = [
    '#D4A017', '#2196f3', '#4caf50', '#ff9800', '#f44336', 
    '#9c27b0', '#00bcd4', '#795548', '#607d8b', '#e91e63'
];


export default function DashboardPage() {
  const { t, i18n } = useTranslation();
  const theme = useTheme();
  const isMobile = useIsMobile();
  const { data, isLoading, isError } = useQuery({
      queryKey: ['dashboardData'],
      queryFn: getDashboardData
  });

  if (isLoading) return <CircularProgress />;
  if (isError || !data) return <Alert severity="error">{t('errors.load_data_error')}</Alert>;

  const { kpi, charts, topManagers, upcomingMeetings } = data;
  // Границы месяца — для перехода из плиток «за месяц» в отфильтрованный список
  const month = monthRange();
  // Суммы приведены бэкендом к валюте сделок компании по курсу на дату события
  const moneyLabel = kpi.currency || t('common.currency');

  // Подготовка данных для графика статусов заявок
  const statusData = charts?.applicationStatuses?.map((item, index) => ({
    id: index,
    value: item.count,
    label: t(`statuses.application.${item.status}`, item.status),
    color: statusColors[item.status] || sourceColors[index % sourceColors.length],
  })) || [];

  // Подготовка данных для графика источников
  const sourceData = charts?.applicationSources?.map((item, index) => ({
    id: index,
    value: item.count,
    // «Instagram», а если источник не определён — тип: «Соц.сети»
    label: item.lead_source_name || t(`statuses.application_source.${item.source}`, item.source ?? ''),
    color: sourceColors[index % sourceColors.length],
  })) || [];

  // Подписи дат — на языке интерфейса
  const localeMap: Record<string, string> = { ru: 'ru-RU', en: 'en-US', uz: 'uz-UZ' };
  const dateLocale = localeMap[i18n.language] || 'ru-RU';

  // Динамика заявок по дням: график назывался «Динамика», но показывал статусы
  const perDay = charts?.applicationsPerDay ?? [];
  const barChartData = perDay.map(item => item.count);
  const barChartLabels = perDay.map(item =>
    new Date(item.date).toLocaleDateString(dateLocale, { day: 'numeric', month: 'short' })
  );

  // Adaptive chart height
  const chartHeight = isMobile ? 220 : 300;

  return (
    <Box>
        <Typography variant={isMobile ? 'h5' : 'h4'} sx={{ mb: isMobile ? 2 : 3 }}>
            {t('pages.dashboard.title')}
        </Typography>

        {(kpi.missingRates?.length ?? 0) > 0 && (
            <Alert severity="warning" sx={{ mb: 2 }}>
                {t('pages.dashboard.missing_rates', { currencies: kpi.missingRates!.join(', ') })}
            </Alert>
        )}

        {/* Блок KPI: по 2 карточки на телефоне, по 3 в ряд на компьютере.
            Контрактация — сделки «В работе» и «Успешно закрыта» по дате договора (что клиенты
            согласились заплатить), поступления — что реально оплачено в этом месяце */}
        <Grid container spacing={isMobile ? 1.5 : 3} sx={{ mb: isMobile ? 2 : 3 }}>
            <Grid size={{ xs: 6, sm: 6, md: 4 }}><KpiCard title={t('pages.dashboard.new_clients_today')} value={String(kpi.newClientsToday)} icon={<PeopleIcon />} compact={isMobile} to="/clients" /></Grid>
            <Grid size={{ xs: 6, sm: 6, md: 4 }}><KpiCard title={t('pages.dashboard.new_applications_today')} value={String(kpi.newApplicationsToday)} icon={<AssignmentIcon />} color="success.main" compact={isMobile} to="/applications" /></Grid>
            <Grid size={{ xs: 6, sm: 6, md: 4 }}><KpiCard title={t('pages.dashboard.clients_in_progress')} value={String(kpi.clientsInProgress)} icon={<HandshakeIcon />} color="warning.main" compact={isMobile} to="/deals" state={{ tab: 0, filters: { status: 'IN_PROGRESS' } }} /></Grid>
            <Grid size={{ xs: 6, sm: 6, md: 4 }}><KpiCard title={t('pages.dashboard.monthly_contracting')} value={formatMoney(kpi.monthlyContracting, moneyLabel, i18n.language)} icon={<MonetizationOnIcon />} color="info.main" compact={isMobile} to="/deals" state={{ tab: 0, filters: { contract_date_after: month.from, contract_date_before: month.to } }} /></Grid>
            <Grid size={{ xs: 6, sm: 6, md: 4 }}><KpiCard title={t('pages.dashboard.monthly_receipts')} value={formatMoney(kpi.monthlyReceipts, moneyLabel, i18n.language)} icon={<AccountBalanceWalletIcon />} color="secondary.main" compact={isMobile} to="/finances" state={{ tab: 0, filters: { status: 'PAID', payment_date_after: month.from, payment_date_before: month.to } }} /></Grid>
            {/* Просрочка открывает тот же список, из которого посчитана: без этого
                цифру в 64 млрд нечем было проверить */}
            <Grid size={{ xs: 6, sm: 6, md: 4 }}><KpiCard title={t('pages.dashboard.overdue_payments')} value={formatMoney(kpi.overduePayments, moneyLabel, i18n.language)} icon={<EventBusyIcon />} color="error.main" compact={isMobile} to="/finances" state={{ tab: 0, filters: { status: 'OVERDUE' } }} /></Grid>
            {/* Взносы по броням стоят отдельно: бронь — не договор, в контрактацию и план-факт они не входят */}
            {kpi.bookingFees !== undefined && (
              <Grid size={{ xs: 6, sm: 6, md: 4 }}><KpiCard title={t('pages.dashboard.booking_fees')} value={formatMoney(kpi.bookingFees, moneyLabel, i18n.language)} icon={<BookmarkIcon />} color="info.main" compact={isMobile} to="/bookings" /></Grid>
            )}
        </Grid>

        {/* Блок воронок и графиков */}
        <Grid container spacing={isMobile ? 1.5 : 3} sx={{ mb: isMobile ? 2 : 3 }}>
            <Grid size={{ xs: 12, md: 8 }}>
                <Paper variant="outlined" sx={{ p: isMobile ? 1 : 2, height: '100%' }}>
                    <Typography variant={isMobile ? 'subtitle1' : 'h6'} sx={{ mb: isMobile ? 1 : 2 }}>
                        {t('pages.dashboard.applications_dynamics')}
                    </Typography>
                    {barChartData.length > 0 ? (
                        <BarChart
                            xAxis={[{ 
                                scaleType: 'band', 
                                data: barChartLabels,
                                tickLabelStyle: {
                                    fill: theme.palette.text.primary,
                                    fontSize: isMobile ? 10 : 12,
                                    angle: isMobile ? 45 : 0,
                                    textAnchor: isMobile ? 'start' : 'middle',
                                },
                            }]}
                            series={[{ 
                                data: barChartData,
                                color: theme.palette.primary.main,
                            }]}
                            height={chartHeight}
                            margin={isMobile ? { left: 40, right: 10, top: 10, bottom: 60 } : undefined}
                            sx={{
                                '& .MuiChartsAxis-tickLabel': {
                                    fill: theme.palette.text.primary,
                                },
                                '& .MuiChartsAxis-line': {
                                    stroke: theme.palette.divider,
                                },
                            }}
                        />
                    ) : (
                        <Box sx={{ height: chartHeight, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                            <Typography color="text.secondary">{t('pages.dashboard.no_data')}</Typography>
                        </Box>
                    )}
                </Paper>
            </Grid>
            <Grid size={{ xs: 12, md: 4 }}>
                <Paper variant="outlined" sx={{ p: isMobile ? 1 : 2, height: '100%' }}>
                    <Typography variant={isMobile ? 'subtitle1' : 'h6'} sx={{ mb: isMobile ? 1 : 2 }}>
                        {t('pages.dashboard.application_sources')}
                    </Typography>
                    {sourceData.length > 0 ? (
                        <PieChart
                            series={[{
                                data: sourceData,
                                highlightScope: { fade: 'global', highlight: 'item' },
                                innerRadius: isMobile ? 20 : 30,
                                outerRadius: isMobile ? 60 : 100,
                                paddingAngle: 2,
                                cornerRadius: 5,
                            }]}
                            height={isMobile ? 280 : 300}
                            slotProps={{
                                legend: {
                                    direction: isMobile ? 'row' : 'column',
                                    position: isMobile 
                                        ? { vertical: 'bottom', horizontal: 'middle' }
                                        : { vertical: 'middle', horizontal: 'right' },
                                    padding: isMobile ? { top: 20 } : 0,
                                    labelStyle: {
                                        fill: theme.palette.text.primary,
                                        fontSize: isMobile ? 10 : 12,
                                    },
                                    itemMarkWidth: isMobile ? 10 : 14,
                                    itemMarkHeight: isMobile ? 10 : 14,
                                },
                            }}
                        />
                    ) : (
                        <Box sx={{ height: chartHeight, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                            <Typography color="text.secondary">{t('pages.dashboard.no_data')}</Typography>
                        </Box>
                    )}
                </Paper>
            </Grid>
        </Grid>

         {/* Блок менеджеров и встреч */}
        <Grid container spacing={isMobile ? 1.5 : 3}>
            <Grid size={{ xs: 12, md: 6 }}>
                 <Paper variant="outlined">
                    <CardHeader
                        avatar={<LeaderboardIcon />}
                        title={t('pages.dashboard.manager_activity')}
                        subheader={t('pages.dashboard.top_sales_month')}
                        titleTypographyProps={{ variant: isMobile ? 'subtitle1' : 'h6' }}
                        subheaderTypographyProps={{ variant: isMobile ? 'caption' : 'body2' }}
                    />
                    <CardContent sx={{ pt: 0 }}>
                         <List dense={isMobile}>
                            {topManagers.map((manager, index) => (
                                <ListItem key={index} divider>
                                    <ListItemText 
                                        primary={`${manager.first_name} ${manager.last_name}`} 
                                        secondary={`${t('pages.dashboard.sales_label')} ${formatMoney(manager.total_sales, moneyLabel, i18n.language)}`} 
                                        primaryTypographyProps={{ variant: isMobile ? 'body2' : 'body1' }}
                                        secondaryTypographyProps={{ variant: isMobile ? 'caption' : 'body2' }}
                                    />
                                </ListItem>
                            ))}
                        </List>
                    </CardContent>
                 </Paper>
            </Grid>
             <Grid size={{ xs: 12, md: 6 }}>
                 <Paper variant="outlined">
                    <CardHeader
                        avatar={<EventIcon />}
                        title={t('pages.dashboard.upcoming_meetings')}
                        titleTypographyProps={{ variant: isMobile ? 'subtitle1' : 'h6' }}
                    />
                     <CardContent sx={{ pt: 0 }}>
                        <List dense={isMobile}>
                            {upcomingMeetings.map((meeting, index) => (
                                <ListItem key={index} divider>
                                     <ListItemText 
                                        primary={meeting.client} 
                                        secondary={new Date(meeting.time).toLocaleString()} 
                                        primaryTypographyProps={{ variant: isMobile ? 'body2' : 'body1' }}
                                        secondaryTypographyProps={{ variant: isMobile ? 'caption' : 'body2' }}
                                    />
                                </ListItem>
                            ))}
                        </List>
                     </CardContent>
                 </Paper>
            </Grid>
        </Grid>
    </Box>
  );
}