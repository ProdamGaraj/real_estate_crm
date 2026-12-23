// src/components/feed/CardFeed.tsx
//
// Лента карточки: журнал, заметки, задачи, звонки с записями и встречи
// одним списком по времени, а сверху — поле для заметки или задачи.
//
// Раньше история заявки лежала по вкладкам и разделам: журнал отдельно,
// звонки в «Звонках», задачи в «Задачах». Чтобы понять, что с клиентом уже
// было, менеджер обходил несколько экранов. Здесь всё в одном месте.

import { useMemo, useState } from 'react';
import {
  Alert, Avatar, Box, Button, Chip, CircularProgress, MenuItem, Paper, Stack, Tab, Tabs, TextField,
  Typography, Link as MuiLink,
} from '@mui/material';
import { alpha, useTheme } from '@mui/material/styles';
import PhoneCallbackIcon from '@mui/icons-material/PhoneCallback';
import PhoneForwardedIcon from '@mui/icons-material/PhoneForwarded';
import PhoneMissedIcon from '@mui/icons-material/PhoneMissed';
import TaskAltIcon from '@mui/icons-material/TaskAlt';
import StickyNote2Icon from '@mui/icons-material/StickyNote2';
import HistoryIcon from '@mui/icons-material/History';
import EventIcon from '@mui/icons-material/Event';
import SmsIcon from '@mui/icons-material/SmsOutlined';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router-dom';
import { addNote, feedQueryKey, getFeed, type FeedEvent, type FeedTarget } from '../../api/feed';
import { createTask } from '../../api/tasks';
import { getUsers } from '../../api/users';
import { formatDuration } from '../../api/calls';
import { useAuthStore } from '../../store/authStore';
import { hasPermission } from '../../utils/permissions';
import { extractApiError } from '../../utils/apiError';
import { getDateLocale } from '../../utils/dateLocale';

/** «20.12.2026, 15:00» — без секунд */
const formatDateTime = (value: string, language: string) => new Date(value).toLocaleString(
  getDateLocale(language), { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' },
);
import HumanizedLog from '../logs/HumanizedLog';
import CallRecordingPlayer from '../calls/CallRecordingPlayer';

interface CardFeedProps {
  target: FeedTarget;
  /** Может ли пользователь писать в карточку (заметки) */
  canWrite: boolean;
}

/** Завтра в 10:00 по местному времени — срок задачи по умолчанию */
const defaultDeadline = () => {
  const date = new Date();
  date.setDate(date.getDate() + 1);
  date.setHours(10, 0, 0, 0);
  const pad = (value: number) => String(value).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T10:00`;
};

const dayKey = (value: string | null) => (value ? value.slice(0, 10) : '');

function Composer({ target, canWrite }: CardFeedProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { user } = useAuthStore();
  const canAddTask = hasPermission(user, 'ADD', 'TASK');
  const [mode, setMode] = useState<'note' | 'task'>(canWrite ? 'note' : 'task');
  const [text, setText] = useState('');
  const [deadline, setDeadline] = useState(defaultDeadline);
  const [assigneeId, setAssigneeId] = useState<number | ''>('');
  const [error, setError] = useState<string | null>(null);

  const { data: users } = useQuery({ queryKey: ['users'], queryFn: getUsers, enabled: canAddTask });
  // Исполнитель по умолчанию — сам пользователь (в справочнике — учётные записи, а не профили)
  const me = users?.find((row) => row.username === user?.user_username);
  const assignee = assigneeId === '' ? me?.id ?? '' : assigneeId;

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: feedQueryKey(target) });
    queryClient.invalidateQueries({ queryKey: ['applications'] });
    queryClient.invalidateQueries({ queryKey: ['tasks'] });
  };

  const noteMutation = useMutation({
    mutationFn: () => addNote(target, text.trim()),
    onSuccess: () => { setText(''); setError(null); refresh(); },
    onError: (err: unknown) => setError(extractApiError(err, t('feed.save_error'))),
  });

  const taskMutation = useMutation({
    mutationFn: () => {
      const title = text.trim().split('\n')[0].slice(0, 255);
      return createTask({
        title,
        description: text.trim(),
        assignee_id: Number(assignee),
        deadline: new Date(deadline).toISOString(),
        ...(target.kind === 'application' ? { application: target.id } : { client: target.id }),
      });
    },
    onSuccess: () => { setText(''); setDeadline(defaultDeadline()); setError(null); refresh(); },
    onError: (err: unknown) => setError(extractApiError(err, t('feed.save_error'))),
  });

  if (!canWrite && !canAddTask) return null;
  const busy = noteMutation.isPending || taskMutation.isPending;
  const submit = () => (mode === 'note' ? noteMutation.mutate() : taskMutation.mutate());

  return (
    <Paper variant="outlined" sx={{ mb: 2 }}>
      <Tabs value={mode} onChange={(_, value) => setMode(value)} sx={{ px: 1, minHeight: 40 }}>
        {canWrite && <Tab value="note" label={t('feed.note')} sx={{ minHeight: 40, py: 0 }} />}
        {canAddTask && <Tab value="task" label={t('feed.task')} sx={{ minHeight: 40, py: 0 }} />}
      </Tabs>
      <Box sx={{ p: 1.5, pt: 1 }}>
        <TextField
          fullWidth
          multiline
          minRows={2}
          size="small"
          name="feed-composer"
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder={mode === 'note' ? t('feed.note_placeholder') : t('feed.task_placeholder')}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && text.trim()) submit();
          }}
        />
        {mode === 'task' && (
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} sx={{ mt: 1 }}>
            <TextField
              type="datetime-local"
              size="small"
              label={t('feed.deadline')}
              value={deadline}
              onChange={(event) => setDeadline(event.target.value)}
              slotProps={{ inputLabel: { shrink: true } }}
              sx={{ minWidth: 210 }}
            />
            <TextField
              select
              size="small"
              label={t('feed.assignee')}
              value={assignee}
              onChange={(event) => setAssigneeId(Number(event.target.value))}
              sx={{ flex: 1, minWidth: 180 }}
            >
              {(users ?? []).map((row) => (
                <MenuItem key={row.id} value={row.id}>
                  {`${row.first_name} ${row.last_name}`.trim() || row.username}
                </MenuItem>
              ))}
            </TextField>
          </Stack>
        )}
        {error && <Alert severity="error" sx={{ mt: 1 }}>{error}</Alert>}
        <Box sx={{ display: 'flex', justifyContent: 'flex-end', mt: 1 }}>
          <Button
            variant="contained"
            size="small"
            disabled={busy || !text.trim() || (mode === 'task' && (!assignee || !deadline))}
            onClick={submit}
          >
            {mode === 'note' ? t('feed.add_note') : t('feed.add_task')}
          </Button>
        </Box>
      </Box>
    </Paper>
  );
}

function EventIconBadge({ event }: { event: FeedEvent }) {
  const theme = useTheme();
  const palette = {
    call: event.kind === 'call' && event.status !== 'answered' ? theme.palette.error.main : theme.palette.info.main,
    task: theme.palette.warning.main,
    note: theme.palette.secondary.main,
    log: theme.palette.text.secondary,
    meeting: theme.palette.success.main,
    sms: event.kind === 'sms' && ['FAILED', 'UNDELIVERED'].includes(event.status)
      ? theme.palette.error.main : theme.palette.info.main,
  }[event.kind];
  let icon = <HistoryIcon sx={{ fontSize: 16 }} />;
  if (event.kind === 'call') {
    if (event.status !== 'answered') icon = <PhoneMissedIcon sx={{ fontSize: 16 }} />;
    else icon = event.direction === 'in'
      ? <PhoneCallbackIcon sx={{ fontSize: 16 }} />
      : <PhoneForwardedIcon sx={{ fontSize: 16 }} />;
  }
  if (event.kind === 'task') icon = <TaskAltIcon sx={{ fontSize: 16 }} />;
  if (event.kind === 'note') icon = <StickyNote2Icon sx={{ fontSize: 16 }} />;
  if (event.kind === 'sms') icon = <SmsIcon sx={{ fontSize: 16 }} />;
  if (event.kind === 'meeting') icon = <EventIcon sx={{ fontSize: 16 }} />;
  return (
    <Avatar sx={{ width: 28, height: 28, bgcolor: alpha(palette, 0.14), color: palette }}>
      {icon}
    </Avatar>
  );
}

function EventBody({ event }: { event: FeedEvent }) {
  const { t, i18n } = useTranslation();
  switch (event.kind) {
    case 'log':
      return <HumanizedLog log={event} />;
    case 'note':
      return <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>{event.text}</Typography>;
    case 'task': {
      const closed = event.status === 'COMPLETED' || event.status === 'CANCELLED';
      return (
        <Box>
          <Typography variant="body2">
            <b>{t('feed.task_label')}:</b>{' '}
            <MuiLink component={RouterLink} to={`/tasks/${event.task_id}`} underline="hover">{event.title}</MuiLink>
          </Typography>
          <Stack direction="row" spacing={1} alignItems="center" sx={{ mt: 0.5 }} flexWrap="wrap" useFlexGap>
            <Chip size="small" label={t(`statuses.task.${event.status}`)} color={event.status === 'COMPLETED' ? 'success' : 'default'} />
            {event.deadline && (
              <Typography variant="caption" color={!closed && event.is_overdue ? 'error' : 'text.secondary'}>
                {t('feed.due')}: {formatDateTime(event.deadline, i18n.language)}
              </Typography>
            )}
            {event.assignee && (
              <Typography variant="caption" color="text.secondary">→ {event.assignee}</Typography>
            )}
          </Stack>
        </Box>
      );
    }
    case 'call': {
      const answered = event.status === 'answered';
      return (
        <Box>
          <Typography variant="body2">
            <b>{event.direction === 'in' ? t('calls.direction_in') : t('calls.direction_out')}</b>
            {answered
              ? ` · ${formatDuration(event.talk_sec)}`
              : ` · ${t(`calls.status_${event.status}`, { defaultValue: event.status })}`}
            {' · '}{event.client_phone}
          </Typography>
          {event.comment && <Typography variant="body2" color="text.secondary">{event.comment}</Typography>}
          {answered && event.recording && (
            <Box sx={{ mt: 0.5 }}>
              <CallRecordingPlayer
                callId={event.call_id}
                recording={{ ...event.recording, status_display: '', size_bytes: 0, content_type: '', downloaded_at: null }}
              />
            </Box>
          )}
        </Box>
      );
    }
    case 'sms':
      return (
        <Box>
          <Typography variant="body2">
            <b>SMS</b>{' · '}{t(`pages.sms.purpose.${event.purpose}`)}{' · '}{event.phone}{' · '}
            {t(`pages.sms.status.${event.status}`)}
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ whiteSpace: 'pre-wrap' }}>{event.text}</Typography>
        </Box>
      );
    case 'meeting':
      return (
        <Typography variant="body2">
          <b>{t('feed.meeting_label')}</b>
          {event.planned_date ? ` · ${formatDateTime(event.planned_date, i18n.language)}` : ''}
          {' · '}{t(`statuses.meeting.${event.status}`, { defaultValue: event.status })}
          {event.executor ? ` · ${event.executor}` : ''}
        </Typography>
      );
  }
}

export default function CardFeed({ target, canWrite }: CardFeedProps) {
  const { t, i18n } = useTranslation();
  const { data, isLoading, isError } = useQuery({
    queryKey: feedQueryKey(target),
    queryFn: () => getFeed(target),
  });

  // События по дням: «Сегодня», «Вчера», дата
  const groups = useMemo(() => {
    const result: { day: string; events: FeedEvent[] }[] = [];
    for (const event of data?.results ?? []) {
      const day = dayKey(event.at);
      const last = result[result.length - 1];
      if (last && last.day === day) last.events.push(event);
      else result.push({ day, events: [event] });
    }
    return result;
  }, [data]);

  const dayLabel = (day: string) => {
    if (!day) return '';
    const today = new Date();
    const yesterday = new Date();
    yesterday.setDate(today.getDate() - 1);
    const local = (value: Date) => value.toLocaleDateString('sv-SE');
    const date = new Date(`${day}T12:00:00`);
    if (local(date) === local(today)) return t('feed.today');
    if (local(date) === local(yesterday)) return t('feed.yesterday');
    return date.toLocaleDateString(getDateLocale(i18n.language), { day: 'numeric', month: 'long', year: 'numeric' });
  };

  return (
    <Box>
      <Composer target={target} canWrite={canWrite} />
      {isLoading && <Box sx={{ textAlign: 'center', py: 3 }}><CircularProgress size={24} /></Box>}
      {isError && <Alert severity="error">{t('feed.load_error')}</Alert>}
      {data && data.results.length === 0 && (
        <Typography color="text.secondary" sx={{ textAlign: 'center', py: 3 }}>{t('feed.empty')}</Typography>
      )}
      {groups.map((group) => (
        <Box key={group.day} sx={{ mb: 1.5 }}>
          <Box sx={{ textAlign: 'center', my: 1 }}>
            <Chip size="small" variant="outlined" label={dayLabel(group.day)} />
          </Box>
          <Stack spacing={1}>
            {group.events.map((event) => (
              <Paper key={event.id} variant="outlined" sx={{ p: 1.25, display: 'flex', gap: 1.25 }}>
                <EventIconBadge event={event} />
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <EventBody event={event} />
                  <Typography variant="caption" color="text.secondary">
                    {event.at ? new Date(event.at).toLocaleTimeString(getDateLocale(i18n.language), { hour: '2-digit', minute: '2-digit' }) : ''}
                    {event.user ? ` · ${event.user}` : ` · ${t('common.system')}`}
                  </Typography>
                </Box>
              </Paper>
            ))}
          </Stack>
        </Box>
      ))}
      {data?.truncated && (
        <Typography variant="caption" color="text.secondary">{t('feed.truncated')}</Typography>
      )}
    </Box>
  );
}
