import React, { useEffect, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  Button,
  TextField,
  MenuItem,
  Autocomplete,
  Box,
  Alert,
  Stack,
  Typography,
} from '@mui/material';
import { useForm, Controller } from 'react-hook-form';
import type { Task, TaskPayload, TaskUpdatePayload } from '../../api/tasks';
import type { User } from '../../api/users';
import { useMutation, useQueryClient, useQuery } from '@tanstack/react-query';
import { createTask, updateTask } from '../../api/tasks';
import { getUsers } from '../../api/users';
import { getApplications } from '../../api/applications';
import { getClients } from '../../api/clients';
import { DatePicker } from '@mui/x-date-pickers/DatePicker';
import { LocalizationProvider } from '@mui/x-date-pickers/LocalizationProvider';
import { AdapterDateFns } from '@mui/x-date-pickers/AdapterDateFns';
import { getDateFnsLocale } from '../../utils/translations';
import { extractApiError } from '../../utils/apiError';

interface TaskFormDialogProps {
  open: boolean;
  onClose: () => void;
  task?: Task | null;
  /** Новая задача по заявке или клиенту: поля заполнены заранее */
  defaultApplicationId?: number | null;
  defaultClientId?: number | null;
  /**
   * Новая задача из карточки сделки, брони, встречи или платежа: связь
   * задаётся карточкой и в форме не меняется, клиента подставит сервер.
   * `label` — что показать в форме («Сделка A-77»)
   */
  link?: { deal?: number; booking?: number; meeting?: number; payment?: number; label: string } | null;
}

interface TaskFormData {
  title: string;
  description: string;
  assignee_id: number | null;
  deadline: Date | null;
  started_at: Date | null;
  priority: Task['priority'];
  tags: string;
  watcher_ids: number[];
  /** Карточка задачи: заявка и клиент. По заявке клиент подставляется сам */
  application: number | null;
  client: number | null;
}

export const TaskFormDialog: React.FC<TaskFormDialogProps> = ({
  open, onClose, task, defaultApplicationId = null, defaultClientId = null, link = null,
}) => {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [apiError, setApiError] = React.useState<string | null>(null);

  const priorityOptions = useMemo(() => [
    { value: 'LOW' as Task['priority'], label: t('pages.tasks.priority_low') },
    { value: 'NORMAL' as Task['priority'], label: t('pages.tasks.priority_normal') },
    { value: 'HIGH' as Task['priority'], label: t('pages.tasks.priority_high') },
    { value: 'URGENT' as Task['priority'], label: t('pages.tasks.priority_urgent') },
  ], [t]);

  const { data: users = [] } = useQuery<User[]>({
    queryKey: ['users'],
    queryFn: getUsers,
  });
  // Заявки и клиенты для привязки — только пока окно открыто
  const { data: applications = [] } = useQuery({
    queryKey: ['applications', {}],
    queryFn: () => getApplications({}),
    enabled: open,
  });
  const { data: clients = [] } = useQuery({
    queryKey: ['clients'],
    queryFn: () => getClients(),
    enabled: open,
  });

  // Проверяем статус задачи
  // Если задача в работе, завершена или отменена - блокируем большинство полей
  const isEditable = !task || task.status === 'NEW' || task.status === 'BLOCKED';

  const {
    control,
    handleSubmit,
    reset,
    setValue,
    formState: { errors },
  } = useForm<TaskFormData>({
    defaultValues: {
      title: '',
      description: '',
      assignee_id: null,
      deadline: null,
      started_at: null,
      priority: 'NORMAL',
      tags: '',
      watcher_ids: [],
      application: null,
      client: null,
    },
  });

  useEffect(() => {
    if (task) {
      reset({
        title: task.title,
        description: task.description,
        assignee_id: task.assignee?.id || null,
        deadline: task.deadline ? new Date(task.deadline) : null,
        started_at: task.started_at ? new Date(task.started_at) : null,
        priority: task.priority,
        tags: task.tags || '',
        watcher_ids: task.watchers?.map((w) => w.id) || [],
        application: task.application ?? null,
        client: task.client ?? null,
      });
    } else {
      // При создании новой задачи округляем к следующему 5-минутному интервалу + 5 минут
      const now = new Date();
      const minutes = now.getMinutes();
      const roundedMinutes = Math.ceil(minutes / 5) * 5 + 5;
      const defaultStartedAt = new Date(now);
      defaultStartedAt.setMinutes(roundedMinutes);
      defaultStartedAt.setSeconds(0);
      defaultStartedAt.setMilliseconds(0);

      reset({
        title: '',
        description: '',
        assignee_id: null,
        deadline: null,
        started_at: defaultStartedAt,
        priority: 'NORMAL',
        tags: '',
        watcher_ids: [],
        application: defaultApplicationId,
        client: defaultClientId,
      });
    }
    setApiError(null);
  }, [task, reset, open, defaultApplicationId, defaultClientId]);

  const createMutation = useMutation({
    mutationFn: createTask,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['tasks'] });
      queryClient.invalidateQueries({ queryKey: ['task'] });
      onClose();
    },
    onError: (error: unknown) => {
      setApiError(extractErrorMessage(error));
    },
  });

  const updateMutation = useMutation({
    mutationFn: ({ id, payload }: { id: number; payload: TaskUpdatePayload }) => updateTask({ id, payload }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['tasks'] });
      queryClient.invalidateQueries({ queryKey: ['task'] });
      onClose();
    },
    onError: (error: unknown) => {
      setApiError(extractErrorMessage(error));
    },
  });

  const extractErrorMessage = (error: unknown): string =>
    extractApiError(error, t('pages.tasks.task_save_error'));

  const onSubmit = (data: TaskFormData) => {
    setApiError(null);

    // Валидация: дедлайн не может быть раньше времени начала
    if (data.started_at && data.deadline && data.deadline < data.started_at) {
      setApiError(t('pages.tasks.deadline_before_start'));
      return;
    }

    const payload: TaskPayload = {
      title: data.title,
      description: data.description,
      assignee_id: data.assignee_id!,
      deadline: data.deadline!.toISOString(),
      started_at: data.started_at ? data.started_at.toISOString() : undefined,
      priority: data.priority,
      tags: data.tags
        .split(',')
        .map((t) => t.trim())
        .filter((t) => t.length > 0)
        .join(','),
      watcher_ids: data.watcher_ids,
      application: data.application,
      // По заявке клиента подставит сервер; без заявки — тот, что выбран
      client: data.application || link ? null : data.client,
      // Задача из карточки сделки, брони, встречи, платежа — только при создании
      ...(!task && link ? { deal: link.deal ?? null, booking: link.booking ?? null,
        meeting: link.meeting ?? null, payment: link.payment ?? null } : {}),
    };

    if (task) {
      updateMutation.mutate({ id: task.id, payload });
    } else {
      createMutation.mutate(payload);
    }
  };

  const now = new Date();

  return (
    <LocalizationProvider dateAdapter={AdapterDateFns} adapterLocale={getDateFnsLocale()}>
      <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth>
        <DialogTitle>{task ? t('pages.tasks.edit_task') : t('pages.tasks.create_task')}</DialogTitle>
        <DialogContent sx={{ pb: 2 }}>
          <Box component="form" sx={{ mt: 2 }}>
            {apiError && (
              <Alert severity="error" sx={{ mb: 2 }}>
                {apiError}
              </Alert>
            )}

            <Stack spacing={2}>
              {/* Название - полная ширина */}
              <Controller
                name="title"
                control={control}
                rules={{ required: t('validation.title_required') }}
                render={({ field }) => (
                  <TextField
                    {...field}
                    label={t('pages.tasks.task_title')}
                    fullWidth
                    required
                    disabled={!isEditable}
                    error={!!errors.title}
                    helperText={errors.title?.message}
                  />
                )}
              />

              {/* Описание - полная ширина */}
              <Controller
                name="description"
                control={control}
                rules={{ required: t('validation.description_required') }}
                render={({ field }) => (
                  <TextField
                    {...field}
                    label={t('common.description')}
                    fullWidth
                    required
                    multiline
                    rows={4}
                    disabled={!isEditable}
                    error={!!errors.description}
                    helperText={errors.description?.message}
                  />
                )}
              />

              {/* Исполнитель - полная ширина */}
              <Controller
                name="assignee_id"
                control={control}
                rules={{ required: t('validation.assignee_required') }}
                render={({ field: { onChange, value } }) => (
                  <Autocomplete
                    options={users}
                    getOptionLabel={(option) =>
                      `${option.first_name} ${option.last_name}`.trim() || option.username
                    }
                    value={users.find((u) => u.id === value) || null}
                    onChange={(_, newValue) => onChange(newValue?.id || null)}
                    disabled={!isEditable}
                    renderInput={(params) => (
                      <TextField
                        {...params}
                        label={t('pages.tasks.assignee')}
                        required
                        error={!!errors.assignee_id}
                        helperText={errors.assignee_id?.message}
                      />
                    )}
                  />
                )}
              />

              {/* Задача из карточки сделки, брони, встречи: связь задана карточкой */}
              {!task && link && (
                <Alert severity="info" icon={false}>{t('task_link.from_card', { label: link.label })}</Alert>
              )}
              {/* Связи существующей задачи со сделкой, бронью, встречей, платежом */}
              {task && (task.links ?? []).some((item) => !['application', 'client'].includes(item.kind)) && (
                <Typography variant="body2" color="text.secondary">
                  {t('task_link.linked_to')}{' '}
                  {(task.links ?? []).filter((item) => !['application', 'client'].includes(item.kind))
                    .map((item) => `${t(`task_link.${item.kind}`)} ${item.label}`).join(', ')}
                </Typography>
              )}

              {/* К какой заявке и клиенту относится задача: по ней доска заявок
                  показывает «ближайшую задачу», а лента карточки — саму задачу */}
              {!link && (
              <Box sx={{ display: 'flex', gap: 2, flexDirection: { xs: 'column', sm: 'row' } }}>
                <Controller
                  name="application"
                  control={control}
                  render={({ field: { onChange, value } }) => (
                    <Autocomplete
                      sx={{ flex: 1 }}
                      options={applications}
                      getOptionLabel={(option) => `№${option.id} · ${option.client}`}
                      value={applications.find((row) => row.id === value) || null}
                      onChange={(_, row) => {
                        onChange(row?.id ?? null);
                        if (row?.client_id) setValue('client', row.client_id);
                      }}
                      disabled={!isEditable}
                      renderInput={(params) => <TextField {...params} label={t('task_link.application')} />}
                    />
                  )}
                />
                <Controller
                  name="client"
                  control={control}
                  render={({ field: { onChange, value } }) => (
                    <Autocomplete
                      sx={{ flex: 1 }}
                      options={clients}
                      getOptionLabel={(option) => option.full_name}
                      value={clients.find((row) => row.id === value) || null}
                      onChange={(_, row) => {
                        onChange(row?.id ?? null);
                        // Другой клиент — заявка прежнего к задаче больше не относится
                        setValue('application', null);
                      }}
                      disabled={!isEditable}
                      renderInput={(params) => <TextField {...params} label={t('task_link.client')} />}
                    />
                  )}
                />
              </Box>
              )}

              {/* Время начала и дедлайн */}
              <Box sx={{ display: 'flex', gap: 2 }}>
                <Box sx={{ flex: 2 }}>
                  <Controller
                    name="started_at"
                    control={control}
                    render={({ field }) => (
                      <DatePicker
                        label={t('pages.tasks.start_date')}
                        value={field.value}
                        onChange={(newValue) => {
                          if (newValue && field.value) {
                            const updated = new Date(field.value);
                            updated.setFullYear(newValue.getFullYear());
                            updated.setMonth(newValue.getMonth());
                            updated.setDate(newValue.getDate());
                            field.onChange(updated);
                          } else if (newValue) {
                            field.onChange(newValue);
                          }
                        }}
                        minDate={now}
                        disabled={!isEditable}
                        format="dd.MM.yyyy"
                        slotProps={{
                          textField: {
                            fullWidth: true,
                          },
                        }}
                      />
                    )}
                  />
                </Box>
                <Box sx={{ flex: 1 }}>
                  <Controller
                    name="started_at"
                    control={control}
                    render={({ field }) => (
                      <Autocomplete
                        freeSolo
                        options={Array.from({ length: 24 }, (_, i) => i)}
                        getOptionLabel={(option) => String(option).padStart(2, '0')}
                        value={field.value ? field.value.getHours() : null}
                        onChange={(_, newValue) => {
                          if (newValue === null) return;
                          const hours = typeof newValue === 'string' ? parseInt(newValue) : newValue;
                          if (!isNaN(hours) && field.value) {
                            const clamped = Math.min(23, Math.max(0, hours));
                            const updated = new Date(field.value);
                            updated.setHours(clamped);
                            field.onChange(updated);
                          }
                        }}
                        onBlur={(e) => {
                          const target = e.target as HTMLInputElement;
                          const num = parseInt(target.value);
                          if (!isNaN(num) && field.value) {
                            const clamped = Math.min(23, Math.max(0, num));
                            const updated = new Date(field.value);
                            updated.setHours(clamped);
                            field.onChange(updated);
                          }
                        }}
                        disabled={!isEditable}
                        ListboxProps={{
                          style: { maxHeight: '160px' },
                        }}
                        renderInput={(params) => (
                          <TextField
                            {...params}
                            label={t('pages.tasks.hour')}
                            placeholder="--"
                            inputProps={{
                              ...params.inputProps,
                              maxLength: 2,
                              inputMode: 'numeric',
                              pattern: '[0-9]*',
                            }}
                          />
                        )}
                      />
                    )}
                  />
                </Box>
                <Box sx={{ flex: 1 }}>
                  <Controller
                    name="started_at"
                    control={control}
                    render={({ field }) => (
                      <Autocomplete
                        freeSolo
                        options={Array.from({ length: 60 }, (_, i) => i)}
                        getOptionLabel={(option) => String(option).padStart(2, '0')}
                        value={field.value ? field.value.getMinutes() : null}
                        onChange={(_, newValue) => {
                          if (newValue === null) return;
                          const minutes = typeof newValue === 'string' ? parseInt(newValue) : newValue;
                          if (!isNaN(minutes) && field.value) {
                            const clamped = Math.min(59, Math.max(0, minutes));
                            const updated = new Date(field.value);
                            updated.setMinutes(clamped);
                            field.onChange(updated);
                          }
                        }}
                        onBlur={(e) => {
                          const target = e.target as HTMLInputElement;
                          const num = parseInt(target.value);
                          if (!isNaN(num) && field.value) {
                            const clamped = Math.min(59, Math.max(0, num));
                            const updated = new Date(field.value);
                            updated.setMinutes(clamped);
                            field.onChange(updated);
                          }
                        }}
                        disabled={!isEditable}
                        ListboxProps={{
                          style: { maxHeight: '160px' },
                        }}
                        renderInput={(params) => (
                          <TextField
                            {...params}
                            label={t('pages.tasks.minutes')}
                            placeholder="--"
                            inputProps={{
                              ...params.inputProps,
                              maxLength: 2,
                              inputMode: 'numeric',
                              pattern: '[0-9]*',
                            }}
                          />
                        )}
                      />
                    )}
                  />
                </Box>
              </Box>

              <Box sx={{ display: 'flex', gap: 2 }}>
                <Box sx={{ flex: 2 }}>
                  <Controller
                    name="deadline"
                    control={control}
                    rules={{ required: t('validation.deadline_required') }}
                    render={({ field }) => (
                      <DatePicker
                        label={t('pages.tasks.deadline_date')}
                        value={field.value}
                        onChange={(newValue) => {
                          if (newValue && field.value) {
                            const updated = new Date(field.value);
                            updated.setFullYear(newValue.getFullYear());
                            updated.setMonth(newValue.getMonth());
                            updated.setDate(newValue.getDate());
                            field.onChange(updated);
                          } else if (newValue) {
                            field.onChange(newValue);
                          }
                        }}
                        minDate={now}
                        format="dd.MM.yyyy"
                        slotProps={{
                          textField: {
                            fullWidth: true,
                            required: true,
                            error: !!errors.deadline,
                            helperText: errors.deadline?.message,
                          },
                        }}
                      />
                    )}
                  />
                </Box>
                <Box sx={{ flex: 1 }}>
                  <Controller
                    name="deadline"
                    control={control}
                    rules={{ required: t('validation.deadline_required') }}
                    render={({ field }) => (
                      <Autocomplete
                        freeSolo
                        options={Array.from({ length: 24 }, (_, i) => i)}
                        getOptionLabel={(option) => String(option).padStart(2, '0')}
                        value={field.value ? field.value.getHours() : null}
                        onChange={(_, newValue) => {
                          if (newValue === null) return;
                          const hours = typeof newValue === 'string' ? parseInt(newValue) : newValue;
                          if (!isNaN(hours) && field.value) {
                            const clamped = Math.min(23, Math.max(0, hours));
                            const updated = new Date(field.value);
                            updated.setHours(clamped);
                            field.onChange(updated);
                          }
                        }}
                        onBlur={(e) => {
                          const target = e.target as HTMLInputElement;
                          const num = parseInt(target.value);
                          if (!isNaN(num) && field.value) {
                            const clamped = Math.min(23, Math.max(0, num));
                            const updated = new Date(field.value);
                            updated.setHours(clamped);
                            field.onChange(updated);
                          }
                        }}
                        ListboxProps={{
                          style: { maxHeight: '160px' },
                        }}
                        renderInput={(params) => (
                          <TextField
                            {...params}
                            label={t('pages.tasks.hour')}
                            placeholder="--"
                            required
                            inputProps={{
                              ...params.inputProps,
                              maxLength: 2,
                              inputMode: 'numeric',
                              pattern: '[0-9]*',
                            }}
                          />
                        )}
                      />
                    )}
                  />
                </Box>
                <Box sx={{ flex: 1 }}>
                  <Controller
                    name="deadline"
                    control={control}
                    rules={{ required: t('validation.deadline_required') }}
                    render={({ field }) => (
                      <Autocomplete
                        freeSolo
                        options={Array.from({ length: 60 }, (_, i) => i)}
                        getOptionLabel={(option) => String(option).padStart(2, '0')}
                        value={field.value ? field.value.getMinutes() : null}
                        onChange={(_, newValue) => {
                          if (newValue === null) return;
                          const minutes = typeof newValue === 'string' ? parseInt(newValue) : newValue;
                          if (!isNaN(minutes) && field.value) {
                            const clamped = Math.min(59, Math.max(0, minutes));
                            const updated = new Date(field.value);
                            updated.setMinutes(clamped);
                            field.onChange(updated);
                          }
                        }}
                        onBlur={(e) => {
                          const target = e.target as HTMLInputElement;
                          const num = parseInt(target.value);
                          if (!isNaN(num) && field.value) {
                            const clamped = Math.min(59, Math.max(0, num));
                            const updated = new Date(field.value);
                            updated.setMinutes(clamped);
                            field.onChange(updated);
                          }
                        }}
                        ListboxProps={{
                          style: { maxHeight: '160px' },
                        }}
                        renderInput={(params) => (
                          <TextField
                            {...params}
                            label={t('pages.tasks.minutes')}
                            placeholder="--"
                            required
                            inputProps={{
                              ...params.inputProps,
                              maxLength: 2,
                              inputMode: 'numeric',
                              pattern: '[0-9]*',
                            }}
                          />
                        )}
                      />
                    )}
                  />
                </Box>
              </Box>

              {/* Приоритет + Теги в одной строке */}
              <Box sx={{ display: 'flex', gap: 2 }}>
                <Controller
                  name="priority"
                  control={control}
                  render={({ field }) => (
                    <TextField {...field} select label={t('pages.tasks.priority')} fullWidth disabled={!isEditable}>
                      {priorityOptions.map((option) => (
                        <MenuItem key={option.value} value={option.value}>
                          {option.label}
                        </MenuItem>
                      ))}
                    </TextField>
                  )}
                />

                <Controller
                  name="tags"
                  control={control}
                  render={({ field }) => (
                    <TextField
                      {...field}
                      label={t('pages.tasks.tags')}
                      fullWidth
                      placeholder={t('pages.tasks.tags_placeholder')}
                      helperText={t('pages.tasks.tags_help')}
                    />
                  )}
                />
              </Box>

              {/* Наблюдатели - полная ширина */}
              <Controller
                name="watcher_ids"
                control={control}
                render={({ field: { onChange, value } }) => (
                  <Autocomplete
                    multiple
                    options={users}
                    getOptionLabel={(option) =>
                      `${option.first_name} ${option.last_name}`.trim() || option.username
                    }
                    value={users.filter((u) => value.includes(u.id))}
                    onChange={(_, newValue) => onChange(newValue.map((u) => u.id))}
                    renderInput={(params) => (
                      <TextField {...params} label={t('pages.tasks.watchers')} placeholder={t('pages.tasks.select_watchers')} />
                    )}
                  />
                )}
              />
            </Stack>
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>{t('common.cancel')}</Button>
          <Button
            onClick={handleSubmit(onSubmit)}
            variant="contained"
            disabled={createMutation.isPending || updateMutation.isPending}
          >
            {task ? t('common.save') : t('common.create')}
          </Button>
        </DialogActions>
      </Dialog>
    </LocalizationProvider>
  );
};
