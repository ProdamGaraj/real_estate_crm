import { useState, useEffect } from 'react';
import {
    Box, Typography, Chip, Link as MuiLink, Grid, TextField, FormControl, InputLabel, Select, MenuItem, 
    Stack, Tabs, Tab,
} from '@mui/material';
import { useTranslation } from 'react-i18next';
import { translateMeetingStatus } from '../utils/translations';
import type { GridColDef } from '@mui/x-data-grid';
import ResponsiveDataView from '../components/common/ResponsiveDataView';
import type { MobileCardField } from '../components/common/MobileCardList';
import LocalizedDateField from '../components/common/LocalizedDateField';
import { useQuery, useQueryClient, keepPreviousData } from '@tanstack/react-query';
import { useDebouncedWatch } from '../hooks/useDebounce';
import { getMeetings, type Meeting, type MeetingFilters } from '../api/meetings';
import MeetingDetailModal from '../components/meetings/MeetingDetailModal';
import { Link as RouterLink, useLocation } from 'react-router-dom';
import { useForm, Controller } from 'react-hook-form';
import PeopleFilter from '../components/common/PeopleFilter';
import { useAuthStore } from '../store/authStore';
import { hasPermission } from '../utils/permissions';
import { joinPeople, peopleNames, splitPeople, usePeopleOptions } from '../hooks/usePeopleOptions';
import MeetingSummary from '../components/meetings/MeetingSummary';
import { useIsMobile } from '../hooks/useMobile';
import FilterBar from '../components/common/FilterBar';
import ExportButton from '../components/common/ExportButton';
import YesNoSelect from '../components/common/YesNoSelect';
import { getProjects } from '../api/projects';
import { asDate, buildChips } from '../utils/filterChips';
import MeetingCalendarView from '../components/meetings/MeetingCalendarView';
import { ToggleButton, ToggleButtonGroup } from '@mui/material';
import CalendarMonthIcon from '@mui/icons-material/CalendarMonth';
import ViewListIcon from '@mui/icons-material/ViewList';

// Календарь или список: по умолчанию календарь, выбор запоминается
const MEETINGS_VIEW_KEY = 'meetings:view';

interface TabPanelProps {
    children?: React.ReactNode;
    index: number;
    value: number;
    isMobile?: boolean;
}

function TabPanel(props: TabPanelProps) {
    const { children, value, index, isMobile = false, ...other } = props;
    return (
        <div
            role="tabpanel"
            hidden={value !== index}
            {...other}
        >
            {value === index && (
                <Box sx={{ p: isMobile ? 1 : 0 }}>
                    {children}
                </Box>
            )}
        </div>
    );
}

export default function MeetingsPage() {
    const { t } = useTranslation();
    const location = useLocation();
    const isMobile = useIsMobile();
    const [selectedMeeting, setSelectedMeeting] = useState<Meeting | null>(null);
    const [rawTab, setTabValue] = useState(location.state?.tab || 0);
    const { user } = useAuthStore();
    // «Сводная таблица» — отчёт: без права «Отчёты» сервер отвечает отказом,
    // поэтому вкладки у такой роли нет (раньше она открывалась с ошибкой)
    const canSummary = hasPermission(user, 'VIEW', 'REPORT');
    const tabValue = canSummary ? rawTab : 0;
    const [filters, setFilters] = useState<MeetingFilters>(location.state?.filters || {});
    const [view, setViewState] = useState<'calendar' | 'list'>(
        () => (localStorage.getItem(MEETINGS_VIEW_KEY) === 'list' ? 'list' : 'calendar'));
    const setView = (value: 'calendar' | 'list') => {
        setViewState(value);
        localStorage.setItem(MEETINGS_VIEW_KEY, value);
    };
    const queryClient = useQueryClient();
    const { control, watch, reset, setValue } = useForm<MeetingFilters>({
        defaultValues: filters,
    });

    useEffect(() => {
        if (location.state) {
            setTabValue(location.state.tab || 0);
            setFilters(location.state.filters || {});
            reset(location.state.filters || {});
        }
    }, [location.state, reset]);

    // Исполнители и «Кто назначил» — из самих встреч, которые видит сотрудник
    const people = usePeopleOptions('/meetings/');
    const creators = usePeopleOptions('/meetings/', true, 'creator');
    const { data: projects } = useQuery({ queryKey: ['projects'], queryFn: () => getProjects() });
    // Дома выбранного проекта, без проекта — все дома с названием проекта
    const chosenProject = watch('project_id');
    const buildings = (projects ?? [])
        .filter((project) => !chosenProject || project.id === Number(chosenProject))
        .flatMap((project) => (project.buildings ?? []).map((building) => ({
            id: building.id, name: chosenProject ? building.name : `${project.name} · ${building.name}`,
        })));
    const nameOf = (rows: { id: number; name: string }[] | undefined) => (value: unknown) =>
        rows?.find((row) => String(row.id) === String(value))?.name ?? String(value);

    useDebouncedWatch(watch, (value) => setFilters(value));
    // Метки включённых отборов
    const filterChips = buildChips(filters as Record<string, unknown>, [
        { key: 'status', label: t('forms.status'), format: (value) => t(`statuses.meeting.${value}`) },
        { key: 'executor_id', label: t('kanban.assignees'), format: (value) => peopleNames(people, value) },
        { key: 'state', label: t('meeting_filters.state'), format: (value) => t(`meeting_states.${value}`) },
        { key: 'creator_id', label: t('meeting_filters.creator'), format: (value) => peopleNames(creators, value) },
        { key: 'project_id', label: t('finance_tabs.project'), format: nameOf(projects) },
        { key: 'building_id', label: t('list_filters.building'), format: nameOf(buildings) },
        { key: 'has_application', label: t('meeting_filters.application'),
          format: (value) => (value === 'true' ? t('meeting_filters.with_application') : t('meeting_filters.without_application')) },
        { key: 'planned_date_after', label: t('pages.meetings.plan_from'), format: asDate },
        { key: 'planned_date_before', label: t('pages.meetings.plan_to'), format: asDate },
        { key: 'created_at_after', label: t('list_filters.created_from'), format: asDate },
        { key: 'created_at_before', label: t('list_filters.created_to'), format: asDate },
    ], (key) => setValue(key as keyof MeetingFilters, (['executor_id', 'creator_id'].includes(key) ? null : '') as never));

    const { data, isLoading, isError } = useQuery({
        queryKey: ['meetings', filters],
        queryFn: () => getMeetings(filters),
        // Смена фильтра — это новый ключ запроса и новые данные. Без этой
        // строки список на миг становился пустым, а разделы с крутилкой
        // во всю страницу подменялись целиком
        placeholderData: keepPreviousData,
    });

    const sortedMeetings = [...(data || [])].sort((a, b) => {
        const aNeedsResult = a.is_auto_created && !a.result_comment;
        const bNeedsResult = b.is_auto_created && !b.result_comment;
        if (aNeedsResult && !bNeedsResult) return -1;
        if (!aNeedsResult && bNeedsResult) return 1;
        return new Date(b.planned_date).getTime() - new Date(a.planned_date).getTime();
    });

    const columns: GridColDef<Meeting>[] = [
        { field: 'id', headerName: t('table.id'), width: 80 },
        {
            field: 'client', headerName: t('table.client'), width: 220,
            renderCell: (params) => (
                <MuiLink component={RouterLink} to={`/clients/${params.row.client.id}`} underline="hover">
                    {params.row.client.full_name}
                </MuiLink>
            )
        },
        {
            field: 'status',
            headerName: t('forms.status'),
            width: 180,
            renderCell: (params) => {
                const needsResult = params.row.is_auto_created && !params.row.result_comment;
                let label = translateMeetingStatus(params.row.status);
                let color: "default" | "success" | "warning" | "error" | "info" = "default";

                if (needsResult) {
                    label = t('pages.meetings.needs_result');
                    color = "info";
                } else if (params.row.is_overdue) {
                    label = t('pages.meetings.overdue');
                    color = 'error';
                } else if (params.value === 'COMPLETED') {
                    color = 'success';
                } else if (params.value === 'CANCELLED') {
                    color = 'warning';
                }
                return <Chip label={label} color={color} size="small" variant={needsResult ? "outlined" : "filled"} />;
            },
        },
        { field: 'planned_date', headerName: t('pages.meetings.planned_date'), width: 180, type: 'dateTime', valueGetter: (value) => new Date(value) },
        { field: 'executor', headerName: t('pages.meetings.executor'), width: 150 },
        { field: 'creator', headerName: t('pages.meetings.creator'), width: 150, valueGetter: (value) => value || t('common.system') },
    ];

    // Mobile card fields
    const mobileFields: MobileCardField<Meeting>[] = [
        {
            key: 'client.full_name',
            label: 'table.client',
            primary: true,
        },
        {
            key: 'planned_date',
            label: 'pages.meetings.planned_date',
            secondary: true,
            render: (value: string) => new Date(value).toLocaleString(),
        },
        {
            key: 'status',
            label: 'forms.status',
            chip: true,
            chipColor: (value: string) => {
                switch (value) {
                    case 'COMPLETED': return 'success';
                    case 'CANCELLED': return 'warning';
                    default: return 'default';
                }
            },
            render: (value: string) => translateMeetingStatus(value),
        },
        {
            key: 'executor',
            label: 'pages.meetings.executor',
        },
    ];

    const handleMeetingClick = (meeting: Meeting) => {
        setSelectedMeeting(meeting);
    };

    return (
        <Stack spacing={2}>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <Typography variant={isMobile ? 'h5' : 'h4'}>{t('pages.meetings.title')}</Typography>
            </Box>

            {/* Вкладки и вид; поиск, «Фильтры», исполнители и Excel — строкой ниже */}
            <Box sx={{ borderBottom: 1, borderColor: 'divider', display: 'flex', alignItems: 'center', columnGap: 2,
                rowGap: 1, flexWrap: 'wrap' }}>
                <Tabs 
                    value={tabValue} 
                    onChange={(_e, newValue) => setTabValue(newValue)}
                    variant={isMobile ? 'fullWidth' : 'standard'}
                    sx={isMobile ? { width: '100%' } : undefined}
                >
                    <Tab label={t('pages.meetings.meeting_list')} />
                    {canSummary && <Tab label={t('pages.meetings.summary_table')} />}
                </Tabs>
                <Box sx={{ flex: 1 }} />
                {tabValue === 0 && (
                    <ToggleButtonGroup value={view} exclusive size="small" sx={{ mr: 1 }}
                        onChange={(_, value) => value && setView(value)}>
                        <ToggleButton value="calendar" title={t('highlight.view_calendar')}><CalendarMonthIcon fontSize="small" /></ToggleButton>
                        <ToggleButton value="list" title={t('highlight.view_list')}><ViewListIcon fontSize="small" /></ToggleButton>
                    </ToggleButtonGroup>
                )}
            </Box>

            <TabPanel value={tabValue} index={0} isMobile={isMobile}>
                <Stack spacing={2}>
                    {/* Фильтры одной строкой: поиск на виду, остальное — окном, включённые отборы — метками */}
                    <FilterBar
                        quick={<Controller name="search" control={control} render={({ field }) => (
                                            <TextField {...field} onChange={field.onChange} value={field.value || ''} label={t('filters_ext.client_or_phone')} fullWidth size="small" />
                                        )}
                                    />}
                        // Кто выбран — видно на кнопке сотрудников; метка остаётся только в окне выгрузки
                        chips={filterChips.filter((chip) => chip.key !== 'executor_id')}
                        people={<PeopleFilter label={t('kanban.assignees')} options={people}
                            value={splitPeople(watch('executor_id'))}
                            onChange={(keys) => setValue('executor_id', (joinPeople(keys) ?? null) as never)} storageKey="meetings" />}
                        onReset={() => reset({ search: '', status: '', executor_id: watch('executor_id') ?? null, state: '', creator_id: null, project_id: '',
                            building_id: '', has_application: '', planned_date_after: '', planned_date_before: '',
                            created_at_after: '', created_at_before: '' })}
                        resultCount={view === 'list' ? data?.length : undefined}
                        title={t('pages.meetings.filters_title')}
                        actions={<ExportButton resource="MEETING" endpoint="/meetings/" filters={filters} storageKey="meetings"
                            chips={filterChips} search={filters.search} />}
                    >
                        <Grid container spacing={2} alignItems="center">
                                
                                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                    <Controller name="status" control={control} render={({ field }) => (
                                        <FormControl fullWidth size="small">
                                          <InputLabel>{t('forms.status')}</InputLabel>
                                          <Select {...field} value={field.value || ''} label={t('forms.status')}>
                                            <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                                            <MenuItem value="NEW">{t('statuses.meeting.new')}</MenuItem>
                                            <MenuItem value="COMPLETED">{t('statuses.meeting.completed')}</MenuItem>
                                            <MenuItem value="CANCELLED">{t('statuses.meeting.cancelled')}</MenuItem>
                                          </Select>
                                        </FormControl>
                                      )}
                                    />
                                </Grid>
                                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                    <Controller name="state" control={control} render={({ field }) => (
                                        <FormControl fullWidth size="small">
                                          <InputLabel>{t('meeting_filters.state')}</InputLabel>
                                          <Select {...field} value={field.value || ''} label={t('meeting_filters.state')}>
                                            <MenuItem value=""><em>{t('list_filters.any')}</em></MenuItem>
                                            {['planned', 'overdue', 'needs_result'].map((state) => (
                                              <MenuItem key={state} value={state}>{t(`meeting_states.${state}`)}</MenuItem>
                                            ))}
                                          </Select>
                                        </FormControl>
                                      )}
                                    />
                                </Grid>
                                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                    <Controller name="creator_id" control={control} render={({ field }) => (
                                        <FormControl fullWidth size="small">
                                          <InputLabel>{t('meeting_filters.creator')}</InputLabel>
                                          <Select {...field} value={field.value ?? ''} label={t('meeting_filters.creator')}>
                                            <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                                            {creators.map((person) => <MenuItem key={person.key} value={person.key}>{person.name}</MenuItem>)}
                                          </Select>
                                        </FormControl>
                                      )}
                                    />
                                </Grid>
                                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                    <Controller name="has_application" control={control} render={({ field }) => (
                                        <YesNoSelect label={t('meeting_filters.application')} value={field.value} onChange={field.onChange}
                                            yesLabel={t('meeting_filters.with_application')} noLabel={t('meeting_filters.without_application')} />
                                      )}
                                    />
                                </Grid>
                                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                    <Controller name="project_id" control={control} render={({ field }) => (
                                        <FormControl fullWidth size="small">
                                          <InputLabel>{t('finance_tabs.project')}</InputLabel>
                                          <Select {...field} value={field.value ?? ''} label={t('finance_tabs.project')}
                                            onChange={(event) => { field.onChange(event.target.value); setValue('building_id', ''); }}>
                                            <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                                            {(projects ?? []).map((project) => <MenuItem key={project.id} value={project.id}>{project.name}</MenuItem>)}
                                          </Select>
                                        </FormControl>
                                      )}
                                    />
                                </Grid>
                                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                    <Controller name="building_id" control={control} render={({ field }) => (
                                        <FormControl fullWidth size="small">
                                          <InputLabel>{t('list_filters.building')}</InputLabel>
                                          <Select {...field} value={field.value ?? ''} label={t('list_filters.building')}>
                                            <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                                            {buildings.map((building) => <MenuItem key={building.id} value={building.id}>{building.name}</MenuItem>)}
                                          </Select>
                                        </FormControl>
                                      )}
                                    />
                                </Grid>
                                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                    <Controller name="created_at_after" control={control} render={({ field }) => (
                                        <LocalizedDateField label={t('list_filters.created_from')} value={field.value || null}
                                            onChange={(date) => field.onChange(date || '')} />
                                    )} />
                                </Grid>
                                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                    <Controller name="created_at_before" control={control} render={({ field }) => (
                                        <LocalizedDateField label={t('list_filters.created_to')} value={field.value || null}
                                            onChange={(date) => field.onChange(date || '')} />
                                    )} />
                                </Grid>
                                {(
                                    <>
                                        {/* В календаре период задаёт сам месяц */}
                                        {view === 'list' && (
                                        <>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="planned_date_after" control={control} render={({ field }) => (
                                                <LocalizedDateField
                                                    label={t('pages.meetings.plan_from')}
                                                    value={field.value || null}
                                                    onChange={(date) => field.onChange(date || '')}
                                                    size="small"
                                                    fullWidth
                                                />
                                            )} />
                                        </Grid>
                                        <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                                            <Controller name="planned_date_before" control={control} render={({ field }) => (
                                                <LocalizedDateField
                                                    label={t('pages.meetings.plan_to')}
                                                    value={field.value || null}
                                                    onChange={(date) => field.onChange(date || '')}
                                                    size="small"
                                                    fullWidth
                                                />
                                            )} />
                                        </Grid>
                                        </>
                                        )}
                                    </>
                                )}
                            </Grid>
                    </FilterBar>

                    {view === 'calendar' ? (
                        <MeetingCalendarView filters={filters} onOpen={handleMeetingClick} />
                    ) : (
                    <Box sx={{ width: '100%' }}>
                        <ResponsiveDataView
                            tableKey="meetings"
                            data={sortedMeetings}
                            columns={columns}
                            mobileFields={mobileFields}
                            isLoading={isLoading}
                            error={isError ? t('errors.load_meetings_error') : undefined}
                            onRowClick={handleMeetingClick}
                        />
                    </Box>
                    )}
                </Stack>
            </TabPanel>

            <TabPanel value={tabValue} index={1} isMobile={isMobile}>
                <MeetingSummary />
            </TabPanel>

            <MeetingDetailModal
                meeting={selectedMeeting}
                open={!!selectedMeeting}
                onClose={() => setSelectedMeeting(null)}
                onUpdate={() => queryClient.invalidateQueries({ queryKey: ['meetings'] })}
            />
        </Stack>
    );
}

