// src/components/applications/ApplicationsKanban.tsx
//
// Доска заявок на общей доске (KanbanBoard) — так же устроена и доска задач.
//
// * Статус меняется перетаскиванием карточки в другую колонку (и через меню
//   «⋮» — на телефоне перетаскивать неудобно). Смена статуса попадает в
//   журнал заявки на сервере.
// * На карточке — ближайшая задача: «Нет задач» и просроченные красным,
//   «Сегодня» оранжевым. Заявки, о которых забыли, видно сразу.
// * Кружки сверху — фильтр по менеджерам, «Быстрое добавление» вверху
//   колонки «Новая» — имя и телефон.
// * Щелчок по карточке открывает её панелью справа, доска остаётся на месте.
// * У этапа есть обязательные поля: чего не хватает, спрашивает окно
//   (useStageChange), а метка на карточке показывает недозаполненные заявки.
// * Чужая заявка, найденная поиском, — с замком: видно, кто её ведёт.

import { useState } from 'react';
import {
  Alert, Box, Button, Chip, Divider, ListItemIcon, ListItemText, MenuItem, Paper, Skeleton, Snackbar, Stack,
  TextField, Tooltip, Typography,
} from '@mui/material';
import AddIcon from '@mui/icons-material/Add';
import CircleIcon from '@mui/icons-material/Circle';
import LockIcon from '@mui/icons-material/LockOutlined';
import SwapHorizIcon from '@mui/icons-material/SwapHoriz';
import { useMatch, useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { getApplicationStatuses } from '../../api/settings';
import { quickAddApplication, type Application } from '../../api/applications';
import { applicationSourceLabel } from '../../utils/translations';
import { extractApiError } from '../../utils/apiError';
import { getDateLocale } from '../../utils/dateLocale';
import { useAuthStore } from '../../store/authStore';
import { hasPermission } from '../../utils/permissions';
import { useDeadlineLabel } from '../../hooks/useDeadlineLabel';
import KanbanBoard from '../common/KanbanBoard';
import KanbanCard from '../common/KanbanCard';
import { missingFields, useLeadOptions } from '../../hooks/useLeadOptions';
import TransferDialog from './TransferDialog';
import { useStageChange } from './useStageChange';

const CHIP = { height: 20, fontSize: '0.7rem', '& .MuiChip-icon': { fontSize: '0.8rem' } };

interface ApplicationsKanbanProps {
  applications: Application[];
  isLoading?: boolean;
  /** Идёт поиск: пустые колонки прячутся, иначе найденное могло остаться за краем экрана */
  searching?: boolean;
}


function QuickAdd({ onDone }: { onDone: (message: string, severity: 'success' | 'error') => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');

  const mutation = useMutation({
    mutationFn: () => quickAddApplication({ full_name: name.trim(), phone_number: phone.trim() }),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ['applications'] });
      setName('');
      setPhone('');
      setOpen(false);
      onDone(result.duplicate ? t('kanban.quick_duplicate', { id: result.id }) : t('kanban.quick_created', { id: result.id }), 'success');
    },
    onError: (error: unknown) => onDone(extractApiError(error, t('kanban.quick_error')), 'error'),
  });

  if (!open) {
    return (
      <Button fullWidth startIcon={<AddIcon />} onClick={() => setOpen(true)}
        sx={{ border: 1, borderStyle: 'dashed', borderColor: 'divider', mb: 1 }}>
        {t('kanban.quick_add')}
      </Button>
    );
  }
  return (
    <Paper variant="outlined" sx={{ p: 1, mb: 1 }} component="form"
      onSubmit={(event) => { event.preventDefault(); if (name.trim() && phone.trim()) mutation.mutate(); }}>
      <Stack spacing={1}>
        <TextField size="small" autoFocus label={t('kanban.quick_name')} value={name} onChange={(e) => setName(e.target.value)} />
        <TextField size="small" label={t('kanban.quick_phone')} value={phone} onChange={(e) => setPhone(e.target.value)}
          placeholder="+998 90 123 45 67" />
        <Stack direction="row" spacing={1} justifyContent="flex-end">
          <Button onClick={() => setOpen(false)}>{t('common.cancel')}</Button>
          <Button variant="contained" type="submit" disabled={!name.trim() || !phone.trim() || mutation.isPending}>
            {t('common.add')}
          </Button>
        </Stack>
      </Stack>
    </Paper>
  );
}

export default function ApplicationsKanban({ applications, isLoading, searching }: ApplicationsKanbanProps) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const deadlineLabel = useDeadlineLabel();
  const { user } = useAuthStore();
  const canAdd = hasPermission(user, 'ADD', 'APPLICATION');
  const canEdit = hasPermission(user, 'EDIT', 'APPLICATION');
  const openMatch = useMatch('/applications/:applicationId');
  const openId = Number(openMatch?.params.applicationId) || null;

  const [snackbar, setSnackbar] = useState<{ message: string; severity: 'success' | 'error' | 'info' } | null>(null);
  // Перенесённые карточки стоят в новой колонке сразу, не дожидаясь ответа
  const [pendingStatus, setPendingStatus] = useState<Record<number, string>>({});

  const { data: statuses, isLoading: statusesLoading, isError: statusesError } = useQuery({
    queryKey: ['applicationStatuses', true],
    queryFn: () => getApplicationStatuses(true),
  });

  const { label: optionLabel, byId } = useLeadOptions();
  // Чужую заявку без права на всю компанию сервер передать не даст и скажет об этом
  const canAssign = hasPermission(user, 'ASSIGN', 'APPLICATION');
  const [transferring, setTransferring] = useState<Application | null>(null);

  const clearPending = (id: number) => setPendingStatus((current) => {
    const next = { ...current };
    delete next[id];
    return next;
  });

  const { changeStage, dialog: stageDialog } = useStageChange({
    onMove: (id, status) => setPendingStatus((current) => ({ ...current, [id]: status })),
    onDone: (id) => {
      clearPending(id);
      setSnackbar({ message: t('pages.applications.kanban.status_changed'), severity: 'success' });
    },
    onFail: (id, message) => {
      // Карточка возвращается в прежнюю колонку, причина — от сервера
      clearPending(id);
      setSnackbar({ message, severity: 'error' });
    },
  });

  const handleStatusChange = (appId: number, newStatus: string) => {
    const app = applications.find((row) => row.id === appId);
    if (!app) return;
    if (!canEdit || app.is_foreign) {
      setSnackbar({ message: t('kanban.no_edit_rights'), severity: 'error' });
      return;
    }
    changeStage(app, newStatus);
  };

  if (statusesLoading || isLoading) {
    return (
      <Box sx={{ display: 'flex', gap: 2, overflowX: 'auto', py: 2 }}>
        {[1, 2, 3, 4].map((i) => (
          <Paper key={i} sx={{ width: 280, minWidth: 280, p: 2 }}>
            <Skeleton variant="text" width="60%" height={32} />
            <Skeleton variant="rectangular" height={100} sx={{ mt: 2, borderRadius: 1 }} />
            <Skeleton variant="rectangular" height={100} sx={{ mt: 1, borderRadius: 1 }} />
          </Paper>
        ))}
      </Box>
    );
  }
  if (statusesError) return <Alert severity="error">{t('errors.load_statuses_error')}</Alert>;
  if (!statuses || statuses.length === 0) {
    return <Alert severity="info">{t('pages.applications.kanban.no_statuses')}</Alert>;
  }

  const sortedStatuses = [...statuses].sort((a, b) => a.order - b.order);
  const statusByCode = new Map(statuses.map((status) => [status.code, status]));
  const firstColumn = sortedStatuses.find((status) => status.code === 'NEW')?.code ?? sortedStatuses[0].code;
  const columnOf = (app: Application) => pendingStatus[app.id] ?? app.status;
  const shown = searching && applications.length > 0
    ? sortedStatuses.filter((status) => applications.some((app) => columnOf(app) === status.code))
    : sortedStatuses;

  return (
    <>

      <KanbanBoard
        columns={shown.map((status) => ({ key: status.code, title: status.name, color: status.color }))}
        items={applications}
        getId={(app) => app.id}
        getColumn={columnOf}
        draggable={(app) => canEdit && !app.is_foreign}
        onMove={handleStatusChange}
        emptyText={t('pages.applications.kanban.no_applications')}
        columnTop={(key) => (key === firstColumn && canAdd
          ? <QuickAdd onDone={(message, severity) => setSnackbar({ message, severity })} />
          : null)}
        renderCard={(app) => {
          const isFinal = Boolean(statusByCode.get(columnOf(app))?.is_final);
          const label = app.open_tasks_count && app.next_task_deadline
            ? deadlineLabel(app.next_task_deadline)
            : isFinal || app.is_foreign ? null : { text: t('kanban.no_tasks'), tone: 'error' as const };
          const created = new Date(app.created_at).toLocaleString(getDateLocale(i18n.language), {
            day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit',
          });
          // Заявка попала на этап по событию (клиент пришёл), а данных ещё нет
          const missing = app.is_foreign ? [] : missingFields(
            statusByCode.get(columnOf(app))?.required_fields, app, app.created_by_id);
          const quality = app.lead_quality ? byId.get(app.lead_quality) : undefined;
          return (
            <KanbanCard
              title={app.client || t('common.no_client')}
              subtitle={`#${app.id} · ${created}`}
              chips={(
                <>
                  {app.is_foreign && (
                    <Chip icon={<LockIcon />} label={t('foreign.chip')} size="small" sx={CHIP} />
                  )}
                  <Chip label={applicationSourceLabel(app)} size="small" variant="outlined" sx={CHIP} />
                  {app.client_type && (
                    <Chip label={optionLabel(app.client_type)} size="small" variant="outlined" sx={CHIP}
                      title={t('lead_fields.client_type')} />
                  )}
                  {quality && (
                    <Chip label={optionLabel(quality.id)} size="small" variant="outlined" sx={CHIP}
                      color={quality.is_qualified ? 'success' : 'default'} title={t('lead_fields.lead_quality')} />
                  )}
                  {missing.length > 0 && (
                    <Tooltip title={missing.map((key) => t(`lead_fields.${key}`)).join(', ')}>
                      <Chip label={t('lead_fields.missing_count', { count: missing.length })} size="small"
                        color="warning" variant="outlined" sx={CHIP} />
                    </Tooltip>
                  )}
                </>
              )}
              label={label}
              person={{ name: app.created_by, seed: app.created_by_id ?? app.created_by }}
              selected={openId === app.id}
              onOpen={() => (app.is_foreign
                ? setSnackbar({ message: t('foreign.closed', { name: app.created_by }), severity: 'info' })
                : navigate(`/applications/${app.id}`))}
              menuLabel={t('pages.applications.kanban.change_status')}
              menuItems={app.is_foreign ? undefined : (close) => [
                ...(canAssign ? [
                  <MenuItem key="transfer" onClick={() => { close(); setTransferring(app); }}>
                    <ListItemIcon><SwapHorizIcon fontSize="small" /></ListItemIcon>
                    <ListItemText>{t('transfer.action')}</ListItemText>
                  </MenuItem>,
                  <Divider key="divider" />,
                ] : []),
                <Typography key="caption" variant="caption" color="text.secondary" sx={{ px: 2, py: 0.5, display: 'block' }}>
                  {t('pages.applications.kanban.change_status')}
                </Typography>,
                ...statuses.filter((row) => row.code !== app.status && row.is_active).map((row) => (
                  <MenuItem key={row.id} onClick={() => { close(); handleStatusChange(app.id, row.code); }}>
                    <ListItemIcon><CircleIcon sx={{ color: row.color, fontSize: 16 }} /></ListItemIcon>
                    <ListItemText>{row.name}</ListItemText>
                  </MenuItem>
                )),
              ]}
            />
          );
        }}
      />

      {stageDialog}
      {transferring && (
        <TransferDialog
          ids={[transferring.id]} currentId={transferring.created_by_id} onClose={() => setTransferring(null)}
          onDone={() => { setTransferring(null); setSnackbar({ message: t('transfer.done_one'), severity: 'success' }); }}
        />
      )}

      <Snackbar
        open={snackbar !== null}
        autoHideDuration={3500}
        onClose={() => setSnackbar(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'left' }}
      >
        {snackbar ? <Alert severity={snackbar.severity} variant="filled" onClose={() => setSnackbar(null)}>{snackbar.message}</Alert> : undefined}
      </Snackbar>
    </>
  );
}
