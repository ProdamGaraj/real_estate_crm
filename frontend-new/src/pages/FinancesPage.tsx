// real_estate_crm/frontend-new/src/pages/FinancesPage.tsx

import { useState, useEffect } from 'react';
import {
    Box, Typography, CircularProgress, Alert, Link as MuiLink, Grid, TextField, FormControl, InputLabel, Select, MenuItem, Chip, Tabs, Tab,
    useTheme, alpha, Button
} from '@mui/material';
import { useTranslation } from 'react-i18next';
import { translatePaymentStatus } from '../utils/translations';
import type { GridColDef, GridRowClassNameParams, GridSortModel } from '@mui/x-data-grid';
import LocalizedDataGrid from '../components/common/LocalizedDataGrid';
import { useQuery, keepPreviousData } from '@tanstack/react-query';
import { Link as RouterLink, useLocation } from 'react-router-dom';
import { useForm, Controller } from 'react-hook-form';
import { getPayments, getPaymentTypes, PAYMENT_METHODS, type Payment, type PaymentListRow, type PaymentFilters } from '../api/finances';
import FinanceSummary from '../components/finances/FinanceSummary';
import PaymentTotalsBar from '../components/finances/PaymentTotalsBar';
import { LocalizedDateField } from '../components/common/LocalizedDateField';
import { formatMoney } from '../utils/currency';
import { useGridPageSize } from '../hooks/useGridPageSize';
import PaymentCalendarTab from '../components/finances/PaymentCalendarTab';
import DebtsTab from '../components/finances/DebtsTab';
import OneCTab from '../components/finances/OneCTab';
import { getOneCReconciliation } from '../api/onec';
import QuickAcceptPaymentDialog from '../components/finances/QuickAcceptPaymentDialog';
import { useAuthStore } from '../store/authStore';
import { hasPermission } from '../utils/permissions';
import AddCardIcon from '@mui/icons-material/AddCard';
import { getProjects } from '../api/projects';
import FilterBar from '../components/common/FilterBar';
import ExportButton from '../components/common/ExportButton';
import { asDate, buildChips, byId } from '../utils/filterChips';
import PeopleFilter from '../components/common/PeopleFilter';
import { joinPeople, peopleNames, splitPeople, usePeopleOptions } from '../hooks/usePeopleOptions';

// Вкладки раздела. Порядок важен: номер вкладки передают ссылки с дашборда
// и из сводной таблицы (state.tab), поэтому «Платежи» остаются первой
const TAB_PAYMENTS = 0;
const TAB_CALENDAR = 1;
const TAB_DEBTS = 2;
const TAB_SUMMARY = 3;
const TAB_ONEC = 4;

interface TabPanelProps {
    children?: React.ReactNode;
    index: number;
    value: number;
}

function TabPanel(props: TabPanelProps) {
    const { children, value, index, ...other } = props;
    return (
        <div
            role="tabpanel"
            hidden={value !== index}
            {...other}
        >
            {value === index && (
                <Box sx={{ pt: 1, pb: 2 }}>
                    {children}
                </Box>
            )}
        </div>
    );
}

const getStatusChipColor = (status: Payment['status']) => {
    switch (status) {
        case 'PAID': return 'success';
        case 'OVERDUE': return 'error';
        case 'TO_BE_RETURNED': return 'warning';
        case 'RETURNED': return 'info';
        default: return 'default';
    }
}

/**
 * Чем сортировать на сервере столбец таблицы.
 *
 * Клиент и тип платежа сортируются по названию, сделка — по идентификатору.
 * Список совпадает с ordering_fields у PaymentListView: поле не из него
 * сервер молча проигнорирует.
 */
const ORDERING_FIELDS: Record<string, string> = {
    id: 'id',
    client: 'client__full_name',
    deal: 'deal_id',
    amount: 'amount',
    due_date: 'due_date',
    status: 'status',
    payment_type: 'payment_type__name',
};

const getColumns = (t: (key: string) => string, language: string): GridColDef<PaymentListRow>[] => [
    {
        field: 'id',
        headerName: t('table.id'),
        width: 80,
        renderCell: (params) => (
            <MuiLink component={RouterLink} to={`/finances/${params.id}`} underline="hover">
                {params.id}
            </MuiLink>
        )
    },
    {
        field: 'client', headerName: t('table.client'), flex: 1,
        renderCell: (params) => {
            if (!params.row.client) {
                return 'N/A';
            }
            return (
                <MuiLink component={RouterLink} to={`/clients/${params.row.client.id}`} underline="hover">
                    {params.row.client.full_name}
                </MuiLink>
            )
        }
    },
    {
        field: 'deal', headerName: t('table.deal'), width: 100,
        renderCell: (params) => params.row.deal ? (
            <MuiLink component={RouterLink} to={`/deals/${params.row.deal.id}`} underline="hover">
                №{params.row.deal.id}
            </MuiLink>
        ) : 'N/A'
    },
    {
        field: 'amount', headerName: t('table.amount'), flex: 1,
        // Сумма приходит строкой «100000000.00» — показываем с разрядами и валютой
        valueFormatter: (value: string, row: PaymentListRow) => formatMoney(value, row.currency, language),
    },
    { field: 'due_date', headerName: t('table.due_date'), type: 'date', width: 120, valueGetter: (value) => new Date(value) },
    {
        field: 'status', headerName: t('table.status'), width: 150,
        renderCell: (params) => <Chip label={translatePaymentStatus(params.row.status)} color={getStatusChipColor(params.row.status)} size="small" />
    },
    { field: 'payment_type', headerName: t('table.payment_type'), flex: 1 },
];


export default function FinancesPage() {
    const { t, i18n } = useTranslation();
    const theme = useTheme();
    const location = useLocation();
    // Бухгалтерия открывает раздел на календаре. Ссылки с дашборда и из
    // сводной таблицы передают вкладку сами (state.tab) — тогда открывается она
    const [rawTab, setTabValue] = useState(location.state?.tab ?? TAB_CALENDAR);
    const { user } = useAuthStore();
    // «Сводная таблица» — отчёт: без права «Отчёты» вкладки нет (сервер отвечал отказом)
    const canSummary = hasPermission(user, 'VIEW', 'REPORT');
    // Сверка с 1С — тем, кто видит платежи всей компании, и только при подключённой 1С
    const { data: onec } = useQuery({
        queryKey: ['onecReconciliation'], queryFn: getOneCReconciliation, retry: false,
        enabled: hasPermission(user, 'VIEW', 'PAYMENT', 'COMPANY'),
    });
    const hasOneC = Boolean(onec?.connected);
    const tabValue = (!canSummary && rawTab === TAB_SUMMARY) || (!hasOneC && rawTab === TAB_ONEC)
        ? TAB_CALENDAR : rawTab;
    // Когда оплаты вносятся только в 1С, принимать их здесь нечем
    const canAccept = hasPermission(user, 'EDIT', 'PAYMENT') && !(onec?.is_active && onec.payments_master);
    const [isAcceptOpen, setAcceptOpen] = useState(false);
    const { data: projects } = useQuery({ queryKey: ['projects'], queryFn: () => getProjects() });
    // Кружки ответственных — из самих платежей, которые видит сотрудник
    const people = usePeopleOptions('/finances/payments/');
    // Столбец «Тип платежа» — свой отбор, как у каждого столбца таблицы
    const { data: paymentTypes } = useQuery({ queryKey: ['paymentTypes'], queryFn: getPaymentTypes });

    const columns = getColumns(t, i18n.language);
    const [filters, setFilters] = useState<PaymentFilters>(location.state?.filters || {});
    // Число строк на странице запоминается: в списке платежей их сотни,
    // и выбор «50» сбрасывался при каждом возврате в раздел
    const { pageSize, setPageSize } = useGridPageSize('payments');
    const [page, setPage] = useState(0);
    const { control, watch, reset, setValue } = useForm<PaymentFilters>({
        defaultValues: filters
    });

    useEffect(() => {
        if (location.state) {
            setTabValue(location.state.tab || 0);
            setFilters(location.state.filters || {});
            reset(location.state.filters || {});
        }
    }, [location.state, reset]);


    // Отложенное применение фильтров.
    //
    // Таймер хранится снаружи обработчика и сбрасывается при каждом вводе.
    // Раньше `clearTimeout` возвращался из самого обработчика — react-hook-form
    // такое возвращаемое значение не использует (`WatchObserver` объявлен как
    // `=> void`), поэтому ни один таймер не отменялся: на слово из пяти букв
    // уходило пять запросов к серверу вместо одного.
    useEffect(() => {
        let timer: ReturnType<typeof setTimeout>;
        const subscription = watch((value) => {
            clearTimeout(timer);
            timer = setTimeout(() => {
                const cleanedFilters = Object.fromEntries(
                    Object.entries(value).filter(([, v]) => v !== '' && v !== null)
                );
                setFilters(cleanedFilters);
            }, 300);
        });
        return () => {
            clearTimeout(timer);
            subscription.unsubscribe();
        };
    }, [watch]);

    // Сортировка считается на сервере: иначе щелчок по заголовку упорядочил
    // бы только видимую страницу, а не все платежи выборки
    const [sortModel, setSortModel] = useState<GridSortModel>([]);
    const ordering = sortModel.length
        ? `${sortModel[0].sort === 'desc' ? '-' : ''}${ORDERING_FIELDS[sortModel[0].field] ?? sortModel[0].field}`
        : undefined;

    const { data: paymentsPage, isLoading, isFetching, isError } = useQuery({
        queryKey: ['payments', filters, page, pageSize, ordering],
        queryFn: () => getPayments(filters, { page: page + 1, pageSize, ordering }),
        // Фильтры, страница и сортировка входят в ключ запроса, поэтому любая
        // их смена — это всегда новый запрос без своих данных. Без этой строки
        // `isLoading` снова становился true, и весь раздел — заголовок, вкладки
        // и сами поля фильтра — подменялся крутилкой: ввод прерывался на каждом
        // символе. Теперь до прихода новых данных показываются прежние строки
        placeholderData: keepPreviousData,
    });
    const payments = paymentsPage?.results;
    const rowCount = paymentsPage?.count ?? 0;

    // Смена фильтра меняет саму выборку: третья страница прежнего списка
    // к ней отношения не имеет
    useEffect(() => {
        setPage(0);
    }, [filters]);

    // Функция для условной стилизации строк
    const getRowClassName = (params: GridRowClassNameParams<PaymentListRow>) => {
        if (params.row.status === 'OVERDUE') {
            return 'overdue-row';
        }
        return '';
    };

    // Крутилка вместо раздела — только на первой загрузке, пока показывать
    // ещё нечего. Условие по данным, а не только по isLoading: иначе раздел
    // снова начнёт подменяться целиком, если placeholderData выше уберут
    // Метки включённых отборов (поиск — в строке, метки ему не нужны)
    const statusName = (value: unknown) => t(`statuses.payment.${String(value).toLowerCase()}`);
    const filterChips = buildChips(filters as Record<string, unknown>, [
        { key: 'project', label: t('finance_tabs.project'), format: byId(projects, (row) => row.name) },
        { key: 'manager', label: t('people.responsible'), format: (value) => peopleNames(people, value) },
        { key: 'method', label: t('pages.payments.method'), format: (value) => t(`statuses.payment_method.${value}`) },
        { key: 'payment_type', label: t('table.payment_type'), format: byId(paymentTypes, (row) => row.name) },
        { key: 'status', label: t('forms.status'), format: statusName },
        { key: 'deal_id', label: t('pages.finances.deal_id_filter') },
        { key: 'amount_min', label: t('filters_ext.amount_from') },
        { key: 'amount_max', label: t('filters_ext.amount_to') },
        { key: 'due_date_after', label: t('pages.finances.due_date_from'), format: asDate },
        { key: 'due_date_before', label: t('pages.finances.due_date_to'), format: asDate },
        { key: 'payment_date_after', label: t('pages.finances.payment_date_from'), format: asDate },
        { key: 'payment_date_before', label: t('pages.finances.payment_date_to'), format: asDate },
    ], (key) => setValue(key as keyof PaymentFilters, (key === 'deal_id' ? null : '') as never));

    if (isLoading && !payments) return <CircularProgress />;
    if (isError && !payments) return <Alert severity="error">{t('errors.load_payments_error')}</Alert>;

    // Цвета для подсветки просроченных строк с учётом темы
    const overdueRowBg = alpha(theme.palette.error.main, theme.palette.mode === 'dark' ? 0.2 : 0.1);
    const overdueRowHoverBg = alpha(theme.palette.error.main, theme.palette.mode === 'dark' ? 0.3 : 0.15);

    return (
        <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 2 }}>
            <style>
                {`
                    .overdue-row {
                        background-color: ${overdueRowBg} !important;
                    }
                    .overdue-row:hover {
                        background-color: ${overdueRowHoverBg} !important;
                    }
                `}
            </style>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                <Typography variant="h4">{t('pages.finances.title')}</Typography>
                {/* Приём платежа окном поверх раздела: выбрали договор — CRM подсказала платёж по графику */}
                {canAccept && (
                    <Button variant="contained" startIcon={<AddCardIcon />} onClick={() => setAcceptOpen(true)}>
                        {t('finances.accept_payment')}
                    </Button>
                )}
            </Box>

            {/* Вкладки; у списка платежей поиск, «Фильтры», ответственные и Excel — строкой ниже */}
            <Box sx={{ borderBottom: 1, borderColor: 'divider', display: 'flex', alignItems: 'center', columnGap: 2,
                rowGap: 1, flexWrap: 'wrap' }}>
                <Tabs value={tabValue} onChange={(_, newValue) => setTabValue(newValue)} variant="scrollable" allowScrollButtonsMobile
                    sx={{ minWidth: 0, maxWidth: '100%' }}>
                    <Tab value={TAB_PAYMENTS} label={t('pages.finances.payment_list')} />
                    <Tab value={TAB_CALENDAR} label={t('finance_tabs.calendar')} />
                    <Tab value={TAB_DEBTS} label={t('finance_tabs.debts')} />
                    {canSummary && <Tab value={TAB_SUMMARY} label={t('pages.finances.summary_table')} />}
                    {hasOneC && <Tab value={TAB_ONEC} label={t('onec.tab')} />}
                </Tabs>
            </Box>

            <TabPanel value={tabValue} index={TAB_PAYMENTS}>
                <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 2 }}>
                    {/* Фильтры одной строкой: поиск на виду, остальное — окном, включённые отборы — метками */}
                    <FilterBar
                        quick={<Controller name="search" control={control} render={({ field }) => (
                                    <TextField {...field} value={field.value || ''} label={t('filters_ext.client_phone_contract')} fullWidth size="small" />
                                )} />}
                        // Кто выбран — видно на кнопке сотрудников; метка остаётся только в окне выгрузки
                        chips={filterChips.filter((chip) => chip.key !== 'manager')}
                        people={<PeopleFilter label={t('people.responsible')} options={people} value={splitPeople(watch('manager'))}
                            onChange={(keys) => setValue('manager', (joinPeople(keys) ?? '') as never)} storageKey="payments" />}
                        onReset={() => reset({ search: '', project: '', manager: watch('manager') ?? '', method: '', amount_min: '', amount_max: '', payment_type: '',
                            deal_id: null, status: '', due_date_after: '', due_date_before: '', payment_date_after: '', payment_date_before: '' })}
                        resultCount={rowCount}
                        title={t('pages.finances.filters_title')}
                        // Файл — со всеми платежами отбора (не только видимой страницей) и в порядке таблицы
                        actions={<ExportButton resource="PAYMENT" endpoint="/finances/payments/" filters={{ ...filters, ordering }}
                            storageKey="payments" chips={filterChips} search={filters.search} />}
                    >
                        <Grid container spacing={2} alignItems="center">
                            
                            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                <Controller name="project" control={control} render={({ field }) => (
                                    <FormControl fullWidth size="small">
                                        <InputLabel>{t('finance_tabs.project')}</InputLabel>
                                        <Select {...field} value={field.value ?? ''} label={t('finance_tabs.project')}>
                                            <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                                            {(projects ?? []).map((project) => <MenuItem key={project.id} value={project.id}>{project.name}</MenuItem>)}
                                        </Select>
                                    </FormControl>
                                )} />
                            </Grid>
                            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                <Controller name="payment_type" control={control} render={({ field }) => (
                                    <FormControl fullWidth size="small">
                                        <InputLabel>{t('table.payment_type')}</InputLabel>
                                        <Select {...field} value={field.value ?? ''} label={t('table.payment_type')}>
                                            <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                                            {(paymentTypes ?? []).map((type) => <MenuItem key={type.id} value={type.id}>{type.name}</MenuItem>)}
                                        </Select>
                                    </FormControl>
                                )} />
                            </Grid>
                            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                <Controller name="method" control={control} render={({ field }) => (
                                    <FormControl fullWidth size="small">
                                        <InputLabel>{t('pages.payments.method')}</InputLabel>
                                        <Select {...field} value={field.value ?? ''} label={t('pages.payments.method')}>
                                            <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                                            {PAYMENT_METHODS.map((code) => (
                                                <MenuItem key={code} value={code}>{t(`statuses.payment_method.${code}`)}</MenuItem>
                                            ))}
                                        </Select>
                                    </FormControl>
                                )} />
                            </Grid>
                            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                <Controller name="amount_min" control={control} render={({ field }) => (
                                    <TextField {...field} value={field.value ?? ''} type="number" label={t('filters_ext.amount_from')} fullWidth size="small" />
                                )} />
                            </Grid>
                            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                <Controller name="amount_max" control={control} render={({ field }) => (
                                    <TextField {...field} value={field.value ?? ''} type="number" label={t('filters_ext.amount_to')} fullWidth size="small" />
                                )} />
                            </Grid>
                            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                <Controller name="deal_id" control={control} render={({ field }) => (
                                    <TextField {...field} value={field.value || ''} label={t('pages.finances.deal_id_filter')} type="number" fullWidth size="small" />
                                )} />
                            </Grid>
                            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                <Controller name="status" control={control} defaultValue="" render={({ field }) => (
                                    <FormControl fullWidth size="small">
                                        <InputLabel>{t('forms.status')}</InputLabel>
                                        <Select {...field} label={t('forms.status')}>
                                            <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                                            <MenuItem value="PENDING">{t('statuses.payment.pending')}</MenuItem>
                                            <MenuItem value="PAID">{t('statuses.payment.paid')}</MenuItem>
                                            <MenuItem value="OVERDUE">{t('statuses.payment.overdue')}</MenuItem>
                                            <MenuItem value="TO_BE_RETURNED">{t('statuses.payment.to_be_returned')}</MenuItem>
                                            <MenuItem value="RETURNED">{t('statuses.payment.returned')}</MenuItem>
                                            {/* Отменённые — платежи недействующих договоров: в просрочку не входят */}
                                            <MenuItem value="CANCELLED">{t('statuses.payment.cancelled')}</MenuItem>
                                        </Select>
                                    </FormControl>
                                )} />
                            </Grid>
                            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                <Controller name="due_date_after" control={control} render={({ field }) => (
                                    <LocalizedDateField
                                        label={t('pages.finances.due_date_from')}
                                        value={field.value || null}
                                        onChange={field.onChange}
                                    />
                                )} />
                            </Grid>
                            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                <Controller name="due_date_before" control={control} render={({ field }) => (
                                    <LocalizedDateField
                                        label={t('pages.finances.due_date_to')}
                                        value={field.value || null}
                                        onChange={field.onChange}
                                    />
                                )} />
                            </Grid>
                            {/* Вторая дата платежа: по ней собирают отчёт о поступлениях.
                                Сводная таблица умела по ней фильтровать, список — нет. */}
                            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                <Controller name="payment_date_after" control={control} render={({ field }) => (
                                    <LocalizedDateField
                                        label={t('pages.finances.payment_date_from')}
                                        value={field.value || null}
                                        onChange={field.onChange}
                                    />
                                )} />
                            </Grid>
                            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                <Controller name="payment_date_before" control={control} render={({ field }) => (
                                    <LocalizedDateField
                                        label={t('pages.finances.payment_date_to')}
                                        value={field.value || null}
                                        onChange={field.onChange}
                                    />
                                )} />
                            </Grid>
                        </Grid>
                    </FilterBar>

                    <Box sx={{ flex: 1, width: '100%', minHeight: 0, display: 'flex', flexDirection: 'column' }}>
                        <LocalizedDataGrid
                            rows={payments || []}
                            columns={columns}
                            // isFetching, а не isLoading: при смене фильтра
                            // строки остаются на месте, а загрузка показывается
                            // полосой самой таблицы
                            loading={isFetching}
                            getRowClassName={getRowClassName}
                            // Страницы и сортировка — на сервере: таблица
                            // получает полсотни строк вместо нескольких тысяч
                            paginationMode="server"
                            sortingMode="server"
                            rowCount={rowCount}
                            sortModel={sortModel}
                            onSortModelChange={(model) => {
                                setSortModel(model);
                                setPage(0);
                            }}
                            paginationModel={{ page, pageSize }}
                            onPaginationModelChange={(model) => {
                                setPage(model.page);
                                if (model.pageSize !== pageSize) {
                                    setPageSize(model.pageSize);
                                    setPage(0);
                                }
                            }}
                            pageSizeOptions={[10, 25, 50, 100]}
                        />
                    </Box>

                    {/* Итоги под отфильтрованным списком: 774 платежа без общей
                        суммы заказчик считал ошибкой — суммы складывали вручную */}
                    <PaymentTotalsBar filters={filters} />
                </Box>
            </TabPanel>

            <TabPanel value={tabValue} index={TAB_CALENDAR}>
                <PaymentCalendarTab />
            </TabPanel>

            <TabPanel value={tabValue} index={TAB_DEBTS}>
                <DebtsTab />
            </TabPanel>

            <TabPanel value={tabValue} index={TAB_ONEC}>
                {onec && <OneCTab data={onec} />}
            </TabPanel>

            <TabPanel value={tabValue} index={TAB_SUMMARY}>
                <FinanceSummary />
            </TabPanel>

            <QuickAcceptPaymentDialog open={isAcceptOpen} onClose={() => setAcceptOpen(false)} />
        </Box>
    );
}