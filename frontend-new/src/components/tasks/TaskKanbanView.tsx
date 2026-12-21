// src/components/tasks/TaskKanbanView.tsx
//
// Доска задач — на той же общей доске, что и заявки, и работает так же:
// перетаскивание между колонками, срок на карточке («Просрочена» красным,
// «Сегодня» оранжевым), кружки исполнителей сверху, «Быстрое добавление»
// в колонке «Новая», щелчок — задача панелью справа.
//
// Переезд карточки — это действие над задачей, а не просто смена поля:
// «В работу» — «Начать», «Завершена» — «Завершить», «Отменена» — отмена с
// причиной, из «Отменена» обратно — возврат с новым сроком. Остальные
// переходы сервер проверяет по тем же правам, что и в карточке задачи; при
// отказе карточка возвращается на место и показывается причина.

import { useMemo, useState } from 'react';
import {
  Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle,
  ListItemIcon, ListItemText, MenuItem, Paper, Snackbar, Stack, TextField, Typography,
} from '@mui/material';
import AddIcon from '@mui/icons-material/Add';
import CircleIcon from '@mui/icons-material/Circle';
import { useMatch, useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  cancelTask, completeTask, createTask, startTask, updateTask, type KanbanColumn, type TaskListItem,
} from '../../api/tasks';
import { getUsers } from '../../api/users';
import { translateTaskStatus } from '../../utils/translations';
import { extractApiError } from '../../utils/apiError';
import { getDateLocale } from '../../utils/dateLocale';
import { useAuthStore } from '../../store/authStore';
import { hasPermission } from '../../utils/permissions';
import { useDeadlineLabel } from '../../hooks/useDeadlineLabel';
import KanbanBoard from '../common/KanbanBoard';
import KanbanCard from '../common/KanbanCard';
import { ReopenTaskDialog } from './ReopenTaskDialog';

interface TaskKanbanViewProps {
  columns: KanbanColumn[];
  loading: boolean;
  onRefresh: () => void;
}

// Порядок и цвета колонок: от новой к закрытым
const STATUS_ORDER = ['NEW', 'IN_PROGRESS', 'REVIEW', 'BLOCKED', 'COMPLETED', 'CANCELLED'];
const STATUS_COLORS: Record<string, string> = {
  NEW: '#2196f3', IN_PROGRESS: '#D4A017', REVIEW: '#7e57c2', BLOCKED: '#ff7043',
  COMPLETED: '#4caf50', CANCELLED: '#9e9e9e',
};
const PRIORITY_COLORS: Record<string, string> = { HIGH: '#ff9800', URGENT: '#f44336' };
const CLOSED = ['COMPLETED', 'CANCELLED'];


/** Завтра в 10:00 — срок задачи из быстрого добавления */
const tomorrowAtTen = () => {
  const date = new Date();
  date.setDate(date.getDate() + 1);
  date.setHours(10, 0, 0, 0);
  return date;
};

function QuickAdd({ onDone }: { onDone: (message: string, severity: 'success' | 'error') => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { user } = useAuthStore();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState('');
  const { data: users } = useQuery({ queryKey: ['users'], queryFn: getUsers, enabled: open });
  const me = users?.find((row) => row.username === user?.user_username);

  const mutation = useMutation({
    mutationFn: () => createTask({
      title: title.trim().slice(0, 255),
      description: title.trim(),
      assignee_id: me!.id,
      deadline: tomorrowAtTen().toISOString(),
    }),
    onSuccess: (task) => {
      queryClient.invalidateQueries({ queryKey: ['tasks'] });
      setTitle('');
      setOpen(false);
      onDone(t('kanban.task_created', { id: task.id }), 'success');
    },
    onError: (error: unknown) => onDone(extractApiError(error, t('feed.save_error')), 'error'),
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
      onSubmit={(event) => { event.preventDefault(); if (title.trim() && me) mutation.mutate(); }}>
      <Stack spacing={1}>
        <TextField size="small" autoFocus multiline minRows={2} label={t('kanban.quick_task')} value={title}
          onChange={(e) => setTitle(e.target.value)} helperText={t('kanban.quick_task_hint')} />
        <Stack direction="row" spacing={1} justifyContent="flex-end">
          <Button onClick={() => setOpen(false)}>{t('common.cancel')}</Button>
          <Button variant="contained" type="submit" disabled={!title.trim() || !me || mutation.isPending}>
            {t('common.add')}
          </Button>
        </Stack>
      </Stack>
    </Paper>
  );
}

export default function TaskKanbanView({ columns, loading }: TaskKanbanViewProps) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const deadlineLabel = useDeadlineLabel();
  const { user } = useAuthStore();
  const canAdd = hasPermission(user, 'ADD', 'TASK');
  const openMatch = useMatch('/tasks/:id');
  const openId = Number(openMatch?.params.id) || null;

  const [snackbar, setSnackbar] = useState<{ message: string; severity: 'success' | 'error' } | null>(null);
  const [pendingStatus, setPendingStatus] = useState<Record<number, string>>({});
  const [cancelTarget, setCancelTarget] = useState<TaskListItem | null>(null);
  const [cancelReason, setCancelReason] = useState('');
  const [reopenTarget, setReopenTarget] = useState<number | null>(null);

  const tasks = useMemo(() => columns.flatMap((column) => column.tasks), [columns]);

  const clearPending = (id: number) => setPendingStatus((current) => {
    const next = { ...current };
    delete next[id];
    return next;
  });

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['tasks'] });

  const moveMutation = useMutation({
    mutationFn: async ({ task, to, reason }: { task: TaskListItem; to: string; reason?: string }) => {
      if (to === 'IN_PROGRESS' && task.status === 'NEW') return startTask(task.id);
      if (to === 'COMPLETED') return completeTask(task.id);
      if (to === 'CANCELLED') return cancelTask(task.id, reason);
      return updateTask({ id: task.id, payload: { status: to } });
    },
    onMutate: ({ task, to }) => setPendingStatus((current) => ({ ...current, [task.id]: to })),
    onSuccess: async (_, { task }) => {
      await refresh();
      queryClient.invalidateQueries({ queryKey: ['task', String(task.id)] });
      clearPending(task.id);
      setSnackbar({ message: t('kanban.task_moved'), severity: 'success' });
    },
    onError: (error: unknown, { task }) => {
      clearPending(task.id);
      setSnackbar({ message: extractApiError(error, t('pages.applications.kanban.status_change_error')), severity: 'error' });
    },
  });

  const handleMove = (id: number, to: string) => {
    const task = tasks.find((row) => row.id === id);
    if (!task) return;
    if (task.status === 'CANCELLED') {
      // Отменённую задачу возвращают с новым сроком — только в «Новую»
      if (to === 'NEW') setReopenTarget(task.id);
      else setSnackbar({ message: t('kanban.reopen_first'), severity: 'error' });
      return;
    }
    if (task.status === 'COMPLETED') {
      setSnackbar({ message: t('kanban.completed_locked'), severity: 'error' });
      return;
    }
    if (to === 'CANCELLED') {
      setCancelTarget(task);
      setCancelReason('');
      return;
    }
    moveMutation.mutate({ task, to });
  };

  if (loading) {
    return <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}><CircularProgress /></Box>;
  }

  const columnOf = (task: TaskListItem) => pendingStatus[task.id] ?? task.status;
  const locale = getDateLocale(i18n.language);

  return (
    <>
      <KanbanBoard
        columns={STATUS_ORDER.map((status) => ({
          key: status,
          title: translateTaskStatus(status),
          color: STATUS_COLORS[status],
          hint: t(`kanban.task_hints.${status}`),
        }))}
        items={tasks}
        getId={(task) => task.id}
        getColumn={columnOf}
        onMove={handleMove}
        emptyText={t('pages.tasks.no_tasks')}
        columnTop={(key) => (key === 'NEW' && canAdd
          ? <QuickAdd onDone={(message, severity) => setSnackbar({ message, severity })} />
          : null)}
        renderCard={(task) => {
          const closed = CLOSED.includes(columnOf(task));
          let label = closed ? null : deadlineLabel(task.deadline);
          if (task.status === 'COMPLETED' && task.completed_with_delay) {
            label = { text: t('pages.tasks.overdue_completed'), tone: 'warning' };
          }
          const tags = task.tags ? task.tags.split(',').map((tag) => tag.trim()).filter(Boolean).slice(0, 2) : [];
          return (
            <KanbanCard
              title={task.title}
              subtitle={`#${task.id}${task.deadline ? ` · ${new Date(task.deadline).toLocaleDateString(locale, { day: '2-digit', month: '2-digit' })}` : ''}`}
              chips={(task.client_name || tags.length > 0 || PRIORITY_COLORS[task.priority]) ? (
                <>
                  {PRIORITY_COLORS[task.priority] && (
                    <Chip size="small" label={t(`statuses.task_priority.${task.priority}`, { defaultValue: task.priority })}
                      sx={{ height: 20, fontSize: '0.7rem', bgcolor: PRIORITY_COLORS[task.priority], color: '#fff' }} />
                  )}
                  {task.client_name && (
                    <Chip size="small" variant="outlined" label={task.client_name} sx={{ height: 20, fontSize: '0.7rem', maxWidth: 200 }} />
                  )}
                  {tags.map((tag) => <Chip key={tag} size="small" variant="outlined" label={tag} sx={{ height: 20, fontSize: '0.7rem' }} />)}
                </>
              ) : undefined}
              accent={PRIORITY_COLORS[task.priority]}
              label={label}
              person={task.assignee ? { name: task.assignee.full_name || task.assignee.username, seed: task.assignee.id } : undefined}
              selected={openId === task.id}
              onOpen={() => navigate(`/tasks/${task.id}`)}
              menuLabel={t('pages.applications.kanban.change_status')}
              menuItems={(close) => [
                <Typography key="caption" variant="caption" color="text.secondary" sx={{ px: 2, py: 0.5, display: 'block' }}>
                  {t('pages.applications.kanban.change_status')}
                </Typography>,
                ...STATUS_ORDER.filter((status) => status !== task.status).map((status) => (
                  <MenuItem key={status} onClick={() => { close(); handleMove(task.id, status); }}>
                    <ListItemIcon><CircleIcon sx={{ color: STATUS_COLORS[status], fontSize: 16 }} /></ListItemIcon>
                    <ListItemText>{translateTaskStatus(status)}</ListItemText>
                  </MenuItem>
                )),
              ]}
            />
          );
        }}
      />

      <Dialog open={cancelTarget !== null} onClose={() => setCancelTarget(null)} fullWidth maxWidth="xs">
        <DialogTitle>{t('kanban.cancel_task_title', { id: cancelTarget?.id })}</DialogTitle>
        <DialogContent>
          <TextField
            fullWidth
            multiline
            minRows={2}
            sx={{ mt: 1 }}
            label={t('kanban.cancel_reason')}
            value={cancelReason}
            onChange={(event) => setCancelReason(event.target.value)}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setCancelTarget(null)}>{t('common.cancel')}</Button>
          <Button
            variant="contained"
            color="error"
            disabled={moveMutation.isPending}
            onClick={() => {
              if (cancelTarget) moveMutation.mutate({ task: cancelTarget, to: 'CANCELLED', reason: cancelReason.trim() });
              setCancelTarget(null);
            }}
          >
            {t('kanban.cancel_task')}
          </Button>
        </DialogActions>
      </Dialog>

      {reopenTarget !== null && (
        <ReopenTaskDialog
          open
          taskId={reopenTarget}
          onClose={() => { setReopenTarget(null); refresh(); }}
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
