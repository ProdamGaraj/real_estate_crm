// src/components/tasks/TaskCalendarView.tsx
//
// Календарь задач по сроку: месяц сеткой и список выбранного дня.
//
// * Фильтры страницы задач действуют и здесь (раньше календарь их не
//   передавал на сервер и показывал всё).
// * Фильтр подсветки — поиск, исполнитель, статус, «только просроченные» —
//   ничего не прячет: подходящие задачи и дни выделяются, остальные гаснут.
// * День задачи — по местному времени (раньше бралась дата в UTC, и задача
//   на 01:00 попадала во вчерашний день).

import { useMemo, useState } from 'react';
import {
  Box, Checkbox, Chip, CircularProgress, FormControlLabel, MenuItem, Paper, Stack, TextField, Typography,
} from '@mui/material';
import { alpha, useTheme } from '@mui/material/styles';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { getCalendarData } from '../../api/tasks';
import type { TaskFilters, TaskListItem } from '../../api/tasks';
import { translateTaskStatus } from '../../utils/translations';
import { getDateLocale } from '../../utils/dateLocale';
import MonthGrid from '../common/MonthGrid';
import { capitalize, isoDay } from '../../utils/calendar';
import HighlightBar from '../common/HighlightBar';

interface TaskCalendarViewProps {
  filters: TaskFilters;
}

const STATUS_COLORS: Record<string, string> = {
  NEW: '#2196f3', IN_PROGRESS: '#D4A017', REVIEW: '#7e57c2', BLOCKED: '#ff7043',
  COMPLETED: '#4caf50', CANCELLED: '#9e9e9e',
};
const CLOSED = ['COMPLETED', 'CANCELLED'];
const MAX_IN_CELL = 3;

const dayOf = (task: TaskListItem) => (task.deadline ? isoDay(new Date(task.deadline)) : '');
const isOverdue = (task: TaskListItem) => !CLOSED.includes(task.status) && !!task.deadline && new Date(task.deadline) < new Date();

export default function TaskCalendarView({ filters }: TaskCalendarViewProps) {
  const { t, i18n } = useTranslation();
  const theme = useTheme();
  const navigate = useNavigate();
  const locale = getDateLocale(i18n.language);
  const [month, setMonth] = useState(() => new Date(new Date().getFullYear(), new Date().getMonth(), 1));
  const [selectedDay, setSelectedDay] = useState<string>(isoDay(new Date()));
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('');
  const [onlyOverdue, setOnlyOverdue] = useState(false);

  const year = month.getFullYear();
  const monthNumber = month.getMonth() + 1;
  const { data: tasks, isLoading } = useQuery({
    queryKey: ['tasks', 'calendar', year, monthNumber, filters],
    queryFn: () => getCalendarData(year, monthNumber, filters),
    placeholderData: keepPreviousData,
  });

  const byDay = useMemo(() => {
    const grouped = new Map<string, TaskListItem[]>();
    for (const task of tasks ?? []) {
      const key = dayOf(task);
      if (!grouped.has(key)) grouped.set(key, []);
      grouped.get(key)!.push(task);
    }
    for (const list of grouped.values()) list.sort((a, b) => (a.deadline || '').localeCompare(b.deadline || ''));
    return grouped;
  }, [tasks]);

  // Отбор по исполнителям — в верхней строке раздела (PeopleFilter), здесь его не дублируем
  const query = search.trim().toLowerCase();
  const highlightActive = Boolean(query || status || onlyOverdue);
  const matches = (task: TaskListItem) =>
    (!query || task.title.toLowerCase().includes(query) || (task.client_name || '').toLowerCase().includes(query)
      || String(task.id) === query)
    && (!status || task.status === status)
    && (!onlyOverdue || isOverdue(task));
  const matched = highlightActive ? (tasks ?? []).filter(matches) : [];
  const highlightDays = new Set(matched.map(dayOf));

  const time = (task: TaskListItem) =>
    task.deadline ? new Date(task.deadline).toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit' }) : '';

  const taskChip = (task: TaskListItem, compact: boolean) => {
    const lit = highlightActive && matches(task);
    const color = STATUS_COLORS[task.status] || theme.palette.text.secondary;
    return (
      <Box
        key={task.id}
        onClick={(event) => { event.stopPropagation(); navigate(`/tasks/${task.id}`); }}
        title={task.title}
        sx={{
          mt: 0.4, px: 0.6, py: compact ? 0.1 : 0.5, borderRadius: 1, cursor: 'pointer',
          borderLeft: `3px solid ${color}`,
          bgcolor: lit ? alpha(theme.palette.primary.main, 0.25) : alpha(color, 0.12),
          opacity: highlightActive && !lit ? 0.35 : 1,
          fontSize: compact ? '0.7rem' : '0.85rem', lineHeight: 1.35,
          whiteSpace: compact ? 'nowrap' : 'normal', overflow: 'hidden', textOverflow: 'ellipsis',
          color: isOverdue(task) ? 'error.main' : 'text.primary',
          textDecoration: task.status === 'CANCELLED' ? 'line-through' : 'none',
          fontWeight: lit ? 700 : 500,
        }}
      >
        {!compact && highlightActive && task.deadline
          ? `${new Date(task.deadline).toLocaleDateString(locale, { day: '2-digit', month: '2-digit' })} ` : ''}
        {time(task)} {task.title}
        {!compact && (
          <Typography variant="caption" color="text.secondary" component="div">
            {translateTaskStatus(task.status)}
            {task.assignee ? ` · ${task.assignee.full_name || task.assignee.username}` : ''}
            {task.client_name ? ` · ${task.client_name}` : ''}
          </Typography>
        )}
      </Box>
    );
  };

  // При подсветке справа — все совпадения месяца, иначе — выбранный день
  const dayTasks = highlightActive
    ? [...matched].sort((a, b) => (a.deadline || '').localeCompare(b.deadline || ''))
    : byDay.get(selectedDay) ?? [];
  const panelTitle = highlightActive
    ? t('highlight.matches_title')
    : capitalize(new Date(`${selectedDay}T12:00:00`).toLocaleDateString(locale, { day: 'numeric', month: 'long', weekday: 'long' }));

  return (
    <Box>
      <HighlightBar
        search={search}
        onSearch={setSearch}
        placeholder={t('highlight.tasks_placeholder')}
        active={highlightActive}
        matchCount={matched.length}
        onClear={() => { setSearch(''); setStatus(''); setOnlyOverdue(false); }}
      >
        <TextField select size="small" label={t('common.status')} value={status} sx={{ minWidth: 150 }}
          onChange={(event) => setStatus(event.target.value)}>
          <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
          {Object.keys(STATUS_COLORS).map((code) => <MenuItem key={code} value={code}>{translateTaskStatus(code)}</MenuItem>)}
        </TextField>
        <FormControlLabel control={<Checkbox size="small" checked={onlyOverdue} onChange={(e) => setOnlyOverdue(e.target.checked)} />}
          label={t('highlight.only_overdue')} />
      </HighlightBar>

      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: 'minmax(0, 1fr)', lg: 'minmax(0, 1.6fr) minmax(0, 1fr)' }, alignItems: 'start' }}>
        <Paper variant="outlined" sx={{ p: { xs: 0.75, sm: 1.5 }, minWidth: 0, position: 'relative' }}>
          {isLoading && <CircularProgress size={20} sx={{ position: 'absolute', right: 16, top: 16 }} />}
          <MonthGrid
            month={month}
            onMonthChange={(next) => { setMonth(next); setSelectedDay(isoDay(next)); }}
            selectedDay={selectedDay}
            onDayClick={setSelectedDay}
            highlightActive={highlightActive}
            highlightDays={highlightDays}
            renderDay={(date) => {
              const list = byDay.get(isoDay(date)) ?? [];
              return (
                <>
                  {list.slice(0, MAX_IN_CELL).map((task) => taskChip(task, true))}
                  {list.length > MAX_IN_CELL && (
                    <Typography variant="caption" color="text.secondary">+{list.length - MAX_IN_CELL}</Typography>
                  )}
                </>
              );
            }}
          />
        </Paper>

        <Paper variant="outlined" sx={{ p: 1.5 }}>
          <Stack direction="row" justifyContent="space-between" alignItems="baseline" sx={{ mb: 1 }}>
            <Typography variant="subtitle1" fontWeight={700}>{panelTitle}</Typography>
            <Chip size="small" label={dayTasks.length} />
          </Stack>
          {dayTasks.length === 0
            ? <Typography color="text.secondary">{t('pages.tasks.no_tasks')}</Typography>
            : dayTasks.map((task) => taskChip(task, false))}
        </Paper>
      </Box>
    </Box>
  );
}
