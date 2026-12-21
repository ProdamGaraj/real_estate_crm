// src/components/tasks/LinkedTasks.tsx
//
// «Задачи» в карточке сделки, брони, встречи: задачи этой карточки и кнопка
// «Создать задачу» — новая задача сразу привязана к карточке, клиента
// подставит сервер. Лента клиента и заявки показывает такие задачи сама.

import { useState } from 'react';
import { Box, Button, Chip, CircularProgress, Paper, Stack, Typography } from '@mui/material';
import AddIcon from '@mui/icons-material/Add';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { getTasks, type TaskFilters } from '../../api/tasks';
import { useAuthStore } from '../../store/authStore';
import { hasPermission } from '../../utils/permissions';
import { translateTaskStatus } from '../../utils/translations';
import { TaskFormDialog } from './TaskFormDialog';

interface LinkedTasksProps {
  /** Отбор задач карточки: { deal: 5 }, { booking: 3 }, { meeting: 7 } */
  filter: Pick<TaskFilters, 'deal' | 'booking' | 'meeting' | 'payment'>;
  /** Подпись карточки в форме новой задачи: «Сделка A-77» */
  label: string;
}

const CLOSED = ['COMPLETED', 'CANCELLED'];

export default function LinkedTasks({ filter, label }: LinkedTasksProps) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const { user } = useAuthStore();
  const [open, setOpen] = useState(false);
  const canView = hasPermission(user, 'VIEW', 'TASK');
  const canAdd = hasPermission(user, 'ADD', 'TASK');

  const { data: tasks, isLoading } = useQuery({
    queryKey: ['tasks', 'linked', filter],
    queryFn: () => getTasks(filter),
    enabled: canView,
  });
  if (!canView) return null;

  // Открытые — первыми, по сроку
  const sorted = [...(tasks ?? [])].sort((a, b) =>
    Number(CLOSED.includes(a.status)) - Number(CLOSED.includes(b.status))
    || new Date(a.deadline).getTime() - new Date(b.deadline).getTime());

  return (
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Stack direction="row" alignItems="center" sx={{ mb: 1 }}>
        <Typography variant="subtitle1" sx={{ fontWeight: 700, flex: 1 }}>
          {t('task_link.tasks')}{tasks?.length ? ` · ${tasks.length}` : ''}
        </Typography>
        {canAdd && (
          <Button size="small" startIcon={<AddIcon />} onClick={() => setOpen(true)}>{t('pages.tasks.create_task')}</Button>
        )}
      </Stack>
      {isLoading && <CircularProgress size={20} />}
      {!isLoading && !sorted.length && (
        <Typography variant="body2" color="text.secondary">{t('task_link.no_tasks')}</Typography>
      )}
      <Stack spacing={0.5}>
        {sorted.map((task) => (
          <Box key={task.id} onClick={() => navigate(`/tasks/${task.id}`)}
            sx={{ display: 'flex', alignItems: 'center', gap: 1, px: 1, py: 0.75, borderRadius: 1, cursor: 'pointer',
              '&:hover': { bgcolor: 'action.hover' }, opacity: CLOSED.includes(task.status) ? 0.6 : 1 }}>
            <Box sx={{ flex: 1, minWidth: 0 }}>
              <Typography variant="body2" noWrap sx={{ fontWeight: 500 }}>{task.title}</Typography>
              <Typography variant="caption" color={task.is_overdue ? 'error' : 'text.secondary'}>
                {new Date(task.deadline).toLocaleString(i18n.language, { dateStyle: 'short', timeStyle: 'short' })}
                {task.assignee ? ` · ${task.assignee.full_name || task.assignee.username}` : ''}
              </Typography>
            </Box>
            <Chip size="small" label={translateTaskStatus(task.status)}
              color={task.is_overdue ? 'error' : CLOSED.includes(task.status) ? 'default' : 'primary'} variant="outlined" />
          </Box>
        ))}
      </Stack>
      <TaskFormDialog open={open} onClose={() => setOpen(false)} link={{ ...filter, label }} />
    </Paper>
  );
}
