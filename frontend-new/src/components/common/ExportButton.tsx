// src/components/common/ExportButton.tsx
//
// Кнопка «Excel» в строке фильтров раздела и окно выгрузки.
//
// В окне — какие фильтры попадут в файл, столбцы (галочки и порядок
// стрелками) и сводные листы. Выбор запоминается в браузере отдельно для
// каждого раздела: настроив выгрузку звонков один раз, сотрудник дальше
// просто нажимает «Скачать».

import { useEffect, useMemo, useState } from 'react';
import {
  Alert, Box, Button, Checkbox, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle,
  Divider, FormControlLabel, IconButton, Stack, Tooltip, Typography,
} from '@mui/material';
import FileDownloadIcon from '@mui/icons-material/FileDownload';
import ArrowUpwardIcon from '@mui/icons-material/ArrowUpward';
import ArrowDownwardIcon from '@mui/icons-material/ArrowDownward';
import CloseIcon from '@mui/icons-material/Close';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { downloadTable, getExportOptions, type ExportChoice, type ExportOption } from '../../api/tableExport';
import { useAuthStore } from '../../store/authStore';
import { hasPermission, type ResourceType } from '../../utils/permissions';
import type { FilterChip } from './FilterBar';

interface ExportButtonProps {
  /** Раздел прав: кнопка видна, только если в нём есть «Выгрузка в Excel» */
  resource: ResourceType;
  /** Адрес списка, например '/calls/' */
  endpoint: string;
  /** Фильтры раздела — ровно те, с которыми запрашивается список */
  filters: object;
  /** Ключ для запоминания выбора, например 'calls' */
  storageKey: string;
  /** Метки включённых отборов — показываются в окне, чтобы было видно, что попадёт в файл */
  chips?: FilterChip[];
  /** Строка поиска, если она не входит в метки */
  search?: string;
}

const STORAGE_PREFIX = 'crm.export.';

function loadChoice(storageKey: string): ExportChoice | null {
  try {
    const raw = localStorage.getItem(STORAGE_PREFIX + storageKey);
    return raw ? JSON.parse(raw) as ExportChoice : null;
  } catch {
    return null;
  }
}

/** Порядок: сначала сохранённые столбцы в сохранённом порядке, затем остальные как на сервере */
function initialState(columns: ExportOption[], saved: ExportChoice | null) {
  const known = new Set(columns.map((column) => column.key));
  const savedColumns = (saved?.columns ?? []).filter((key) => known.has(key));
  const selected = savedColumns.length ? savedColumns : columns.filter((column) => column.default).map((column) => column.key);
  const order = [...selected, ...columns.map((column) => column.key).filter((key) => !selected.includes(key))];
  return { order, selected: new Set(selected) };
}

export default function ExportButton(props: ExportButtonProps) {
  const { user } = useAuthStore();
  // Без права сервер файл не отдаст — и предлагать его незачем
  return hasPermission(user, 'EXPORT', props.resource) ? <ExportDialogButton {...props} /> : null;
}

function ExportDialogButton({ endpoint, filters, storageKey, chips = [], search }: ExportButtonProps) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language.slice(0, 2);
  const [open, setOpen] = useState(false);
  const [order, setOrder] = useState<string[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [summaries, setSummaries] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { data: options, isLoading, isError } = useQuery({
    queryKey: ['export-options', endpoint, lang],
    queryFn: () => getExportOptions(endpoint, lang),
    enabled: open,
    staleTime: Infinity,
  });

  // Как только пришёл список столбцов — подставляем сохранённый выбор
  useEffect(() => {
    if (!options || !open) return;
    const saved = loadChoice(storageKey);
    const state = initialState(options.columns, saved);
    setOrder(state.order);
    setSelected(state.selected);
    const knownSummaries = new Set(options.summaries.map((summary) => summary.key));
    setSummaries(new Set((saved?.summaries ?? []).filter((key) => knownSummaries.has(key))));
  }, [options, open, storageKey]);

  const titles = useMemo(
    () => new Map((options?.columns ?? []).map((column) => [column.key, column.title])),
    [options],
  );

  const toggle = (key: string) => setSelected((current) => {
    const next = new Set(current);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });
  const move = (index: number, delta: number) => setOrder((current) => {
    const next = [...current];
    const target = index + delta;
    if (target < 0 || target >= next.length) return current;
    [next[index], next[target]] = [next[target], next[index]];
    return next;
  });
  const toggleSummary = (key: string) => setSummaries((current) => {
    const next = new Set(current);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });
  const resetToDefault = () => {
    if (!options) return;
    const state = initialState(options.columns, null);
    setOrder(state.order);
    setSelected(state.selected);
  };

  const download = async () => {
    const choice: ExportChoice = {
      columns: order.filter((key) => selected.has(key)),
      summaries: (options?.summaries ?? []).map((summary) => summary.key).filter((key) => summaries.has(key)),
    };
    setBusy(true);
    setError(null);
    try {
      localStorage.setItem(STORAGE_PREFIX + storageKey, JSON.stringify(choice));
      await downloadTable(endpoint, filters, choice, lang, storageKey);
      setOpen(false);
    } catch {
      setError(t('export.error'));
    } finally {
      setBusy(false);
    }
  };

  const filterLabels = [
    ...(search ? [`${t('common.search')}: ${search}`] : []),
    ...chips.map((chip) => chip.label),
  ];

  return (
    <>
      <Button variant="outlined" startIcon={<FileDownloadIcon />} onClick={() => setOpen(true)}>
        {t('export.button')}
      </Button>

      <Dialog open={open} onClose={() => !busy && setOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle sx={{ display: 'flex', alignItems: 'center', gap: 1, pr: 1 }}>
          <FileDownloadIcon color="primary" />
          <Box sx={{ flex: 1 }}>{t('export.title')}</Box>
          <IconButton onClick={() => setOpen(false)} aria-label={t('panel.close')} disabled={busy}><CloseIcon /></IconButton>
        </DialogTitle>
        <DialogContent dividers>
          {/* Что попадёт в файл: фильтры раздела действуют и на выгрузку */}
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
            {filterLabels.length ? t('export.filters_note') : t('export.no_filters')}
          </Typography>
          {filterLabels.length > 0 && (
            <Stack direction="row" spacing={0.75} flexWrap="wrap" useFlexGap sx={{ mb: 2 }}>
              {filterLabels.map((label) => <Chip key={label} label={label} size="small" color="primary" variant="outlined" />)}
            </Stack>
          )}

          {isLoading && <Box sx={{ display: 'flex', justifyContent: 'center', py: 3 }}><CircularProgress size={28} /></Box>}
          {isError && <Alert severity="error">{t('export.error')}</Alert>}

          {options && (
            <>
              <Stack direction="row" alignItems="baseline" spacing={1} sx={{ mb: 0.5 }}>
                <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>{t('export.columns')}</Typography>
                <Typography variant="caption" color="text.secondary" sx={{ flex: 1 }}>{t('export.columns_hint')}</Typography>
                <Button size="small" onClick={() => setSelected(new Set(order))}>{t('export.select_all')}</Button>
                <Button size="small" onClick={resetToDefault}>{t('export.select_default')}</Button>
              </Stack>
              <Box sx={{ border: 1, borderColor: 'divider', borderRadius: 2, maxHeight: 320, overflowY: 'auto', mb: 2 }}>
                {order.map((key, index) => (
                  <Stack key={key} direction="row" alignItems="center"
                    sx={{ px: 1, '&:not(:last-of-type)': { borderBottom: 1, borderColor: 'divider' },
                      opacity: selected.has(key) ? 1 : 0.6 }}>
                    <FormControlLabel
                      sx={{ flex: 1, mr: 0 }}
                      control={<Checkbox size="small" checked={selected.has(key)} onChange={() => toggle(key)} />}
                      label={<Typography variant="body2">{titles.get(key) ?? key}</Typography>}
                    />
                    <Tooltip title={t('export.move_up')}>
                      <span>
                        <IconButton size="small" disabled={index === 0} onClick={() => move(index, -1)}
                          aria-label={t('export.move_up')}><ArrowUpwardIcon fontSize="inherit" /></IconButton>
                      </span>
                    </Tooltip>
                    <Tooltip title={t('export.move_down')}>
                      <span>
                        <IconButton size="small" disabled={index === order.length - 1} onClick={() => move(index, 1)}
                          aria-label={t('export.move_down')}><ArrowDownwardIcon fontSize="inherit" /></IconButton>
                      </span>
                    </Tooltip>
                  </Stack>
                ))}
              </Box>

              {options.summaries.length > 0 && (
                <>
                  <Divider sx={{ mb: 1.5 }} />
                  <Stack direction="row" alignItems="baseline" spacing={1} sx={{ mb: 0.5 }}>
                    <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>{t('export.summaries')}</Typography>
                    <Typography variant="caption" color="text.secondary">{t('export.summaries_hint')}</Typography>
                  </Stack>
                  <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' } }}>
                    {options.summaries.map((summary) => (
                      <FormControlLabel key={summary.key}
                        control={<Checkbox size="small" checked={summaries.has(summary.key)} onChange={() => toggleSummary(summary.key)} />}
                        label={<Typography variant="body2">{summary.title}</Typography>}
                      />
                    ))}
                  </Box>
                </>
              )}
            </>
          )}
          {error && <Alert severity="error" sx={{ mt: 2 }}>{error}</Alert>}
        </DialogContent>
        <DialogActions sx={{ px: 3 }}>
          <Typography variant="body2" color="text.secondary" sx={{ mr: 'auto' }}>
            {selected.size ? t('export.selected_count', { count: selected.size }) : t('export.need_column')}
          </Typography>
          <Button onClick={() => setOpen(false)} disabled={busy}>{t('common.cancel')}</Button>
          <Button variant="contained" onClick={download} disabled={busy || !options || selected.size === 0}
            startIcon={busy ? <CircularProgress size={16} color="inherit" /> : <FileDownloadIcon />}>
            {t('export.download')}
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
}
