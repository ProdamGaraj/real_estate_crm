// src/components/common/FilterBar.tsx
//
// «Умные» фильтры: одна строка вместо блока на полэкрана.
//
// Панели фильтров занимали верх каждого раздела — на ноутбуке календари и
// дашборды уходили под нижний край экрана. Теперь в строке только главное
// поле (поиск), кнопка «Фильтры» с числом включённых отборов и сами
// включённые отборы метками — любую метку можно снять крестиком. Все поля
// открываются окном; отбор применяется сразу, по мере ввода, а в окне видно,
// сколько записей сейчас подходит.

import { useState, type ReactNode } from 'react';
import {
  Badge, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, Stack, Typography,
} from '@mui/material';
import TuneIcon from '@mui/icons-material/Tune';
import CloseIcon from '@mui/icons-material/Close';
import { useTranslation } from 'react-i18next';

export interface FilterChip {
  key: string;
  label: string;
  onDelete: () => void;
}

interface FilterBarProps {
  /** Главное поле — всегда на виду (обычно поиск по клиенту) */
  quick?: ReactNode;
  /** Остальные поля — в окне */
  children?: ReactNode;
  chips: FilterChip[];
  onReset: () => void;
  /** Сколько записей подходит под отбор — показывается в окне */
  resultCount?: number;
  /** Справа в строке: переключатели вида, выгрузка */
  actions?: ReactNode;
  /** Сразу после «Фильтры»: отбор по сотрудникам (PeopleFilter) */
  people?: ReactNode;
  title?: string;
}

export default function FilterBar({ quick, children, chips, onReset, resultCount, actions, people, title }: FilterBarProps) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);

  return (
    <>
      <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap sx={{ mb: 1.5 }}>
        {quick && <Box sx={{ flex: '1 1 260px', maxWidth: 420 }}>{quick}</Box>}
        {children && (
          <Badge badgeContent={chips.length} color="primary">
            <Button variant="outlined" startIcon={<TuneIcon />} onClick={() => setOpen(true)}>
              {t('filter_bar.filters')}
            </Button>
          </Badge>
        )}
        {people}
        {chips.map((chip) => (
          <Chip key={chip.key} label={chip.label} onDelete={chip.onDelete} size="small" color="primary" variant="outlined"
            sx={{ maxWidth: 320 }} />
        ))}
        {chips.length > 0 && <Button onClick={onReset}>{t('filter_bar.reset')}</Button>}
        <Box sx={{ flex: 1 }} />
        {actions}
      </Stack>

      {children && (
        <Dialog open={open} onClose={() => setOpen(false)} maxWidth="md" fullWidth>
          <DialogTitle sx={{ display: 'flex', alignItems: 'center', gap: 1, pr: 1 }}>
            <TuneIcon color="primary" />
            <Box sx={{ flex: 1 }}>{title || t('filter_bar.filters')}</Box>
            <IconButton onClick={() => setOpen(false)} aria-label={t('panel.close')}><CloseIcon /></IconButton>
          </DialogTitle>
          <DialogContent dividers>
            {/* Поля применяются сразу — окно можно закрыть в любой момент */}
            <Box sx={{ pt: 1 }}>{children}</Box>
          </DialogContent>
          <DialogActions sx={{ px: 3 }}>
            {resultCount !== undefined && (
              <Typography variant="body2" color="text.secondary" sx={{ mr: 'auto' }}>
                {t('filter_bar.found', { count: resultCount })}
              </Typography>
            )}
            <Button onClick={onReset} disabled={chips.length === 0}>{t('filter_bar.reset_all')}</Button>
            <Button variant="contained" onClick={() => setOpen(false)}>{t('filter_bar.done')}</Button>
          </DialogActions>
        </Dialog>
      )}
    </>
  );
}
