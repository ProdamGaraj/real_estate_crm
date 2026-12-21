// src/components/common/HighlightBar.tsx
//
// Фильтр подсветки для календарей. В отличие от обычного фильтра он ничего
// не прячет: календарь показывает весь месяц, а подходящие записи и дни
// выделяются, остальные гаснут. Так видно и «где этот клиент», и что
// вокруг него.

import type { ReactNode } from 'react';
import type { SxProps, Theme } from '@mui/material/styles';
import { Box, Button, Chip, InputAdornment, Stack, TextField } from '@mui/material';
import HighlightIcon from '@mui/icons-material/Highlight';
import { useTranslation } from 'react-i18next';

interface HighlightBarProps {
  search: string;
  onSearch: (value: string) => void;
  placeholder: string;
  /** Дополнительные отборы: исполнитель, статус… */
  children?: ReactNode;
  active: boolean;
  matchCount?: number;
  onClear: () => void;
  /** Чтобы поставить строку внутрь панели инструментов */
  sx?: SxProps<Theme>;
}

export default function HighlightBar({ search, onSearch, placeholder, children, active, matchCount, onClear, sx }: HighlightBarProps) {
  const { t } = useTranslation();
  return (
    // Без рамки и отдельной плашки: строка встаёт прямо над сеткой и не
    // съедает высоту экрана
    <Box sx={[{ mb: 1 }, ...(Array.isArray(sx) ? sx : [sx])]}>
      <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
        <TextField
          size="small"
          value={search}
          onChange={(event) => onSearch(event.target.value)}
          // Что делает поле — подписью на рамке, по чему ищет — подсказкой внутри:
          // одна длинная подсказка в узком поле обрезалась («Подсветить дни к…»)
          label={t('highlight.label')}
          placeholder={placeholder}
          // Шрифт помельче, чтобы подсказка помещалась и в узком поле
          sx={{ minWidth: 180, flex: '1 1 260px', maxWidth: 420, '& .MuiInputBase-input': { fontSize: 14 } }}
          slotProps={{
            input: {
              startAdornment: (
                <InputAdornment position="start"><HighlightIcon fontSize="small" color={active ? 'primary' : 'disabled'} /></InputAdornment>
              ),
            },
          }}
        />
        {children}
        <Box sx={{ flex: 1 }} />
        {active && (
          <>
            {matchCount !== undefined && (
              <Chip color={matchCount ? 'primary' : 'default'} label={t('highlight.found', { count: matchCount })} />
            )}
            <Button onClick={onClear}>{t('highlight.clear')}</Button>
          </>
        )}
      </Stack>
    </Box>
  );
}
