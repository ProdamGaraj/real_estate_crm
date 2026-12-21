import { useState, useMemo } from 'react';
import type { ReactNode } from 'react';
import { useQuery, keepPreviousData } from '@tanstack/react-query';
import { useDebouncedWatch } from '../../hooks/useDebounce';
import { getApplicationSummary, downloadApplicationSummary, type ApplicationSummaryFilters } from '../../api/applications';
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
    TextField,
    Paper,
    Card,
    CardContent
} from '@mui/material';
import type { GridColDef } from '@mui/x-data-grid';
import LocalizedDataGrid from '../common/LocalizedDataGrid';
import { useForm, Controller } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import LocalizedDateField from '../common/LocalizedDateField';
import { translateApplicationSource } from '../../utils/translations';

const KpiCard = ({ title, value, color = 'text.primary', linkTo, children }: { title: string; value: number; color?: string, linkTo?: object, children?: ReactNode }) => (
    <Card sx={{ height: '100%', display: 'block', textDecoration: 'none' }} component={RouterLink} to="/applications" state={linkTo}>
        <CardContent sx={{ textAlign: 'center' }}>
            <Typography color="text.secondary">{title}</Typography>
            <Typography variant="h3" component="div" color={color}>
                {value}
            </Typography>
            {/* Элементы внутри карточки-ссылки не должны переходить по ссылке при клике */}
            {children && <Box onClick={(e) => e.preventDefault()}>{children}</Box>}
        </CardContent>
    </Card>
);

export default function ApplicationSummary() {
    const { t } = useTranslation();
    const [filters, setFilters] = useState<ApplicationSummaryFilters>({ group_by: 'created_by', days_since_update: 7 });

    const { control, watch } = useForm<ApplicationSummaryFilters>({
        defaultValues: filters
    });

    useDebouncedWatch(watch, (value) => {
        const cleanedFilters = Object.fromEntries(
            Object.entries(value).filter(([, v]) => v !== '' && v !== null)
        );
        setFilters(cleanedFilters as unknown as ApplicationSummaryFilters);
    }, 500);

    const { data, isLoading, isError } = useQuery({
        queryKey: ['applicationSummary', filters],
        queryFn: () => getApplicationSummary(filters),
        // Смена фильтра — новый ключ запроса. Без этого сводка на миг
        // подменялась крутилкой во всю вкладку
        placeholderData: keepPreviousData,
    });

    const handleDownload = () => {
        downloadApplicationSummary(filters);
    };

    const columns: GridColDef[] = useMemo(() => {
        // Состав столбцов берём из ответа, а не из выбранного разреза: пока
        // грузится новый, на экране ещё прежние строки
        const keys = Object.keys(data?.summary[0] || {});
        const bySource = keys.includes('Junk');
        const named = (value: string) => (value === 'N/A' ? t('pages.lead_sources.not_set') : value);
        const type = (value: string) => translateApplicationSource(value);
        const group: GridColDef = { field: keys[0], headerName: t('pages.applications.summary_group'), flex: 1, minWidth: 160 };
        if (bySource) group.valueFormatter = keys[0] === 'Source' ? type : named;
        const number = (field: string, headerName: string): GridColDef => (
            { field, headerName, flex: 1, minWidth: 110, type: 'number', align: 'left', headerAlign: 'left' });
        return [
            group,
            ...(bySource && keys[1] === 'Source'
                ? [{ field: 'Source', headerName: t('pages.lead_sources.type'), flex: 1, minWidth: 120, valueFormatter: type }] : []),
            ...(bySource && keys[1] === 'Lead Source'
                ? [{ field: 'Lead Source', headerName: t('pages.lead_sources.source'), flex: 1, minWidth: 120, valueFormatter: named }] : []),
            { field: 'Total Applications', headerName: t('pages.applications.total_applications'), flex: 1, minWidth: 110 },
            ...(bySource ? [
                number('Junk', t('statuses.application.junk')),
                number('Rejected', t('statuses.application.rejected')),
                number('Won', t('statuses.application.closed_won')),
            ] : []),
        ];
    }, [data, t]);

    // Крутилка вместо содержимого — только пока показывать нечего:
    // условие по данным, а не только по isLoading, иначе раздел снова
    // начнёт подменяться целиком, если placeholderData выше уберут
    if (isLoading && !data) return <CircularProgress />;
    if (isError && !data) return <Alert severity="error">{t('errors.load_summary_error')}</Alert>;

    const forgotten_date = new Date();
    forgotten_date.setDate(forgotten_date.getDate() - (filters.days_since_update || 7));


    return (
        <Stack spacing={2}>
            <Grid container spacing={2}>
                <Grid size={{ xs: 12, md: 9 }}>
                    <Paper sx={{ p: 2 }}>
                        <Typography variant="h6" sx={{ mb: 2 }}>{t('common.filters')}</Typography>
                        <Grid container spacing={2} alignItems="center">
                             <Grid size={{ xs: 12, sm: 4 }}>
                                <Controller
                                    name="group_by"
                                    control={control}
                                    render={({ field }) => (
                                        <FormControl size="small" fullWidth>
                                            <InputLabel>{t('pages.finances.group_by')}</InputLabel>
                                            <Select {...field} label={t('pages.finances.group_by')}>
                                                <MenuItem value="created_by">{t('pages.applications.by_user')}</MenuItem>
                                                <MenuItem value="status">{t('pages.finances.by_status')}</MenuItem>
                                                <MenuItem value="project">{t('pages.finances.by_project')}</MenuItem>
                                                <MenuItem value="source">{t('pages.lead_sources.by_type')}</MenuItem>
                                                <MenuItem value="lead_source">{t('pages.lead_sources.by_source')}</MenuItem>
                                                <MenuItem value="campaign">{t('pages.lead_sources.by_campaign')}</MenuItem>
                                            </Select>
                                        </FormControl>
                                    )}
                                />
                            </Grid>
                            <Grid size={{ xs: 12, sm: 4 }}>
                                <Controller name="created_at_after" control={control} render={({ field }) => (
                                    <LocalizedDateField {...field} label={t('pages.applications.created_from')} size="small" fullWidth />
                                )}/>
                            </Grid>
                            <Grid size={{ xs: 12, sm: 4 }}>
                                <Controller name="created_at_before" control={control} render={({ field }) => (
                                    <LocalizedDateField {...field} label={t('pages.applications.created_to')} size="small" fullWidth />
                                )}/>
                            </Grid>
                             <Grid size={{ xs: 12, sm: 4 }}>
                                <Button variant="contained" onClick={handleDownload} fullWidth>
                                    {t('pages.finances.export_excel')}
                                </Button>
                            </Grid>
                        </Grid>
                    </Paper>
                </Grid>
                <Grid size={{ xs: 12, md: 3 }}>
                     <KpiCard
                        title={t('pages.applications.forgotten_applications')}
                        value={data?.forgotten_count || 0}
                        color="error.main"
                        linkTo={{ tab: 0, filters: { updated_at_before: forgotten_date.toISOString().split('T')[0] } }}
                     >
                        <Stack direction="row" spacing={1} alignItems="center" justifyContent="center">
                            <Typography color="text.secondary" variant="body2">
                                {t('pages.applications.not_updated_more_than')}
                            </Typography>
                            <Controller
                                name="days_since_update"
                                control={control}
                                render={({field}) => (
                                    <TextField
                                        {...field}
                                        type="number"
                                        size="small"
                                        sx={{ width: 80, flexShrink: 0, '& input': { px: 1, textAlign: 'center' } }}
                                    />
                                )}
                            />
                            <Typography color="text.secondary" variant="body2">
                                {t('pages.applications.days')})
                            </Typography>
                        </Stack>
                     </KpiCard>
                </Grid>
            </Grid>

            <Box sx={{ height: 500, width: '100%' }}>
                <LocalizedDataGrid
                    rows={data?.summary.map((row, index) => ({ id: index, ...row })) || []}
                    columns={columns}
                />
            </Box>
        </Stack>
    );
}