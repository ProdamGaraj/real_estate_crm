import { useState } from 'react';
import { useQuery, keepPreviousData } from '@tanstack/react-query';
import { useDebouncedWatch } from '../../hooks/useDebounce';
import { getDealSummary, downloadDealSummary, type DealSummaryFilters, type DealSummaryRow } from '../../api/deals';
import { Link as RouterLink } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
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
    CardContent
} from '@mui/material';
import LocalizedDateField from '../common/LocalizedDateField';
import type { GridColDef } from '@mui/x-data-grid';
import LocalizedDataGrid from '../common/LocalizedDataGrid';
import { useForm, Controller } from 'react-hook-form';


const KpiCard = ({ title, value, color = 'text.primary', linkTo }: { title: string; value: number; color?: string, linkTo?: object }) => (
    <Card sx={{ height: '100%', display: 'block', textDecoration: 'none' }} component={RouterLink} to="/deals" state={linkTo}>
        <CardContent sx={{ textAlign: 'center' }}>
            <Typography color="text.secondary">{title}</Typography>
            <Typography variant="h4" component="div" color={color}>
                {value}
            </Typography>
        </CardContent>
    </Card>
);

export default function DealSummary() {
    const { t, i18n } = useTranslation();
    const [filters, setFilters] = useState<DealSummaryFilters>({ group_by: 'created_by' });

    const { control, watch } = useForm<DealSummaryFilters>({
        defaultValues: {
            group_by: 'created_by',
            created_at_after: '',
            created_at_before: ''
        }
    });

    useDebouncedWatch(watch, (value) => {
        const cleanedFilters = Object.fromEntries(
            Object.entries(value).filter(([, v]) => v !== '' && v !== null)
        );
        setFilters(cleanedFilters as unknown as DealSummaryFilters);
    }, 500);

    const { data, isLoading, isError } = useQuery({
        queryKey: ['dealSummary', filters],
        queryFn: () => getDealSummary(filters),
        // Смена фильтра — новый ключ запроса. Без этого сводка на миг
        // подменялась крутилкой во всю вкладку
        placeholderData: keepPreviousData,
    });

    // Сделки группы по статусам. Раньше была одна колонка «Всего сделок» вместе
    // с отменёнными и расторгнутыми, и число выглядело завышенным.
    // «Итого» — все, кроме отменённых
    const statusColumn = (field: keyof DealSummaryRow, status: string): GridColDef => ({
        field, headerName: t(`statuses.deal.${status}`), type: 'number', flex: 1, minWidth: 110,
    });
    const columns: GridColDef[] = [
        {
            field: 'group', headerName: t('pages.deals.summary_group'), flex: 1.5, minWidth: 180,
            // При группировке по статусу в строке приходит код статуса
            valueFormatter: (value: string) => filters.group_by === 'status' ? t(`statuses.deal.${value}`, value) : value,
        },
        statusColumn('in_progress', 'IN_PROGRESS'),
        statusColumn('closed_won', 'CLOSED_WON'),
        statusColumn('terminated', 'TERMINATED'),
        statusColumn('cancelled', 'CANCELLED'),
        {
            field: 'total', headerName: t('pages.deals.summary_total'), type: 'number', flex: 1, minWidth: 150,
            renderCell: (params) => <Typography component="span" fontWeight="bold">{params.value}</Typography>,
        },
    ];

    const handleDownload = () => {
        downloadDealSummary(filters, i18n.language);
    };

    // Крутилка вместо содержимого — только пока показывать нечего:
    // условие по данным, а не только по isLoading, иначе раздел снова
    // начнёт подменяться целиком, если placeholderData выше уберут
    if (isLoading && !data) return <CircularProgress />;
    if (isError && !data) return <Alert severity="error">{t('errors.load_summary_error')}</Alert>;

    return (
        <Stack spacing={2}>
            <Grid container spacing={2}>
                {/* Колонки и плитки «Бронь» здесь больше нет: бронь — отдельная
                    сущность со своим разделом, а в воронке сделок брони
                    искажали и число сделок, и конверсию */}
                <Grid size={{ xs: 12, sm: 4, md: 3 }}><KpiCard title={t('pages.deals.status_in_progress')} value={data?.widgets.in_progress_count || 0} color="primary.main" linkTo={{ tab: 0, filters: { status: 'IN_PROGRESS' } }}/></Grid>
                <Grid size={{ xs: 12, sm: 4, md: 3 }}><KpiCard title={t('pages.deals.status_completed')} value={data?.widgets.closed_won_count || 0} color="success.main" linkTo={{ tab: 0, filters: { status: 'CLOSED_WON' } }}/></Grid>
                <Grid size={{ xs: 12, sm: 6, md: 3 }}><KpiCard title={t('pages.deals.status_terminated')} value={data?.widgets.terminated_count || 0} color="warning.main" linkTo={{ tab: 0, filters: { status: 'TERMINATED' } }}/></Grid>
                <Grid size={{ xs: 12, sm: 6, md: 3 }}><KpiCard title={t('pages.deals.status_cancelled')} value={data?.widgets.cancelled_count || 0} color="error.main" linkTo={{ tab: 0, filters: { status: 'CANCELLED' } }}/></Grid>
            </Grid>

            <Paper sx={{ p: 2 }}>
                <Grid container spacing={2} alignItems="center">
                     <Grid size={{ xs: 12, sm: 4 }}>
                        <Controller
                            name="group_by"
                            control={control}
                            render={({ field }) => (
                                <FormControl size="small" fullWidth>
                                    <InputLabel>{t('pages.deals.group_by')}</InputLabel>
                                    <Select {...field} label={t('pages.deals.group_by')}>
                                        <MenuItem value="created_by">{t('pages.deals.group_by_manager')}</MenuItem>
                                        <MenuItem value="project">{t('pages.deals.group_by_project')}</MenuItem>
                                        <MenuItem value="status">{t('pages.deals.group_by_status')}</MenuItem>
                                    </Select>
                                </FormControl>
                            )}
                        />
                    </Grid>
                    <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                        <Controller name="created_at_after" control={control} render={({ field }) => (
                            <LocalizedDateField label={t('pages.deals.created_from')} value={field.value} onChange={field.onChange} size="small" />
                        )}/>
                    </Grid>
                    <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                        <Controller name="created_at_before" control={control} render={({ field }) => (
                            <LocalizedDateField label={t('pages.deals.created_to')} value={field.value} onChange={field.onChange} size="small" />
                        )}/>
                    </Grid>
                     <Grid size={{ xs: 12, sm: 2 }}>
                        <Button variant="contained" onClick={handleDownload} fullWidth>
                            {t('pages.deals.export_excel')}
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