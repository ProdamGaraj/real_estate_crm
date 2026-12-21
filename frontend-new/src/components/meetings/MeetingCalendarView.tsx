// src/components/meetings/MeetingCalendarView.tsx
//
// Календарь встреч: месяц сеткой по плановой дате и список выбранного дня.
//
// Фильтры страницы (клиент, статус, исполнитель) отбирают встречи на
// сервере; фильтр подсветки — поиск, исполнитель, состояние — ничего не
// прячет, а выделяет подходящие встречи и дни.

import { useMemo, useState } from 'react';
import { Box, Chip, CircularProgress, MenuItem, Paper, Stack, TextField, Typography } from '@mui/material';
import { alpha, useTheme } from '@mui/material/styles';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { getMeetings, type Meeting, type MeetingFilters } from '../../api/meetings';
import { getDateLocale } from '../../utils/dateLocale';
import MonthGrid from '../common/MonthGrid';
import { capitalize, gridRange, isoDay } from '../../utils/calendar';
import HighlightBar from '../common/HighlightBar';

interface MeetingCalendarViewProps {
  filters: MeetingFilters;
  onOpen: (meeting: Meeting) => void;
}

const MAX_IN_CELL = 3;

/** Состояние встречи для цвета и подсветки */
type MeetingState = 'planned' | 'overdue' | 'needs_result' | 'completed' | 'cancelled';
const stateOf = (meeting: Meeting): MeetingState => {
  if (meeting.is_auto_created && !meeting.result_comment) return 'needs_result';
  if (meeting.is_overdue) return 'overdue';
  if (meeting.status === 'COMPLETED') return 'completed';
  if (meeting.status === 'CANCELLED') return 'cancelled';
  return 'planned';
};
const STATE_COLORS: Record<MeetingState, string> = {
  planned: '#2196f3', overdue: '#f44336', needs_result: '#7e57c2', completed: '#4caf50', cancelled: '#9e9e9e',
};

export default function MeetingCalendarView({ filters, onOpen }: MeetingCalendarViewProps) {
  const { t, i18n } = useTranslation();
  const theme = useTheme();
  const locale = getDateLocale(i18n.language);
  const [month, setMonth] = useState(() => new Date(new Date().getFullYear(), new Date().getMonth(), 1));
  const [selectedDay, setSelectedDay] = useState(isoDay(new Date()));
  const [search, setSearch] = useState('');
  const [state, setState] = useState<MeetingState | ''>('');

  // Видимая сетка — вместе с днями соседних месяцев
  const { start, end } = gridRange(month);
  const params = {
    ...filters,
    planned_date_after: isoDay(start),
    planned_date_before: isoDay(end),
  };
  const { data: meetings, isLoading } = useQuery({
    queryKey: ['meetings', 'calendar', params],
    queryFn: () => getMeetings(params),
    placeholderData: keepPreviousData,
  });

  const byDay = useMemo(() => {
    const grouped = new Map<string, Meeting[]>();
    for (const meeting of meetings ?? []) {
      const key = isoDay(new Date(meeting.planned_date));
      if (!grouped.has(key)) grouped.set(key, []);
      grouped.get(key)!.push(meeting);
    }
    for (const list of grouped.values()) list.sort((a, b) => a.planned_date.localeCompare(b.planned_date));
    return grouped;
  }, [meetings]);

  // Отбор по исполнителям — в верхней строке раздела (PeopleFilter), здесь его не дублируем
  const query = search.trim().toLowerCase();
  const digits = query.replace(/\D/g, '');
  const highlightActive = Boolean(query || state);
  const matches = (meeting: Meeting) =>
    (!query || meeting.client.full_name.toLowerCase().includes(query)
      || (meeting.comment || '').toLowerCase().includes(query)
      || (digits.length >= 3 && (meeting.client.primary_phone_number || '').replace(/\D/g, '').includes(digits)))
    && (!state || stateOf(meeting) === state);
  const matched = highlightActive ? (meetings ?? []).filter(matches) : [];
  const highlightDays = new Set(matched.map((meeting) => isoDay(new Date(meeting.planned_date))));

  const time = (meeting: Meeting) =>
    new Date(meeting.planned_date).toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit' });

  const item = (meeting: Meeting, compact: boolean) => {
    const lit = highlightActive && matches(meeting);
    const color = STATE_COLORS[stateOf(meeting)];
    return (
      <Box
        key={meeting.id}
        onClick={(event) => { event.stopPropagation(); onOpen(meeting); }}
        title={`${time(meeting)} ${meeting.client.full_name}`}
        sx={{
          mt: 0.4, px: 0.6, py: compact ? 0.1 : 0.5, borderRadius: 1, cursor: 'pointer',
          borderLeft: `3px solid ${color}`,
          bgcolor: lit ? alpha(theme.palette.primary.main, 0.25) : alpha(color, 0.12),
          opacity: highlightActive && !lit ? 0.35 : 1,
          fontSize: compact ? '0.7rem' : '0.85rem', lineHeight: 1.35,
          whiteSpace: compact ? 'nowrap' : 'normal', overflow: 'hidden', textOverflow: 'ellipsis',
          fontWeight: lit ? 700 : 500,
          textDecoration: meeting.status === 'CANCELLED' ? 'line-through' : 'none',
        }}
      >
        {!compact && highlightActive
          ? `${new Date(meeting.planned_date).toLocaleDateString(locale, { day: '2-digit', month: '2-digit' })} ` : ''}
        {time(meeting)} {meeting.client.full_name}
        {!compact && (
          <Typography variant="caption" color="text.secondary" component="div">
            {t(`meeting_states.${stateOf(meeting)}`)}
            {meeting.executor ? ` · ${meeting.executor}` : ''}
            {meeting.interested_building ? ` · ${meeting.interested_building.name}` : ''}
            {meeting.comment ? ` · ${meeting.comment}` : ''}
          </Typography>
        )}
      </Box>
    );
  };

  // При подсветке справа — все совпадения в видимой сетке, иначе — выбранный день
  const dayMeetings = highlightActive
    ? [...matched].sort((a, b) => a.planned_date.localeCompare(b.planned_date))
    : byDay.get(selectedDay) ?? [];
  const panelTitle = highlightActive
    ? t('highlight.matches_title')
    : capitalize(new Date(`${selectedDay}T12:00:00`).toLocaleDateString(locale, { day: 'numeric', month: 'long', weekday: 'long' }));

  return (
    <Box>
      <HighlightBar
        search={search}
        onSearch={setSearch}
        placeholder={t('highlight.meetings_placeholder')}
        active={highlightActive}
        matchCount={matched.length}
        onClear={() => { setSearch(''); setState(''); }}
      >
        <TextField select size="small" label={t('common.status')} value={state} sx={{ minWidth: 170 }}
          onChange={(event) => setState(event.target.value as MeetingState | '')}>
          <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
          {(Object.keys(STATE_COLORS) as MeetingState[]).map((code) => (
            <MenuItem key={code} value={code}>{t(`meeting_states.${code}`)}</MenuItem>
          ))}
        </TextField>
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
                  {list.slice(0, MAX_IN_CELL).map((meeting) => item(meeting, true))}
                  {list.length > MAX_IN_CELL && (
                    <Typography variant="caption" color="text.secondary">+{list.length - MAX_IN_CELL}</Typography>
                  )}
                </>
              );
            }}
          />
          <Stack direction="row" spacing={2} sx={{ mt: 1 }} flexWrap="wrap" useFlexGap>
            {(Object.keys(STATE_COLORS) as MeetingState[]).map((code) => (
              <Stack key={code} direction="row" spacing={0.5} alignItems="center">
                <Box sx={{ width: 10, height: 10, borderRadius: 0.5, bgcolor: STATE_COLORS[code] }} />
                <Typography variant="caption" color="text.secondary">{t(`meeting_states.${code}`)}</Typography>
              </Stack>
            ))}
          </Stack>
        </Paper>

        <Paper variant="outlined" sx={{ p: 1.5 }}>
          <Stack direction="row" justifyContent="space-between" alignItems="baseline" sx={{ mb: 1 }}>
            <Typography variant="subtitle1" fontWeight={700}>{panelTitle}</Typography>
            <Chip size="small" label={dayMeetings.length} />
          </Stack>
          {dayMeetings.length === 0
            ? <Typography color="text.secondary">{t('highlight.no_meetings')}</Typography>
            : dayMeetings.map((meeting) => item(meeting, false))}
          {dayMeetings.length > 0 && (
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
              {t('highlight.click_to_open')}
            </Typography>
          )}
        </Paper>
      </Box>
    </Box>
  );
}
