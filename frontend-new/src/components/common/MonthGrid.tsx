// src/components/common/MonthGrid.tsx
//
// Месяц сеткой с понедельника — общий для календарей задач и встреч.
//
// Клетка дня рисуется снаружи (renderDay). Сетка отвечает за листание
// месяцев, выделение выбранного и сегодняшнего дня и за подсветку: когда
// включён фильтр подсветки, дни с совпадениями обводятся, остальные гаснут.

import { useMemo, type ReactNode } from 'react';
import { Box, IconButton, Stack, Typography } from '@mui/material';
import { alpha, useTheme } from '@mui/material/styles';
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft';
import ChevronRightIcon from '@mui/icons-material/ChevronRight';
import { useTranslation } from 'react-i18next';
import { getDateLocale } from '../../utils/dateLocale';
import { addDays, capitalize, gridRange, isoDay } from '../../utils/calendar';

interface MonthGridProps {
  month: Date;
  onMonthChange: (month: Date) => void;
  renderDay: (date: Date) => ReactNode;
  selectedDay?: string | null;
  onDayClick?: (day: string) => void;
  /** Подсветка включена: дни из highlightDays обводятся, остальные гаснут */
  highlightActive?: boolean;
  highlightDays?: Set<string>;
  /** Справа от названия месяца: кнопки, фильтры */
  toolbar?: ReactNode;
  minCellHeight?: number;
  /** Сколько пикселей экрана занято над сеткой: по ним клетки ужимаются, чтобы месяц помещался целиком */
  fitReserve?: number;
}

export default function MonthGrid({
  month, onMonthChange, renderDay, selectedDay, onDayClick, highlightActive = false, highlightDays,
  toolbar, minCellHeight = 96, fitReserve = 460,
}: MonthGridProps) {
  const { i18n, t } = useTranslation();
  const theme = useTheme();
  const locale = getDateLocale(i18n.language);
  const today = isoDay(new Date());

  const cells = useMemo(() => {
    const { start, end } = gridRange(month);
    const result: Date[] = [];
    for (let day = start; day <= end; day = addDays(day, 1)) result.push(day);
    return result;
  }, [month]);
  const rows = cells.length / 7;
  const cellHeight = `clamp(${Math.round(minCellHeight * 0.5)}px, calc((100vh - ${fitReserve}px) / ${rows}), ${minCellHeight}px)`;
  const weekdays = useMemo(() => {
    const monday = new Date(2024, 0, 1);
    return Array.from({ length: 7 }, (_, index) => addDays(monday, index).toLocaleDateString(locale, { weekday: 'short' }));
  }, [locale]);

  return (
    <Box>
      <Stack direction="row" spacing={0.5} alignItems="center" flexWrap="wrap" useFlexGap sx={{ mb: 1 }}>
        <IconButton size="small" onClick={() => onMonthChange(new Date(month.getFullYear(), month.getMonth() - 1, 1))}
          aria-label={t('finance_tabs.prev_month')}><ChevronLeftIcon /></IconButton>
        <Typography variant="subtitle1" sx={{ minWidth: 150, textAlign: 'center', fontWeight: 700 }}>
          {capitalize(month.toLocaleDateString(locale, { month: 'long', year: 'numeric' }))}
        </Typography>
        <IconButton size="small" onClick={() => onMonthChange(new Date(month.getFullYear(), month.getMonth() + 1, 1))}
          aria-label={t('finance_tabs.next_month')}><ChevronRightIcon /></IconButton>
        {toolbar}
      </Stack>
      <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(7, minmax(0, 1fr))', gap: { xs: 0.4, sm: 0.75 } }}>
        {weekdays.map((name) => (
          <Typography key={name} variant="caption" color="text.secondary" sx={{ textAlign: 'center', fontWeight: 600, textTransform: 'capitalize' }}>
            {name}
          </Typography>
        ))}
        {cells.map((date) => {
          const key = isoDay(date);
          const inMonth = date.getMonth() === month.getMonth();
          const isToday = key === today;
          const selected = key === selectedDay;
          const lit = highlightActive && highlightDays?.has(key);
          const dim = highlightActive && !lit;
          return (
            <Box
              key={key}
              role="button"
              tabIndex={0}
              onClick={() => onDayClick?.(key)}
              onKeyDown={(event) => { if (event.key === 'Enter') onDayClick?.(key); }}
              sx={{
                minHeight: { xs: Math.round(minCellHeight * 0.65), sm: cellHeight },
                p: { xs: 0.4, sm: 0.75 }, minWidth: 0, overflow: 'hidden',
                borderRadius: 1.5, cursor: onDayClick ? 'pointer' : 'default',
                bgcolor: lit ? alpha(theme.palette.primary.main, 0.14)
                  : selected ? alpha(theme.palette.primary.main, 0.08) : 'background.paper',
                border: lit ? 2 : 1,
                borderColor: lit || selected ? 'primary.main' : 'divider',
                opacity: !inMonth ? 0.45 : dim ? 0.4 : 1,
                transition: 'opacity .15s, background-color .15s',
                '&:hover': { borderColor: 'primary.light' },
              }}
            >
              <Typography
                variant="caption"
                sx={{
                  fontWeight: 700, px: isToday ? 0.75 : 0, borderRadius: 2,
                  bgcolor: isToday ? 'primary.main' : 'transparent',
                  color: isToday ? 'primary.contrastText' : 'text.secondary',
                }}
              >
                {date.getDate()}
              </Typography>
              {renderDay(date)}
            </Box>
          );
        })}
      </Box>
    </Box>
  );
}
