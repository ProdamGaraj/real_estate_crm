// real_estate_crm/frontend-new/src/components/reports/ConversionReport.tsx

/**
 * Отчёт «Конверсия»: плитки итогов, конверсии и таблица по менеджерам —
 * по образцу экрана MemorCRM, который прислал заказчик. Каждое число
 * открывает список записей, из которых оно сложилось.
 */

import { useState } from 'react';
import {
  Alert, Box, Button, Chip, CircularProgress, LinearProgress, Paper, Table, TableBody, TableCell, TableContainer,
  TableHead, TableRow, Tooltip, Typography,
} from '@mui/material';
import { Settings as SettingsIcon } from '@mui/icons-material';
import { alpha, useTheme } from '@mui/material/styles';
import { useTranslation } from 'react-i18next';

import type { ConversionReport as Report, ConversionRow, ConversionThreshold } from '../../api/conversion';
import {
  ConversionToolbar, ItemsDialog, NumberLink, useConversionReport, type ItemsRequest,
} from './conversionShared';
import ConversionThresholdsDialog from './ConversionThresholdsDialog';

// Рост этих показателей — не успех, а наоборот
const LESS_IS_BETTER = new Set(['junk', 'unprocessed']);
const TILE_COLORS: Record<string, string> = {
  leads: '#7c6ae0', qualified: '#3b7ddd', junk: '#8a8a8a', unprocessed: '#d64545', dialed: '#4a8fc7',
  dialed_contact: '#00897b', visits: '#d97706', repeat_visits: '#a0522d', sales: '#2e7d32', talk_minutes: '#8e24aa',
};

type RatioColor = 'success' | 'warning' | 'error' | 'info' | 'default';

function ratioColor(value: number | null | undefined, thresholds: ConversionThreshold): RatioColor {
  // Ноль — серым, как в MemorCRM: чаще всего считать ещё нечего
  if (!value) return 'default';
  // Больше 100% — числитель пришёл не только из знаменателя (сделка без заявки
  // или встречи в CRM): это не успех, а повод разобраться
  if (value > 100) return 'info';
  if (value >= thresholds.good) return 'success';
  return value >= thresholds.warn ? 'warning' : 'error';
}

/** Насколько изменилось против прошлого отрезка; у долей — в процентных пунктах */
function Delta({ now, before, metric, points }: {
  now: number | null | undefined; before: number | null | undefined; metric?: string; points?: boolean;
}) {
  const { t, i18n } = useTranslation();
  if (now === null || now === undefined || before === null || before === undefined) return null;
  const diff = Math.round((now - before) * 10) / 10;
  const good = metric && LESS_IS_BETTER.has(metric) ? diff < 0 : diff > 0;
  const number = (value: number) => value.toLocaleString(i18n.language, { maximumFractionDigits: 1 });
  const unit = points ? ` ${t('conversion.points')}` : '';
  return (
    <Tooltip title={t('conversion.was', { value: `${number(before)}${points ? '%' : ''}` })}>
      <Typography component="span" variant="caption" sx={{
        display: 'block', lineHeight: 1.4, fontWeight: 500, whiteSpace: 'nowrap',
        color: diff === 0 ? 'text.disabled' : good ? 'success.main' : 'error.main',
      }}>
        {diff === 0 ? '=' : `${diff > 0 ? '+' : '−'}${number(Math.abs(diff))}${unit}`}
      </Typography>
    </Tooltip>
  );
}

const percent = (value: number | null | undefined, lang: string) =>
  value === null || value === undefined ? '0%' : `${value.toLocaleString(lang, { maximumFractionDigits: 1 })}%`;

export default function ConversionReport() {
  const { t, i18n } = useTranslation();
  const theme = useTheme();
  const report = useConversionReport('conversion');
  const [items, setItems] = useState<ItemsRequest | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const data = report.data as Report | undefined;

  const metrics = (data?.conversion_columns ?? []).flatMap((key) => data?.metrics.filter((m) => m.key === key) ?? []);
  const title = (key: string) => data?.metrics.find((m) => m.key === key)?.title ?? key;
  const open = (key: string, row?: ConversionRow) => setItems({
    metric: key,
    title: title(key),
    user: row ? row.user : undefined,
    person: row?.name,
  });

  return (
    <Box>
      <ConversionToolbar report={data} params={report.params} setParams={report.setParams}
        people={report.people} setPeople={report.setPeople} kind="conversion"
        actions={data?.can_edit_thresholds && data.ratios.length > 0 && (
          <Button size="small" variant="outlined" startIcon={<SettingsIcon />} onClick={() => setSettingsOpen(true)}>
            {t('conversion.settings')}
          </Button>
        )} />

      {report.isError && <Alert severity="error" sx={{ mb: 2 }}>{t('common.error')}</Alert>}
      {!data && report.ready && <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}><CircularProgress /></Box>}

      {data && (
        <Box sx={{ opacity: report.isFetching ? 0.6 : 1, transition: 'opacity .2s' }}>
          {/* Плитки итогов */}
          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: 1.5, mb: 2 }}>
            {metrics.map((metric) => {
              const color = TILE_COLORS[metric.key] || theme.palette.primary.main;
              const value = data.totals[metric.key] ?? 0;
              return (
                <Tooltip key={metric.key} title={metric.hint} disableHoverListener={!metric.hint}>
                  <Paper
                    variant="outlined" onClick={value ? () => open(metric.key) : undefined}
                    sx={{
                      p: 1.5, bgcolor: alpha(color, theme.palette.mode === 'dark' ? 0.18 : 0.08),
                      borderColor: alpha(color, 0.25), cursor: value ? 'pointer' : 'default',
                      '&:hover': value ? { borderColor: color } : undefined,
                    }}
                  >
                    <Typography variant="h5" sx={{ fontWeight: 700, color, lineHeight: 1.2 }}>
                      {value.toLocaleString(i18n.language)}
                    </Typography>
                    <Typography variant="body2" sx={{ color }}>{metric.title}</Typography>
                    {data.compare && <Delta now={value} before={data.compare.values[metric.key]} metric={metric.key} />}
                  </Paper>
                </Tooltip>
              );
            })}
          </Box>

          {/* Конверсии */}
          {data.ratios.length > 0 && (
            <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', gap: 1.5, mb: 3 }}>
              {data.ratios.map((ratio) => {
                const value = data.total_ratios[ratio.key];
                const color = ratioColor(value, ratio.thresholds);
                return (
                  <Tooltip key={ratio.key} title={(value ?? 0) > 100 ? t('conversion.over_100') : ''}>
                  <Paper variant="outlined" sx={{ p: 2 }}>
                    <Typography variant="subtitle2" fontWeight={700}>{ratio.title}</Typography>
                    <Typography variant="caption" color="text.secondary">{ratio.formula}</Typography>
                    <Typography variant="h4" sx={{
                      fontWeight: 700, my: 1,
                      color: color === 'default' ? 'text.disabled' : `${color}.main`,
                    }}>
                      {percent(value, i18n.language)}
                    </Typography>
                    {data.compare && <Delta now={value} before={data.compare.ratios[ratio.key]} points />}
                    <LinearProgress
                      variant="determinate" value={Math.min(100, value ?? 0)}
                      color={color === 'default' ? 'inherit' : color} sx={{ height: 6, borderRadius: 3 }}
                    />
                  </Paper>
                  </Tooltip>
                );
              })}
            </Box>
          )}

          {/* Таблица по менеджерам */}
          <Typography variant="subtitle1" fontWeight={700}>{t('conversion.by_managers')}</Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>{t('conversion.by_managers_hint')}</Typography>
          {data.rows.length === 0 ? (
            <Typography color="text.secondary" sx={{ py: 3 }}>{t('conversion.no_data')}</Typography>
          ) : (
            <TableContainer component={Paper} variant="outlined">
              <Table size="small" sx={{ '& td, & th': { whiteSpace: 'nowrap' } }}>
                <TableHead>
                  <TableRow>
                    <TableCell sx={{ position: 'sticky', left: 0, bgcolor: 'background.paper', zIndex: 2 }}>
                      {t('conversion.manager')}
                    </TableCell>
                    {metrics.map((m) => (
                      <TableCell key={m.key} align="right">
                        <Tooltip title={m.hint} disableHoverListener={!m.hint}><span>{m.title}</span></Tooltip>
                      </TableCell>
                    ))}
                    {data.ratios.map((r) => (
                      <TableCell key={r.key} align="right">
                        <Tooltip title={r.formula}><span>{r.title}</span></Tooltip>
                      </TableCell>
                    ))}
                  </TableRow>
                </TableHead>
                <TableBody>
                  {data.rows.map((row) => (
                    <TableRow key={row.user ?? 'none'} hover>
                      <TableCell sx={{ position: 'sticky', left: 0, bgcolor: 'background.paper', zIndex: 1, fontWeight: 500 }}>
                        {row.name}
                      </TableCell>
                      {metrics.map((m) => (
                        <TableCell key={m.key} align="right">
                          <NumberLink value={row.values[m.key] ?? 0} onClick={() => open(m.key, row)} />
                          {row.previous && <Delta now={row.values[m.key] ?? 0} before={row.previous.values[m.key]} metric={m.key} />}
                        </TableCell>
                      ))}
                      {data.ratios.map((r) => (
                        <TableCell key={r.key} align="right">
                          <Tooltip title={(row.ratios[r.key] ?? 0) > 100 ? t('conversion.over_100') : ''}>
                            <Chip size="small" variant="outlined" color={ratioColor(row.ratios[r.key], r.thresholds)}
                              label={percent(row.ratios[r.key], i18n.language)} />
                          </Tooltip>
                          {row.previous && <Delta now={row.ratios[r.key]} before={row.previous.ratios[r.key]} points />}
                        </TableCell>
                      ))}
                    </TableRow>
                  ))}
                  <TableRow sx={{ '& td': { fontWeight: 700, borderTop: 2, borderColor: 'divider' } }}>
                    <TableCell sx={{ position: 'sticky', left: 0, bgcolor: 'background.paper', zIndex: 1 }}>
                      {t('conversion.total')}
                    </TableCell>
                    {metrics.map((m) => (
                      <TableCell key={m.key} align="right">
                        <NumberLink bold value={data.totals[m.key] ?? 0} onClick={() => open(m.key)} />
                        {data.compare && <Delta now={data.totals[m.key] ?? 0} before={data.compare.values[m.key]} metric={m.key} />}
                      </TableCell>
                    ))}
                    {data.ratios.map((r) => (
                      <TableCell key={r.key} align="right">
                        {percent(data.total_ratios[r.key], i18n.language)}
                        {data.compare && <Delta now={data.total_ratios[r.key]} before={data.compare.ratios[r.key]} points />}
                      </TableCell>
                    ))}
                  </TableRow>
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </Box>
      )}

      {settingsOpen && data && <ConversionThresholdsDialog ratios={data.ratios} onClose={() => setSettingsOpen(false)} />}
      {items && <ItemsDialog request={items} params={report.params} onClose={() => setItems(null)} />}
    </Box>
  );
}
