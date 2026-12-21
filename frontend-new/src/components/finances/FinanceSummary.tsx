import { useState } from 'react';
import { useQuery, keepPreviousData } from '@tanstack/react-query';
import { useDebouncedWatch } from '../../hooks/useDebounce';
import { useTranslation } from 'react-i18next';
import { getFinanceSummary, downloadFinanceSummary, type FinanceSummaryFilters } from '../../api/finances';
import { translatePaymentStatus } from '../../utils/translations';
import { formatNumber } from '../../utils/currency';
import { Link as RouterLink } from 'react-router-dom';
import {
    Box,
    Typography,
    CircularProgress,
    Alert,
    FormControl,
    InputLabel,
    Select,
    MenuItem,
    Button,
    Stack,
    Grid,
    Paper,
    Card,
    CardContent,
} from '@mui/material';
import type { GridColDef } from '@mui/x-data-grid';
import LocalizedDataGrid from '../common/LocalizedDataGrid';
import { useForm, Controller } from 'react-hook-form';
import { LocalizedDateField } from '../common/LocalizedDateField';


const KpiCard = ({ title, value, color = 'text.primary', linkTo }: { title: string; value: number; color?: string, linkTo?: object }) => {
    const { i18n } = useTranslation();
    return (
        <Card sx={{ height: '100%', display: 'block', textDecoration: 'none' }} component={RouterLink} to="/finances" state={linkTo}>
            <CardContent sx={{ textAlign: 'center' }}>
                <Typography color="text.secondary">{title}</Typography>
                <Typography variant="h4" component="div" color={color}>
                    {formatNumber(value, i18n.language)}
                </Typography>
            </CardContent>
        </Card>
    );
};

export default function FinanceSummary() {
    const { t, i18n } = useTranslation();
    const [filters, setFilters] = useState<FinanceSummaryFilters>({ group_by: 'status' });

    const { control, watch } = useForm<FinanceSummaryFilters>({
        defaultValues: {
            group_by: 'status',
            due_date_after: '',
            due_date_before: '',
            payment_date_after: '',
            payment_date_before: ''
        }
    });

    useDebouncedWatch(watch, (value) => {
        const cleanedFilters = Object.fromEntries(
            Object.entries(value).filter(([, v]) => v !== '' && v !== null)
        );
        setFilters(cleanedFilters as unknown as FinanceSummaryFilters);
    }, 500);

    const { data, isLoading, isError } = useQuery({
        queryKey: ['financeSummary', filters],
        queryFn: () => getFinanceSummary(filters),
        // Смена фильтра — новый ключ запроса. Без этого сводка на миг
        // подменялась крутилкой во всю вкладку
        placeholderData: keepPreviousData,
    });

    const columns: GridColDef[] = [
        {
            field: Object.keys(data?.summary[0] || {})[0], headerName: t('pages.finances.summary_group'), flex: 1,
            // При группировке по статусу сервер отдаёт код (PENDING, PAID) — показываем название
            valueFormatter: (value: string, _row, column) => (column.field === 'Status' ? translatePaymentStatus(value) : value),
        },
        { field: 'Currency', headerName: t('pages.finances.currency'), width: 110 },
        { field: 'Total Amount', headerName: t('pages.finances.total_amount'), flex: 1, valueFormatter: (value: number) => formatNumber(value || 0, i18n.language) },
    ];

    const handleDownload = () => {
        downloadFinanceSummary(filters);
    };

    // Крутилка вместо содержимого — только пока показывать нечего:
    // условие по данным, а не только по isLoading, иначе раздел снова
    // начнёт подменяться целиком, если placeholderData выше уберут
    if (isLoading && !data) return <CircularProgress />;
    if (isError && !data) return <Alert severity="error">{t('errors.load_summary_error')}</Alert>;

    return (
        <Stack spacing={2}>
            {/* Итог в валюте сделок — когда платежи в нескольких валютах.
                Пересчёт по курсу на дату события: просрочка — на дату по графику,
                оплата — на дату оплаты */}
            {data?.widgets.in_base && (data.widgets.by_currency ?? []).length > 1 && (
                <>
                    <Grid container spacing={2}>
                        <Grid size={{ xs: 12, md: 6 }}>
                            <KpiCard
                                title={t('pages.finances.overdue_in_base', { currency: data.widgets.in_base.currency })}
                                value={data.widgets.in_base.overdue_sum || 0}
                                color="error.main"
                                linkTo={{ tab: 0, filters: { status: 'OVERDUE' } }}
                            />
                        </Grid>
                        <Grid size={{ xs: 12, md: 6 }}>
                            <KpiCard
                                title={t('pages.finances.paid_in_base', { currency: data.widgets.in_base.currency })}
                                value={data.widgets.in_base.paid_sum || 0}
                                color="success.main"
                                linkTo={{ tab: 0, filters: { status: 'PAID' } }}
                            />
                        </Grid>
                    </Grid>
                    {data.widgets.in_base.missing_rates.length > 0 && (
                        <Alert severity="warning">
                            {t('pages.finances.missing_rates', { currencies: data.widgets.in_base.missing_rates.join(', ') })}
                        </Alert>
                    )}
                </>
            )}

            {/* По карточке на валюту: суммы в разных валютах не складываются */}
            {(data?.widgets.by_currency ?? []).map((totals) => (
                <Grid container spacing={2} key={totals.currency}>
                    <Grid size={{ xs: 12, md: 6 }}>
                        <KpiCard
                            title={`${t('pages.finances.overdue_payments')}, ${totals.currency}`}
                            value={totals.overdue_sum || 0}
                            color="error.main"
                            linkTo={{ tab: 0, filters: { status: 'OVERDUE' } }}
                        />
                    </Grid>
                    <Grid size={{ xs: 12, md: 6 }}>
                        <KpiCard
                            title={`${t('pages.finances.paid_payments')}, ${totals.currency}`}
                            value={totals.paid_sum || 0}
                            color="success.main"
                            linkTo={{ tab: 0, filters: { status: 'PAID' } }}
                        />
                    </Grid>
                </Grid>
            ))}

            <Paper sx={{ p: 2 }}>
                <Typography variant="h6" sx={{ mb: 2 }}>{t('common.filters')}</Typography>
                <Grid container spacing={2} alignItems="center">
                     <Grid size={{ xs: 12, sm: 6 }}>
                        <Controller
                            name="group_by"
                            control={control}
                            render={({ field }) => (
                                <FormControl size="small" fullWidth>
                                    <InputLabel>{t('pages.finances.group_by')}</InputLabel>
                                    <Select {...field} label={t('pages.finances.group_by')}>
                                        <MenuItem value="status">{t('pages.finances.by_status')}</MenuItem>
                                        <MenuItem value="project">{t('pages.finances.by_project')}</MenuItem>
                                        <MenuItem value="manager">{t('pages.finances.by_manager')}</MenuItem>
                                    </Select>
                                </FormControl>
                            )}
                        />
                    </Grid>
                    <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                        <Controller name="due_date_after" control={control} render={({ field }) => (
                            <LocalizedDateField
                                label={t('pages.finances.due_date_from')}
                                value={field.value || null}
                                onChange={field.onChange}
                            />
                        )}/>
                    </Grid>
                    <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                        <Controller name="due_date_before" control={control} render={({ field }) => (
                            <LocalizedDateField
                                label={t('pages.finances.due_date_to')}
                                value={field.value || null}
                                onChange={field.onChange}
                            />
                        )}/>
                    </Grid>
                    <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                        <Controller name="payment_date_after" control={control} render={({ field }) => (
                            <LocalizedDateField
                                label={t('pages.finances.payment_date_from')}
                                value={field.value || null}
                                onChange={field.onChange}
                            />
                        )}/>
                    </Grid>
                    <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                        <Controller name="payment_date_before" control={control} render={({ field }) => (
                            <LocalizedDateField
                                label={t('pages.finances.payment_date_to')}
                                value={field.value || null}
                                onChange={field.onChange}
                            />
                        )}/>
                    </Grid>
                     <Grid size={{ xs: 12, sm: 6 }}>
                        <Button variant="contained" onClick={handleDownload} fullWidth>
                            {t('pages.finances.export_excel')}
                        </Button>
                    </Grid>
                </Grid>
            </Paper>

            <Box sx={{ height: 500, width: '100%' }}>
                <LocalizedDataGrid
                    rows={data?.summary.map((row, index) => ({ id: index, ...row })) || []}
                    columns={columns}
                />
            </Box>
        </Stack>
    );
}