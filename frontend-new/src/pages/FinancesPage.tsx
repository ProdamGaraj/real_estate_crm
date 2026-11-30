// real_estate_crm/frontend-new/src/pages/FinancesPage.tsx

import { useState, useEffect } from 'react';
import {
    Box, Typography, CircularProgress, Alert, Link as MuiLink,
    Paper, Grid, TextField, FormControl, InputLabel, Select, MenuItem, Stack, Chip, Tabs, Tab,
    useTheme, alpha
} from '@mui/material';
import { useTranslation } from 'react-i18next';
import { translatePaymentStatus } from '../utils/translations';
import type { GridColDef, GridRowClassNameParams, GridSortModel } from '@mui/x-data-grid';
import LocalizedDataGrid from '../components/common/LocalizedDataGrid';
import { useQuery, keepPreviousData } from '@tanstack/react-query';
import { Link as RouterLink, useLocation } from 'react-router-dom';
import { useForm, Controller } from 'react-hook-form';
import { getPayments, type Payment, type PaymentListRow, type PaymentFilters } from '../api/finances';
import FinanceSummary from '../components/finances/FinanceSummary';
import PaymentTotalsBar from '../components/finances/PaymentTotalsBar';
import { LocalizedDateField } from '../components/common/LocalizedDateField';
import { formatMoney } from '../utils/currency';
import { useGridPageSize } from '../hooks/useGridPageSize';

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
                <Box sx={{ p: 3 }}>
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
    const [tabValue, setTabValue] = useState(location.state?.tab || 0);
    const columns = getColumns(t, i18n.language);
    const [filters, setFilters] = useState<PaymentFilters>(location.state?.filters || {});
    // Число строк на странице запоминается: в списке платежей их сотни,
    // и выбор «50» сбрасывался при каждом возврате в раздел
    const { pageSize, setPageSize } = useGridPageSize('payments');
    const [page, setPage] = useState(0);
    const { control, watch, reset } = useForm<PaymentFilters>({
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
                    Object.entries(value).filter(([_, v]) => v !== '' && v !== null)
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
    if (isLoading && !payments) return <CircularProgress />;
    if (isError && !payments) return <Alert severity="error">{t('errors.load_payments_error')}</Alert>;

    // Цвета для подсветки просроченных строк с учётом темы
    const overdueRowBg = alpha(theme.palette.error.main, theme.palette.mode === 'dark' ? 0.2 : 0.1);
    const overdueRowHoverBg = alpha(theme.palette.error.main, theme.palette.mode === 'dark' ? 0.3 : 0.15);

    return (
        <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 3 }}>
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
            <Typography variant="h4">{t('pages.finances.title')}</Typography>

            <Box sx={{ borderBottom: 1, borderColor: 'divider' }}>
                <Tabs value={tabValue} onChange={(_, newValue) => setTabValue(newValue)}>
                    <Tab label={t('pages.finances.payment_list')} />
                    <Tab label={t('pages.finances.summary_table')} />
                </Tabs>
            </Box>

            <TabPanel value={tabValue} index={0}>
                <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 2 }}>
                    <Paper sx={{ p: 2 }}>
                        <Typography variant="h6" sx={{ mb: 2 }}>{t('common.filters')}</Typography>
                        <Grid container spacing={2} alignItems="center">
                            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                <Controller name="client_name" control={control} render={({ field }) => (
                                    <TextField {...field} label={t('pages.finances.client_filter')} fullWidth size="small" />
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
                            <Grid size={{ xs: 6, md: 3 }}>
                                <Controller name="due_date_after" control={control} render={({ field }) => (
                                    <LocalizedDateField
                                        label={t('pages.finances.due_date_from')}
                                        value={field.value || null}
                                        onChange={field.onChange}
                                    />
                                )} />
                            </Grid>
                            <Grid size={{ xs: 6, md: 3 }}>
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
                            <Grid size={{ xs: 6, md: 3 }}>
                                <Controller name="payment_date_after" control={control} render={({ field }) => (
                                    <LocalizedDateField
                                        label={t('pages.finances.payment_date_from')}
                                        value={field.value || null}
                                        onChange={field.onChange}
                                    />
                                )} />
                            </Grid>
                            <Grid size={{ xs: 6, md: 3 }}>
                                <Controller name="payment_date_before" control={control} render={({ field }) => (
                                    <LocalizedDateField
                                        label={t('pages.finances.payment_date_to')}
                                        value={field.value || null}
                                        onChange={field.onChange}
                                    />
                                )} />
                            </Grid>
                        </Grid>
                    </Paper>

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

            <TabPanel value={tabValue} index={1}>
                <FinanceSummary />
            </TabPanel>
        </Box>
    );
}