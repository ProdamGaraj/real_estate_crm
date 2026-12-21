import { useState, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import {
    Box, Typography, Link as MuiLink, Grid, TextField, FormControl, InputLabel, Select, MenuItem, 
    Tabs, Tab
} from '@mui/material';
import type { GridColDef } from '@mui/x-data-grid';
import ResponsiveDataView from '../components/common/ResponsiveDataView';
import type { MobileCardField } from '../components/common/MobileCardList';
import { useQuery, keepPreviousData } from '@tanstack/react-query';
import { useDebouncedWatch } from '../hooks/useDebounce';
import { Link as RouterLink, useLocation, useNavigate } from 'react-router-dom';
import { useForm, Controller } from 'react-hook-form';
import { getProjects } from '../api/projects';
import { getDeals, type DealListItem, type DealFilters } from '../api/deals';
import PeopleFilter from '../components/common/PeopleFilter';
import { useAuthStore } from '../store/authStore';
import { hasPermission } from '../utils/permissions';
import { joinPeople, peopleNames, splitPeople, usePeopleOptions } from '../hooks/usePeopleOptions';
import { formatMoney } from '../utils/currency';
import DealSummary from '../components/deals/DealSummary';
import { LocalizedDateField } from '../components/common/LocalizedDateField';
import { useIsMobile } from '../hooks/useMobile';
import FilterBar from '../components/common/FilterBar';
import ExportButton from '../components/common/ExportButton';
import YesNoSelect from '../components/common/YesNoSelect';
import { getPaymentTypes } from '../api/finances';
import { asDate, buildChips, byId } from '../utils/filterChips';

const PROPERTY_TYPES = ['APARTMENT', 'COMMERCIAL', 'PARKING', 'STORAGE', 'COTTAGE'] as const;
const PAYMENT_STATES = ['overdue', 'on_track', 'paid', 'no_schedule'] as const;
const DEAL_STATUSES = ['IN_PROGRESS', 'CLOSED_WON', 'CANCELLED', 'TERMINATED'] as const;
// Пустые значения всех полей окна — для «Сбросить»
const EMPTY_FILTERS: DealFilters = {
    search: '', contract_number: '', status: '', property_id: null, created_by_id: null, project_id: '',
    building_id: '', property_type: '', payment_state: '', payment_plan: '', signed: '', has_discount: '',
    price_min: '', price_max: '', has_debt: undefined, contract_date_after: '', contract_date_before: '',
    created_at_after: '', created_at_before: '',
};
import DetailPanel from '../components/common/DetailPanel';
import { useDetailOutlet } from '../hooks/useDetailOutlet';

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

export default function DealsPage() {
    const { t, i18n } = useTranslation();
    const navigate = useNavigate();
    const isMobile = useIsMobile();
    // Карточка открывается панелью поверх списка (дочерний маршрут)
    const panel = useDetailOutlet('/deals');

    const columns: GridColDef<DealListItem>[] = [
        {
            field: 'id',
            headerName: t('table.id'),
            width: 90,
            renderCell: (params) => (
                <MuiLink component={RouterLink} to={`/deals/${params.id}`} underline="hover">
                    {params.id}
                </MuiLink>
            )
        },
        { 
            field: 'status', 
            headerName: t('table.status'), 
            flex: 1,
            valueGetter: (value: string) => t(`statuses.deal.${value}`, value)
        },
        { field: 'contract_number', headerName: t('pages.deals.contract_number'), flex: 1 },
        { field: 'client', headerName: t('table.client'), flex: 1 },
        { field: 'property', headerName: t('table.property'), flex: 1 },
        {
            field: 'contract_price', headerName: t('table.contract_price'), flex: 1,
            // Сделки компании могут быть в разных валютах (старые — в прежней валюте сделок)
            valueFormatter: (value: number, row: DealListItem) => value ? formatMoney(value, row.currency, i18n.language) : '',
        },
        { field: 'created_by', headerName: t('table.manager'), flex: 1 },
        {
            field: 'created_at',
            headerName: t('table.created_at'),
            type: 'dateTime',
            flex: 1,
            valueGetter: (value) => new Date(value),
        },
    ];

    // Mobile card fields
    const mobileFields: MobileCardField<DealListItem>[] = [
        {
            key: 'client',
            label: 'table.client',
            primary: true,
        },
        {
            key: 'property',
            label: 'table.property',
            secondary: true,
        },
        {
            key: 'status',
            label: 'table.status',
            chip: true,
            chipColor: (value: string) => {
                switch (value) {
                    case 'CLOSED_WON': return 'success';
                    case 'CANCELLED':
                    case 'TERMINATED': return 'error';
                    case 'IN_PROGRESS': return 'warning';
                    default: return 'default';
                }
            },
            render: (value: string) => t(`statuses.deal.${value}`, value),
        },
        {
            key: 'contract_number',
            label: 'pages.deals.contract_number',
            render: (value: string | null) => value || '-',
        },
        {
            key: 'contract_price',
            label: 'table.contract_price',
            render: (value: number, item: DealListItem) => value ? formatMoney(value, item.currency, i18n.language) : '-',
        },
        {
            key: 'created_by',
            label: 'table.manager',
        },
    ];
    const location = useLocation();
    const [rawTab, setTabValue] = useState(location.state?.tab || 0);
    const { user } = useAuthStore();
    // «Сводная таблица» — отчёт: без права «Отчёты» сервер отвечает отказом,
    // поэтому вкладки у такой роли нет (раньше она открывалась с ошибкой)
    const canSummary = hasPermission(user, 'VIEW', 'REPORT');
    const tabValue = canSummary ? rawTab : 0;
    const [filters, setFilters] = useState<DealFilters>(location.state?.filters || {});
    const { control, watch, reset, setValue } = useForm<DealFilters>({
        defaultValues: filters
    });

    useEffect(() => {
        if (location.state) {
            setTabValue(location.state.tab || 0);
            setFilters(location.state.filters || {});
            reset(location.state.filters || {});
        }
    }, [location.state, reset]);

    // Кружки менеджеров — из самих сделок, которые видит сотрудник
    const people = usePeopleOptions('/deals/');
    const { data: projects } = useQuery({ queryKey: ['projects'], queryFn: () => getProjects() });
    const { data: paymentPlans } = useQuery({ queryKey: ['paymentTypes'], queryFn: getPaymentTypes });
    // Дома выбранного проекта, без проекта — все дома с названием проекта
    const chosenProject = watch('project_id');
    const buildings = (projects ?? [])
        .filter((project) => !chosenProject || project.id === Number(chosenProject))
        .flatMap((project) => (project.buildings ?? []).map((building) => ({
            id: building.id, name: chosenProject ? building.name : `${project.name} · ${building.name}`,
        })));
    const yesNo = (yes: string, no: string) => (value: unknown) => (value === 'true' ? yes : no);
    // Метки включённых отборов
    const filterChips = buildChips(filters as Record<string, unknown>, [
        { key: 'contract_number', label: t('pages.deals.contract_number') },
        { key: 'status', label: t('forms.status'), format: (value) => t(`statuses.deal.${value}`) },
        { key: 'property_id', label: t('pages.deals.property_id_filter') },
        { key: 'created_by_id', label: t('kanban.managers'), format: (value) => peopleNames(people, value) },
        { key: 'project_id', label: t('finance_tabs.project'), format: byId(projects, (row) => row.name) },
        { key: 'building_id', label: t('list_filters.building'), format: byId(buildings, (row) => row.name) },
        { key: 'property_type', label: t('list_filters.property_type'), format: (value) => t(`property_types.${value}`) },
        { key: 'payment_state', label: t('list_filters.payment_state'), format: (value) => t(`list_filters.state_${value}`) },
        { key: 'payment_plan', label: t('pages.deals.payment_plan'), format: byId(paymentPlans, (row) => row.name) },
        { key: 'signed', label: t('list_filters.signature'),
          format: yesNo(t('list_filters.signed_yes'), t('list_filters.signed_no')) },
        { key: 'has_discount', label: t('list_filters.discount'),
          format: yesNo(t('list_filters.discount_yes'), t('list_filters.discount_no')) },
        { key: 'created_at_after', label: t('list_filters.created_from'), format: asDate },
        { key: 'created_at_before', label: t('list_filters.created_to'), format: asDate },
        { key: 'price_min', label: t('filters_ext.price_from') },
        { key: 'price_max', label: t('filters_ext.price_to') },
        // «Есть просрочка» из старых ссылок: в окне её заменил отбор «Оплата по графику»
        { key: 'has_debt', label: t('filters_ext.has_debt'), format: () => '' },
        { key: 'contract_date_after', label: t('pages.deals.contract_date_from'), format: asDate },
        { key: 'contract_date_before', label: t('pages.deals.contract_date_to'), format: asDate },
    ], (key) => setValue(key as keyof DealFilters, (['property_id', 'created_by_id'].includes(key) ? null : '') as never));

    useDebouncedWatch(watch, (value) => {
        const cleanedFilters = Object.fromEntries(
            Object.entries(value).filter(([, v]) => v !== '' && v !== null)
        );
        setFilters(cleanedFilters);
    });

    const { data: deals, isLoading, isError } = useQuery({
        queryKey: ['deals', filters],
        queryFn: () => getDeals(filters),
        // Смена фильтра — это новый ключ запроса и новые данные. Без этой
        // строки список на миг становился пустым, а разделы с крутилкой
        // во всю страницу подменялись целиком
    placeholderData: keepPreviousData,
    });

    const handleDealClick = (deal: DealListItem) => {
        navigate(`/deals/${deal.id}`);
    };

    return (
        <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: isMobile ? 2 : 3 }}>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <Typography variant={isMobile ? 'h5' : 'h4'}>{t('pages.deals.title')}</Typography>
            </Box>

            {/* Вкладки; поиск, «Фильтры», менеджеры и Excel — строкой ниже */}
            <Box sx={{ borderBottom: 1, borderColor: 'divider', display: 'flex', alignItems: 'center', columnGap: 2,
                rowGap: 1, flexWrap: 'wrap' }}>
                <Tabs 
                    value={tabValue} 
                    onChange={(_, newValue) => setTabValue(newValue)}
                    variant={isMobile ? 'fullWidth' : 'standard'}
                    sx={isMobile ? { width: '100%' } : undefined}
                >
                    <Tab label={t('pages.deals.deal_list')} />
                    {canSummary && <Tab label={t('pages.deals.summary_table')} />}
                </Tabs>
            </Box>

            <TabPanel value={tabValue} index={0}>
                <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 2 }}>
                    {/* Фильтры одной строкой: поиск на виду, остальное — окном, включённые отборы — метками */}
                    <FilterBar
                        quick={<Controller name="search" control={control} render={({ field }) => (
                                        <TextField {...field} value={field.value || ''} label={t('filters_ext.client_phone_contract')} fullWidth size="small" />
                                    )} />}
                        // Кто выбран — видно на кнопке сотрудников; метка остаётся только в окне выгрузки
                        chips={filterChips.filter((chip) => chip.key !== 'created_by_id')}
                        people={<PeopleFilter label={t('kanban.managers')} options={people}
                            value={splitPeople(watch('created_by_id'))}
                            onChange={(keys) => setValue('created_by_id', (joinPeople(keys) ?? null) as never)} storageKey="deals" />}
                        onReset={() => reset({ ...EMPTY_FILTERS, created_by_id: watch('created_by_id') ?? null })}
                        resultCount={deals?.length}
                        title={t('pages.deals.filters_title')}
                        actions={<ExportButton resource="DEAL" endpoint="/deals/" filters={filters} storageKey="deals"
                            chips={filterChips} search={filters.search} />}
                    >
                        <Grid container spacing={2} alignItems="center">
                                
                                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                    <Controller name="contract_number" control={control} render={({ field }) => (
                                        <TextField {...field} value={field.value || ''} label={t('pages.deals.contract_number')} fullWidth size="small" />
                                    )} />
                                </Grid>
                                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                    <Controller name="status" control={control} defaultValue="" render={({ field }) => (
                                        <FormControl fullWidth size="small">
                                            <InputLabel>{t('forms.status')}</InputLabel>
                                            <Select {...field} label={t('forms.status')}>
                                                <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                                                {DEAL_STATUSES.map((status) => (
                                                    <MenuItem key={status} value={status}>{t(`statuses.deal.${status}`)}</MenuItem>
                                                ))}
                                            </Select>
                                        </FormControl>
                                    )} />
                                </Grid>
                                {(
                                    <>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="property_id" control={control} render={({ field }) => (
                                                <TextField {...field} value={field.value || ''} label={t('pages.deals.property_id_filter')} type="number" fullWidth size="small" />
                                            )} />
                                        </Grid>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="project_id" control={control} render={({ field }) => (
                                                <FormControl fullWidth size="small">
                                                    <InputLabel>{t('finance_tabs.project')}</InputLabel>
                                                    <Select {...field} value={field.value ?? ''} label={t('finance_tabs.project')}
                                                        onChange={(event) => { field.onChange(event.target.value); setValue('building_id', ''); }}>
                                                        <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                                                        {(projects ?? []).map((project) => (
                                                            <MenuItem key={project.id} value={project.id}>{project.name}</MenuItem>
                                                        ))}
                                                    </Select>
                                                </FormControl>
                                            )} />
                                        </Grid>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="building_id" control={control} render={({ field }) => (
                                                <FormControl fullWidth size="small">
                                                    <InputLabel>{t('list_filters.building')}</InputLabel>
                                                    <Select {...field} value={field.value ?? ''} label={t('list_filters.building')}>
                                                        <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                                                        {buildings.map((building) => (
                                                            <MenuItem key={building.id} value={building.id}>{building.name}</MenuItem>
                                                        ))}
                                                    </Select>
                                                </FormControl>
                                            )} />
                                        </Grid>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="property_type" control={control} render={({ field }) => (
                                                <FormControl fullWidth size="small">
                                                    <InputLabel>{t('list_filters.property_type')}</InputLabel>
                                                    <Select {...field} value={field.value ?? ''} label={t('list_filters.property_type')}>
                                                        <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                                                        {PROPERTY_TYPES.map((type) => (
                                                            <MenuItem key={type} value={type}>{t(`property_types.${type}`)}</MenuItem>
                                                        ))}
                                                    </Select>
                                                </FormControl>
                                            )} />
                                        </Grid>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="payment_state" control={control} render={({ field }) => (
                                                <FormControl fullWidth size="small">
                                                    <InputLabel>{t('list_filters.payment_state')}</InputLabel>
                                                    <Select {...field} value={field.value ?? ''} label={t('list_filters.payment_state')}>
                                                        <MenuItem value=""><em>{t('list_filters.any')}</em></MenuItem>
                                                        {PAYMENT_STATES.map((state) => (
                                                            <MenuItem key={state} value={state}>{t(`list_filters.state_${state}`)}</MenuItem>
                                                        ))}
                                                    </Select>
                                                </FormControl>
                                            )} />
                                        </Grid>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="payment_plan" control={control} render={({ field }) => (
                                                <FormControl fullWidth size="small">
                                                    <InputLabel>{t('pages.deals.payment_plan')}</InputLabel>
                                                    <Select {...field} value={field.value ?? ''} label={t('pages.deals.payment_plan')}>
                                                        <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                                                        {(paymentPlans ?? []).map((plan) => (
                                                            <MenuItem key={plan.id} value={plan.id}>{plan.name}</MenuItem>
                                                        ))}
                                                    </Select>
                                                </FormControl>
                                            )} />
                                        </Grid>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="signed" control={control} render={({ field }) => (
                                                <YesNoSelect label={t('list_filters.signature')} value={field.value} onChange={field.onChange}
                                                    yesLabel={t('list_filters.signed_yes')} noLabel={t('list_filters.signed_no')} />
                                            )} />
                                        </Grid>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="has_discount" control={control} render={({ field }) => (
                                                <YesNoSelect label={t('list_filters.discount')} value={field.value} onChange={field.onChange}
                                                    yesLabel={t('list_filters.discount_yes')} noLabel={t('list_filters.discount_no')} />
                                            )} />
                                        </Grid>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="price_min" control={control} render={({ field }) => (
                                                <TextField {...field} value={field.value ?? ''} type="number" label={t('filters_ext.price_from')} fullWidth size="small" />
                                            )} />
                                        </Grid>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="price_max" control={control} render={({ field }) => (
                                                <TextField {...field} value={field.value ?? ''} type="number" label={t('filters_ext.price_to')} fullWidth size="small" />
                                            )} />
                                        </Grid>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="contract_date_after" control={control} render={({ field }) => (
                                                <LocalizedDateField
                                                    label={t('pages.deals.contract_date_from')}
                                                    value={field.value || null}
                                                    onChange={field.onChange}
                                                />
                                            )} />
                                        </Grid>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="contract_date_before" control={control} render={({ field }) => (
                                                <LocalizedDateField
                                                    label={t('pages.deals.contract_date_to')}
                                                    value={field.value || null}
                                                    onChange={field.onChange}
                                                />
                                            )} />
                                        </Grid>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="created_at_after" control={control} render={({ field }) => (
                                                <LocalizedDateField label={t('list_filters.created_from')} value={field.value || null}
                                                    onChange={field.onChange} />
                                            )} />
                                        </Grid>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="created_at_before" control={control} render={({ field }) => (
                                                <LocalizedDateField label={t('list_filters.created_to')} value={field.value || null}
                                                    onChange={field.onChange} />
                                            )} />
                                        </Grid>
                                    </>
                                )}
                            </Grid>
                    </FilterBar>

                    <Box sx={{ flex: 1, width: '100%', minHeight: 0, display: 'flex', flexDirection: 'column' }}>
                        <ResponsiveDataView
                            tableKey="deals"
                            data={deals || []}
                            columns={columns}
                            mobileFields={mobileFields}
                            isLoading={isLoading}
                            error={isError ? t('errors.load_deals_error') : undefined}
                            onRowClick={handleDealClick}
                        />
                    </Box>
                </Box>
            </TabPanel>

            <TabPanel value={tabValue} index={1}>
                <DealSummary />
            </TabPanel>
            {/* Сделка — широкой панелью: в ней плитки сумм и график платежей */}
            <DetailPanel open={panel.open} onClose={panel.close} size="wide">{panel.outlet}</DetailPanel>
        </Box>
    );
}
