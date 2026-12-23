/* eslint-disable react-refresh/only-export-components -- общие хук, константы и компоненты отчётов конверсии */
// real_estate_crm/frontend-new/src/components/reports/conversionShared.tsx

/**
 * Общее для отчётов «Конверсия» и «Звонки сотрудников»: период и сотрудники
 * (одни на оба отчёта и запоминаются на время сеанса), выгрузка в Excel,
 * число-ссылка и окно со списком записей за числом.
 *
 * Заказчик: «при нажатии на цифры должен открываться список — например,
 * нажал на „визит“ — список людей, которые пришли в офис».
 */

import { useCallback, useEffect, useState } from 'react';
import {
  Alert, Box, Button, CircularProgress, Dialog, DialogContent, DialogTitle, FormControl, IconButton,
  InputLabel, MenuItem, Select, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography,
} from '@mui/material';
import { Close as CloseIcon, FileDownload as DownloadIcon } from '@mui/icons-material';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';

import {
  downloadConversion, getConversionItems, getConversionReport, hms,
  type ConversionParams, type ConversionReport,
} from '../../api/conversion';
import { formatDate, formatDateTime } from '../../utils/dateLocale';
import LocalizedDateField from '../common/LocalizedDateField';
import PeopleFilter from '../common/PeopleFilter';

const STORAGE_KEY = 'crm.reports.conversion';

function readParams(): ConversionParams {
  try {
    const saved = JSON.parse(sessionStorage.getItem(STORAGE_KEY) || 'null');
    if (saved && typeof saved.period === 'string') {
      return { period: saved.period, from: saved.from, to: saved.to, compare: saved.compare };
    }
  } catch { /* испорченная запись — начинаем с месяца */ }
  return { period: 'month' };
}

/**
 * Период и сотрудники отчёта; запрос — только когда свой период задан полностью.
 * Сравнивает только «Конверсия»: звонкам второй расчёт не нужен.
 */
export function useConversionReport(kind: 'conversion' | 'calls') {
  const { i18n } = useTranslation();
  const [params, setParams] = useState<ConversionParams>(readParams);
  const [people, setPeople] = useState<string[]>([]);

  useEffect(() => {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify({
      period: params.period, from: params.from, to: params.to, compare: params.compare,
    }));
  }, [params]);

  const full: ConversionParams = {
    ...params, people: people.join(',') || undefined, compare: kind === 'conversion' ? params.compare : undefined,
  };
  const ready = params.period !== 'custom' || Boolean(params.from && params.to);
  const query = useQuery({
    queryKey: ['conversionReport', full, i18n.language],
    queryFn: () => getConversionReport(full, i18n.language),
    enabled: ready,
    placeholderData: (previous) => previous,
  });
  const changePeople = useCallback((value: string[]) => setPeople(value), []);
  const changeParams = useCallback(
    (patch: Partial<ConversionParams>) => setParams((current) => ({ ...current, ...patch })), []);
  return { params: full, setParams: changeParams, people, setPeople: changePeople, ready, ...query };
}

interface ToolbarProps {
  report: ConversionReport | undefined;
  params: ConversionParams;
  setParams: (patch: Partial<ConversionParams>) => void;
  people: string[];
  setPeople: (value: string[]) => void;
  kind: 'conversion' | 'calls';
  /** Кнопки рядом с выгрузкой */
  actions?: React.ReactNode;
}

export function ConversionToolbar({ report, params, setParams, people, setPeople, kind, actions }: ToolbarProps) {
  const { t, i18n } = useTranslation();
  const [downloading, setDownloading] = useState(false);
  const range = report?.period;

  const download = async () => {
    setDownloading(true);
    try {
      await downloadConversion(params, kind, i18n.language);
    } finally {
      setDownloading(false);
    }
  };

  return (
    <Box sx={{ mb: 2 }}>
      <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'center', flexWrap: 'wrap' }}>
        <FormControl size="small" sx={{ minWidth: 190 }}>
          <InputLabel>{t('report_builder.period')}</InputLabel>
          <Select label={t('report_builder.period')} value={params.period}
            onChange={(event) => setParams({ period: String(event.target.value) })}>
            {(report?.periods ?? [{ key: params.period, title: '…' }]).map((p) => (
              <MenuItem key={p.key} value={p.key}>{p.title}</MenuItem>
            ))}
          </Select>
        </FormControl>
        {params.period === 'custom' && (
          <>
            <Box sx={{ width: 170 }}>
              <LocalizedDateField label={t('report_builder.from')} value={params.from || null}
                onChange={(value) => setParams({ from: value })} />
            </Box>
            <Box sx={{ width: 170 }}>
              <LocalizedDateField label={t('report_builder.to')} value={params.to || null}
                onChange={(value) => setParams({ to: value })} />
            </Box>
          </>
        )}
        {kind === 'conversion' && (
          <FormControl size="small" sx={{ minWidth: 210 }}>
            <InputLabel>{t('conversion.compare')}</InputLabel>
            {/* «За всё время» сравнивать не с чем */}
            <Select label={t('conversion.compare')} disabled={params.period === 'all'}
              value={(params.period !== 'all' && params.compare) || 'none'}
              onChange={(event) => setParams({ compare: String(event.target.value) })}>
              {(report?.compare_options ?? [{ key: params.compare || 'none', title: '…' }]).map((option) => (
                <MenuItem key={option.key} value={option.key}>{option.title}</MenuItem>
              ))}
            </Select>
          </FormControl>
        )}
        <PeopleFilter label={t('conversion.managers')} options={report?.people ?? []} value={people}
          onChange={setPeople} storageKey="reports.conversion" />
        <Box sx={{ flexGrow: 1 }} />
        {actions}
        <Button size="small" variant="outlined" startIcon={downloading ? <CircularProgress size={16} /> : <DownloadIcon />}
          onClick={download} disabled={!report || downloading}>
          Excel
        </Button>
      </Box>
      {range && (range.from || range.to) && (
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          {formatDate(range.from, i18n.language) || '…'} – {formatDate(range.to, i18n.language) || '…'}
          {report?.compare && ` · ${t('conversion.compared_with', {
            from: formatDate(report.compare.from, i18n.language), to: formatDate(report.compare.to, i18n.language),
          })}`}
        </Typography>
      )}
    </Box>
  );
}

/** Число, за которым есть список: подчёркнуто пунктиром; ноль — просто текст */
export function NumberLink({ value, onClick, color, bold }: {
  value: number | string; onClick?: () => void; color?: string; bold?: boolean;
}) {
  const empty = !value || value === '0';
  if (empty || !onClick) {
    return <Box component="span" sx={{ color: empty ? 'text.disabled' : color, fontWeight: bold ? 700 : undefined }}>{value || 0}</Box>;
  }
  return (
    <Box
      component="button" type="button" onClick={onClick}
      sx={{
        all: 'unset', cursor: 'pointer', color: color || 'primary.main', fontWeight: bold ? 700 : 500,
        borderBottom: '1px dashed currentColor', lineHeight: 1.3,
        '&:hover': { opacity: 0.75 }, '&:focus-visible': { outline: '2px solid', outlineOffset: 2 },
      }}
    >
      {value}
    </Box>
  );
}

export interface ItemsRequest {
  metric: string;
  title: string;
  /** число — сотрудник, null — без ответственного, undefined — весь отбор */
  user?: number | null;
  person?: string;
}

export function ItemsDialog({ request, params, onClose }: {
  request: ItemsRequest; params: ConversionParams; onClose: () => void;
}) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const { data, isLoading, isError } = useQuery({
    queryKey: ['conversionItems', params, request.metric, request.user, i18n.language],
    queryFn: () => getConversionItems(params, request.metric, request.user, i18n.language),
  });
  const isCall = data?.source === 'calls';
  const dateOnly = data?.source === 'sales';

  return (
    <Dialog open onClose={onClose} maxWidth="md" fullWidth>
      <DialogTitle sx={{ pr: 6 }}>
        {request.title}{request.person ? ` · ${request.person}` : ''}
        {data && (
          <Typography variant="body2" color="text.secondary">
            {data.truncated
              ? t('conversion.items_truncated', { shown: data.rows.length, count: data.total })
              : t('conversion.items_count', { count: data.total })}
            {data.rows.some((row) => row.link) ? ` · ${t('conversion.open_hint')}` : ''}
          </Typography>
        )}
        <IconButton onClick={onClose} sx={{ position: 'absolute', right: 8, top: 8 }} aria-label={t('common.close')}>
          <CloseIcon />
        </IconButton>
      </DialogTitle>
      <DialogContent dividers sx={{ p: 0 }}>
        {isLoading && <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}><CircularProgress /></Box>}
        {isError && <Alert severity="error" sx={{ m: 2 }}>{t('common.error')}</Alert>}
        {data && data.rows.length === 0 && (
          <Typography color="text.secondary" sx={{ p: 3 }}>{t('conversion.no_data')}</Typography>
        )}
        {data && data.rows.length > 0 && (
          <TableContainer>
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  <TableCell>{t('conversion.col_date')}</TableCell>
                  <TableCell>{t('conversion.col_client')}</TableCell>
                  <TableCell>{t('conversion.col_phone')}</TableCell>
                  <TableCell>{t('conversion.col_person')}</TableCell>
                  <TableCell>{t('conversion.col_details')}</TableCell>
                  {isCall && <TableCell align="right">{t('conversion.col_duration')}</TableCell>}
                </TableRow>
              </TableHead>
              <TableBody>
                {data.rows.map((row) => (
                  <TableRow
                    key={row.id} hover={Boolean(row.link)}
                    onClick={row.link ? () => { onClose(); navigate(row.link as string); } : undefined}
                    sx={{ cursor: row.link ? 'pointer' : 'default' }}
                  >
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>
                      {dateOnly ? formatDate(row.date, i18n.language) : formatDateTime(row.date, i18n.language)}
                    </TableCell>
                    <TableCell>{row.client || '—'}</TableCell>
                    <TableCell sx={{ whiteSpace: 'nowrap' }}>{row.phone || '—'}</TableCell>
                    <TableCell>{row.person || '—'}</TableCell>
                    <TableCell>{row.status || '—'}</TableCell>
                    {isCall && <TableCell align="right" sx={{ fontVariantNumeric: 'tabular-nums' }}>{hms(row.duration_sec)}</TableCell>}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        )}
      </DialogContent>
    </Dialog>
  );
}
