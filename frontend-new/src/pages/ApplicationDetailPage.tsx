import { useState, useEffect } from 'react';
import { useParams, useNavigate, Link as RouterLink } from 'react-router-dom';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { getApplicationById, updateApplication, deleteApplication, restoreApplication } from '../api/applications';
import { getApplicationStatuses } from '../api/settings';
import type { ApplicationPayload } from '../api/applications';
import {
    Typography, CircularProgress, Alert, Paper, Grid, Box, Tabs, Tab, Button,
    Dialog, DialogTitle, DialogContent, DialogActions, TextField, Chip, Link as MuiLink,
    Stack, FormControl, InputLabel, Select, MenuItem, Card, CardHeader, CardContent, Avatar,
    Menu, ListItemIcon, ListItemText
} from '@mui/material';
import type { GridColDef } from '@mui/x-data-grid'; // <-- Импорт GridColDef
import LocalizedDataGrid from '../components/common/LocalizedDataGrid';
import { Timeline, TimelineItem, TimelineSeparator, TimelineConnector, TimelineContent, TimelineDot, timelineOppositeContentClasses } from '@mui/lab';
import { Controller, useForm } from 'react-hook-form';
import DeleteIcon from '@mui/icons-material/Delete';
import RestoreIcon from '@mui/icons-material/Restore';
import AssignmentIcon from '@mui/icons-material/Assignment';
import InterestsIcon from '@mui/icons-material/Interests';
import NotesIcon from '@mui/icons-material/Notes';
import SourceIcon from '@mui/icons-material/Campaign';
import ArrowDropDownIcon from '@mui/icons-material/ArrowDropDown';
import CircleIcon from '@mui/icons-material/Circle';
import HumanizedLog from '../components/logs/HumanizedLog'; // <-- Импорт HumanizedLog
import SourceFields from '../components/applications/SourceFields';
import MeetingForm from '../components/meetings/MeetingForm'; // <-- Импорт MeetingForm
import type { Meeting } from '../api/meetings'; // <-- Импорт типа Meeting
import { useAuthStore } from '../store/authStore';
import { getMaxScope, hasPermission } from '../utils/permissions';
import CardFeed from '../components/feed/CardFeed';
import CreateBookingDialog from '../components/deals/CreateBookingDialog';
import LeadFields from '../components/applications/LeadFields';
import TransferDialog from '../components/applications/TransferDialog';
import { useStageChange } from '../components/applications/useStageChange';
import { LEAD_FIELDS, type LeadValues } from '../api/leadOptions';
import { extractApiError } from '../utils/apiError';
import AssignmentIndIcon from '@mui/icons-material/AssignmentInd';
import BookmarkAddIcon from '@mui/icons-material/BookmarkAdd';

// Вспомогательный компонент для панели вкладок
interface TabPanelProps {
  children?: React.ReactNode;
  index: number;
  value: number;
}

function TabPanel(props: TabPanelProps) {
  const { children, value, index, ...other } = props;
  return (
    <div role="tabpanel" hidden={value !== index} {...other}>
      {value === index && <Box sx={{ py: 2 }}>{children}</Box>}
    </div>
  );
}


export default function ApplicationDetailPage() {
  const { applicationId } = useParams<{ applicationId: string }>();
  const navigate = useNavigate();
  const { t, i18n } = useTranslation();
  const [tabValue, setTabValue] = useState(0);
  const [isDeleteDialogOpen, setIsDeleteDialogOpen] = useState(false);
  const [isMeetingModalOpen, setIsMeetingModalOpen] = useState(false); // <-- Состояние для модального окна встречи
  const [isTransferOpen, setTransferOpen] = useState(false);
  const [leadValues, setLeadValues] = useState<LeadValues>({});
  const [stageError, setStageError] = useState<string | null>(null);
  const [statusMenuAnchor, setStatusMenuAnchor] = useState<null | HTMLElement>(null);
  const { user } = useAuthStore();
  const canDelete = hasPermission(user, 'DELETE', 'APPLICATION');
  const canEdit = hasPermission(user, 'EDIT', 'APPLICATION');
  const canBook = hasPermission(user, 'ADD', 'BOOKING');
  const canAssign = hasPermission(user, 'ASSIGN', 'APPLICATION');
  const [isBookingOpen, setBookingOpen] = useState(false);

  const getDateLocale = () => {
    const localeMap: Record<string, string> = { ru: 'ru-RU', en: 'en-US', uz: 'uz-UZ' };
    return localeMap[i18n.language] || 'ru-RU';
  };

  // Колонки для таблицы встреч
  const meetingColumns: GridColDef<Meeting>[] = [
      { field: 'id', headerName: 'ID', width: 80 },
      { field: 'status', headerName: t('common.status'), width: 150 },
      { field: 'planned_date', headerName: t('pages.meetings.planned_date'), type: 'dateTime', width: 180, valueGetter: (value) => value ? new Date(value) : null },
      { field: 'executor', headerName: t('pages.meetings.executor'), width: 150 },
  ];
  const queryClient = useQueryClient();

  const { data: app, isLoading, isError } = useQuery({
    queryKey: ['application', applicationId],
    queryFn: () => getApplicationById(Number(applicationId)),
    enabled: !!applicationId,
  });

  // Загружаем статусы заявок
  const { data: applicationStatuses } = useQuery({
    queryKey: ['applicationStatuses', true],
    queryFn: () => getApplicationStatuses(true),
  });

  const { register, handleSubmit, control, reset, watch, setValue } = useForm<ApplicationPayload>();

  useEffect(() => {
    if (app) {
      reset({
        source: app.source as ApplicationPayload['source'],
        lead_source: app.lead_source,
        interested_property_type: app.interested_property_type,
        min_area: app.min_area ? Number(app.min_area) : null,
        max_area: app.max_area ? Number(app.max_area) : null,
        min_floor: app.min_floor,
        max_floor: app.max_floor,
        notes: app.notes,
      });
      setLeadValues(Object.fromEntries(LEAD_FIELDS.map((field) => [field, app[field] ?? null])));
    }
  }, [app, reset]);

  const updateMutation = useMutation({
    mutationFn: updateApplication,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['application', applicationId] });
      // Доска и лента за панелью должны сразу показать новый статус
      queryClient.invalidateQueries({ queryKey: ['applications'] });
      queryClient.invalidateQueries({ queryKey: ['feed', 'application', Number(applicationId)] });
    },
  });

  // Этап меняется тем же окном, что и на доске: спросит недостающие поля
  const { changeStage, dialog: stageDialog } = useStageChange({
    onMove: () => setStageError(null),
    onFail: (_, message) => setStageError(message),
  });

  // Удаление мягкое, поэтому рядом с ним живёт и возврат заявки в работу
  const restoreMutation = useMutation({
    mutationFn: restoreApplication,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['application', applicationId] });
      queryClient.invalidateQueries({ queryKey: ['applications'] });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: deleteApplication,
    onSuccess: () => {
      setIsDeleteDialogOpen(false);
      queryClient.invalidateQueries({ queryKey: ['applications'] });
      navigate('/applications');
    },
  });

  const handleStatusChange = (newStatus: string) => {
    // Варианты, выбранные в форме, но ещё не сохранённые, уходят вместе с этапом
    if (app) changeStage(app, newStatus, Object.fromEntries(
      LEAD_FIELDS.filter((field) => (leadValues[field] ?? null) !== (app[field] ?? null))
        .map((field) => [field, leadValues[field] ?? null])));
    setStatusMenuAnchor(null);
  };

  // Текущий статус и доступные для перехода
  const currentStatus = applicationStatuses?.find(s => s.code === app?.status);
  const availableStatuses = applicationStatuses?.filter(s => s.code !== app?.status && s.is_active) || [];

  // Сохранить новую заявку — значит взять её в работу; на остальных этапах
  // правка данных этап не меняет
  const takesToWork = app?.status === 'NEW' && Boolean(app.created_by_id);

  const onFormSubmit = (data: ApplicationPayload) => {
    if (!applicationId) return;
    const payload: ApplicationPayload = { ...data, ...leadValues, ...(takesToWork ? { status: 'IN_PROGRESS' } : {}) };
    updateMutation.mutate({ id: Number(applicationId), payload });
  };

  if (isLoading) return <CircularProgress />;
  if (isError || !app) return <Alert severity="error">{t('errors.load_application')}</Alert>;

  // Раньше форма запиралась на всех этапах, кроме первых двух: у заявки
  // «Думают» нельзя было поправить даже комментарий
  const isEditable = canEdit && !app.is_deleted;
  const isFinal = Boolean(currentStatus?.is_final);
  const missing = app.missing_fields ?? [];
  const utmLabels = (['utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term'] as const)
    .filter((name) => app[name]);

  return (
    <Stack spacing={2}>
      <Paper sx={{ p: 2 }}>
        <Stack direction="row" spacing={2} alignItems="center" flexWrap="wrap" useFlexGap>
            <Avatar sx={{ width: 48, height: 48 }} variant="rounded">
                <AssignmentIcon />
            </Avatar>
            <Box>
                <Typography variant="h5" gutterBottom>
                    {t('pages.applications.application_number', { number: app.id })}
                    {' '}
                    <Chip 
                      label={currentStatus?.name || t(`statuses.application.${app.status}`)} 
                      sx={{ 
                        backgroundColor: currentStatus?.color || 'primary.main',
                        color: 'white',
                        cursor: 'pointer'
                      }}
                      size="small"
                      onClick={(e) => isEditable && setStatusMenuAnchor(e.currentTarget)}
                      onDelete={(e) => isEditable && setStatusMenuAnchor(e.currentTarget)}
                      deleteIcon={<ArrowDropDownIcon sx={{ color: 'white !important' }} />}
                    />
                    <Menu
                      anchorEl={statusMenuAnchor}
                      open={Boolean(statusMenuAnchor)}
                      onClose={() => setStatusMenuAnchor(null)}
                    >
                      <Typography variant="caption" color="text.secondary" sx={{ px: 2, py: 0.5, display: 'block' }}>
                        {t('pages.applications.kanban.change_status')}
                      </Typography>
                      {availableStatuses.map((status) => (
                        <MenuItem key={status.id} onClick={() => handleStatusChange(status.code)}>
                          <ListItemIcon>
                            <CircleIcon sx={{ color: status.color, fontSize: 16 }} />
                          </ListItemIcon>
                          <ListItemText>{status.name}</ListItemText>
                        </MenuItem>
                      ))}
                    </Menu>
                </Typography>
                <Typography color="text.secondary">
                    {t('pages.applications.client')}: <MuiLink component={RouterLink} to={`/clients/${app.client.id}`}>{app.client.full_name}</MuiLink>
                </Typography>
                <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
                    <Typography color="text.secondary">
                        {t('lead_fields.responsible')}: {app.created_by_id ? app.created_by : t('lead_fields.nobody')}
                    </Typography>
                    {canAssign && !app.is_deleted && (
                      <Button size="small" onClick={() => setTransferOpen(true)}>
                        {app.created_by_id ? t('transfer.action') : t('transfer.assign')}
                      </Button>
                    )}
                </Stack>
            </Box>
            <Box sx={{ flexGrow: 1 }} />
            <Stack direction="row" spacing={1}>
                {/* Бронь прямо из заявки: клиент и заявка уже известны */}
                {canBook && isEditable && !isFinal && (
                  <Button variant="contained" startIcon={<BookmarkAddIcon />} onClick={() => setBookingOpen(true)}>
                    {t('booking_dialog.open')}
                  </Button>
                )}
                {app.is_deleted ? (
                  <Button
                    variant="contained"
                    startIcon={<RestoreIcon />}
                    onClick={() => restoreMutation.mutate(Number(applicationId))}
                    disabled={restoreMutation.isPending}
                  >
                    {t('common.restore')}
                  </Button>
                ) : canDelete && (
                  <Button variant="outlined" color="error" startIcon={<DeleteIcon />} onClick={() => setIsDeleteDialogOpen(true)}>
                      {t('common.delete')}
                  </Button>
                )}
            </Stack>
        </Stack>
      </Paper>

      {app.is_deleted && (
        <Alert severity="warning" sx={{ mb: 2 }}>{t('pages.applications.deleted_banner')}</Alert>
      )}
      {stageError && <Alert severity="error" onClose={() => setStageError(null)}>{stageError}</Alert>}
      {updateMutation.isError && (
        <Alert severity="error" onClose={() => updateMutation.reset()}>
          {extractApiError(updateMutation.error, t('errors.update_error'))}
        </Alert>
      )}
      {/* На этап заявка могла попасть сама (клиент пришёл), а данных ещё нет */}
      {missing.length > 0 && !app.is_deleted && (
        <Alert severity="warning">
          {t('lead_fields.missing_banner', { fields: missing.map((key) => t(`lead_fields.${key}`)).join(', ') })}
        </Alert>
      )}

      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: 'minmax(0, 1fr) minmax(0, 1fr)' }, alignItems: 'start' }}>
      <Box>
      <Box>
        <Tabs value={tabValue} onChange={(_, newValue) => setTabValue(newValue)} sx={{ borderBottom: 1, borderColor: 'divider' }}>
          <Tab label={t('pages.applications.details_tab')} />
          <Tab label={`${t('pages.applications.meetings_tab')} (${app.meetings?.length || 0})`} />
          <Tab label={`${t('pages.applications.logs_tab')} (${app.logs_total ?? app.logs.length})`} />
        </Tabs>
      </Box>

        <TabPanel value={tabValue} index={0}>
            <form onSubmit={handleSubmit(onFormSubmit)}>
                <Stack spacing={3}>
                    <Card variant="outlined">
                        <CardHeader avatar={<SourceIcon />} title={t('pages.lead_sources.card_title')} />
                        <CardContent>
                            <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', sm: 'repeat(3, 1fr)' } }}>
                              <SourceFields
                                disabled={!isEditable}
                                currentName={app.lead_source_name}
                                value={{
                                  source: watch('source') ?? (app.source as NonNullable<ApplicationPayload['source']>),
                                  lead_source: watch('lead_source') ?? null,
                                }}
                                onChange={(value) => {
                                  setValue('source', value.source);
                                  setValue('lead_source', value.lead_source);
                                }}
                              />
                              <TextField label={t('pages.lead_sources.campaign')} fullWidth disabled value={app.campaign || ''} />
                            </Box>
                            {utmLabels.length > 0 && (
                              <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, mt: 2 }}>
                                {utmLabels.map((name) => (
                                  <Chip key={name} size="small" variant="outlined" label={`${name}: ${app[name]}`} />
                                ))}
                              </Box>
                            )}
                        </CardContent>
                    </Card>
                    <Card variant="outlined">
                        <CardHeader avatar={<AssignmentIndIcon />} title={t('lead_fields.title')} />
                        <CardContent>
                            <LeadFields fields={LEAD_FIELDS} values={leadValues} missing={missing} disabled={!isEditable}
                              onChange={(field, value) => setLeadValues((current) => ({ ...current, [field]: value }))} />
                        </CardContent>
                    </Card>
                    <Card variant="outlined">
                        <CardHeader avatar={<InterestsIcon />} title={t('pages.applications.client_interests')} />
                        <CardContent>
                            <Grid container spacing={2}>
                              <Grid size={{ xs: 12, sm: 6 }}>
                                <Controller
                                  name="interested_property_type"
                                  control={control}
                                  defaultValue=""
                                  render={({ field }) => (
                                    <FormControl fullWidth disabled={!isEditable}>
                                      <InputLabel>{t('pages.applications.property_type')}</InputLabel>
                                      <Select {...field} label={t('pages.applications.property_type')}>
                                        <MenuItem value="APARTMENT">{t('pages.applications.property_types.apartment')}</MenuItem>
                                        <MenuItem value="COMMERCIAL">{t('pages.applications.property_types.commercial')}</MenuItem>
                                        <MenuItem value="PARKING">{t('pages.applications.property_types.parking')}</MenuItem>
                                        <MenuItem value="STORAGE">{t('pages.applications.property_types.storage')}</MenuItem>
                                        <MenuItem value="COTTAGE">{t('pages.applications.property_types.cottage')}</MenuItem>
                                      </Select>
                                    </FormControl>
                                  )}
                                />
                              </Grid>
                              <Grid size={{ xs: 12, sm: 6 }}>
                                <TextField label={t('pages.applications.rejection_reason')} fullWidth disabled value={app.rejection_reason?.name || ''} />
                              </Grid>
                              <Grid size={{ xs: 12, sm: 3 }}><TextField label={t('pages.applications.min_area')} type="number" fullWidth disabled={!isEditable} {...register('min_area')} /></Grid>
                              <Grid size={{ xs: 12, sm: 3 }}><TextField label={t('pages.applications.max_area')} type="number" fullWidth disabled={!isEditable} {...register('max_area')} /></Grid>
                              <Grid size={{ xs: 12, sm: 3 }}><TextField label={t('pages.applications.min_floor')} type="number" fullWidth disabled={!isEditable} {...register('min_floor')} /></Grid>
                              <Grid size={{ xs: 12, sm: 3 }}><TextField label={t('pages.applications.max_floor')} type="number" fullWidth disabled={!isEditable} {...register('max_floor')} /></Grid>
                            </Grid>
                        </CardContent>
                    </Card>
                    <Card variant="outlined">
                        <CardHeader avatar={<NotesIcon />} title={t('pages.applications.notes')} />
                        <CardContent>
                            <TextField fullWidth multiline rows={4} disabled={!isEditable} {...register('notes')} />
                        </CardContent>
                    </Card>

                    {isEditable && (
                      <Box>
                          <Button type="submit" variant="contained" disabled={updateMutation.isPending}>
                            {updateMutation.isPending ? t('common.saving')
                              : takesToWork ? t('pages.applications.save_and_process') : t('common.save')}
                          </Button>
                      </Box>
                    )}
                </Stack>
            </form>
        </TabPanel>

        <TabPanel value={tabValue} index={1}>
            <Button variant="contained" sx={{ mb: 2 }} onClick={() => setIsMeetingModalOpen(true)}>
                {t('pages.applications.schedule_meeting')}
            </Button>
            <Box sx={{ height: 400, width: '100%' }}>
              <LocalizedDataGrid
                rows={app.meetings || []}
                columns={meetingColumns}
                disableRowSelectionOnClick
              />
            </Box>
        </TabPanel>

      <TabPanel value={tabValue} index={2}>
        <Timeline sx={{ [`& .${timelineOppositeContentClasses.root}`]: { flex: 0.2 } }}>
          {app.logs.map((log) => (
            <TimelineItem key={log.id}>
              <TimelineSeparator><TimelineDot color="grey" /><TimelineConnector /></TimelineSeparator>
              <TimelineContent sx={{ py: '12px', px: 2 }}>
                <Typography variant="body2" color="text.secondary">{new Date(log.created_at).toLocaleString(getDateLocale())}</Typography>
                <Typography component="span" fontWeight="bold">{log.user || t('common.system')}</Typography>
                <HumanizedLog log={log} />
              </TimelineContent>
            </TimelineItem>
          ))}
        </Timeline>
      </TabPanel>

      </Box>

      {/* Лента: звонки, задачи, заметки и журнал по времени; заметку и задачу — прямо отсюда */}
      <Box sx={{ position: { md: 'sticky' }, top: { md: 56 } }}>
        <CardFeed target={{ kind: 'application', id: app.id }} canWrite={canEdit && !app.is_deleted} />
      </Box>
      </Box>

      <CreateBookingDialog
        open={isBookingOpen}
        onClose={() => setBookingOpen(false)}
        clientId={app.client.id}
        clientName={app.client.full_name}
        applicationId={app.id}
      />

      {stageDialog}
      {isTransferOpen && (
        <TransferDialog
          ids={[app.id]} currentId={app.created_by_id} onClose={() => setTransferOpen(false)}
          onDone={() => {
            setTransferOpen(false);
            // Отдав свою заявку, менеджер её больше не видит — карточку закрываем
            if (getMaxScope(user, 'VIEW', 'APPLICATION') === 'OWN') navigate('/applications');
          }}
        />
      )}

      <Dialog open={isDeleteDialogOpen} onClose={() => setIsDeleteDialogOpen(false)}>
        <DialogTitle>{t('common.confirm_delete')}</DialogTitle>
        <DialogContent>
          <Typography>{t('pages.applications.delete_confirmation', { number: app.id })}</Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setIsDeleteDialogOpen(false)}>{t('common.cancel')}</Button>
          <Button onClick={() => deleteMutation.mutate(Number(applicationId))} color="error" disabled={deleteMutation.isPending}>
            {deleteMutation.isPending ? t('common.deleting') : t('common.delete')}
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog open={isMeetingModalOpen} onClose={() => setIsMeetingModalOpen(false)} maxWidth="sm" fullWidth>
          <DialogTitle>{t('pages.applications.new_meeting_for', { number: app.id })}</DialogTitle>
          <DialogContent>
              {app && (
                  <MeetingForm
                      clientId={app.client.id}
                      applicationId={app.id}
                      onSuccess={() => {
                          setIsMeetingModalOpen(false);
                          queryClient.invalidateQueries({ queryKey: ['application', applicationId] });
                          // Встреча сама переводит заявку на «Назначение встречи»
                          for (const key of ['applications', 'feed']) queryClient.invalidateQueries({ queryKey: [key] });
                      }}
                  />
              )}
          </DialogContent>
      </Dialog>

    </Stack>
  );
}