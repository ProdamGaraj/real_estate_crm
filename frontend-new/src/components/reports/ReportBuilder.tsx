// src/components/reports/ReportBuilder.tsx
//
// Отчёты на данных дашборда: слева — быстрые отчёты по разделам, справа —
// параметры и таблица. Любой набор данных дашборда, любой разрез строк и
// (по желанию) столбцов, период, проект; кнопка Excel выгружает ровно то,
// что в таблице. Права — как на дашборде, ширина выборки — по праву «Отчёты».

import { useEffect, useMemo, useState } from 'react';
import {
  Alert, Box, Button, CircularProgress, FormControl, Grid, InputLabel, LinearProgress, List, ListItemButton,
  ListItemText, ListSubheader, MenuItem, Paper, Select, Stack, Table, TableBody, TableCell, TableContainer,
  TableHead, TableRow, Typography,
} from '@mui/material';
import FileDownloadIcon from '@mui/icons-material/FileDownload';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import {
  downloadReport, getReportCatalog, getReportTable, type QuickReport, type ReportCatalog, type ReportParams,
} from '../../api/reportBuilder';
import type { CatalogDataset } from '../../api/dashboards';
import { formatValue } from '../dashboard/dashboardUtils';
import LocalizedDateField from '../common/LocalizedDateField';

/** Разрез строк по умолчанию: менеджер, если он есть в наборе, иначе первый */
const defaultGroup = (dataset: CatalogDataset) =>
  dataset.dimensions.find((d) => ['manager', 'employee', 'assignee', 'executor'].includes(d.key))?.key
  ?? dataset.dimensions[0]?.key ?? null;

const paramsOf = (report: QuickReport): ReportParams => ({
  dataset: report.dataset, group_by: report.group_by, split: report.split, measure: report.measure,
  period: report.period, date_field: report.date_field,
});

export default function ReportBuilder() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language.slice(0, 2);
  const [params, setParams] = useState<ReportParams | null>(null);
  const [quickKey, setQuickKey] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [downloadError, setDownloadError] = useState(false);

  const { data: catalog, isLoading, isError } = useQuery<ReportCatalog>({
    queryKey: ['report-catalog', lang],
    queryFn: () => getReportCatalog(lang),
  });

  // Первый быстрый отчёт — сразу, чтобы раздел не открывался пустым
  useEffect(() => {
    if (catalog && !params && catalog.quick.length) {
      setParams(paramsOf(catalog.quick[0]));
      setQuickKey(catalog.quick[0].key);
    }
  }, [catalog, params]);

  const dataset = catalog?.datasets.find((d) => d.key === params?.dataset);
  const ready = Boolean(params && dataset && (params.period !== 'custom' || (params.from && params.to)));
  const { data: table, isFetching, isError: tableError } = useQuery({
    queryKey: ['report-table', params, lang],
    queryFn: () => getReportTable(params as ReportParams, lang),
    enabled: ready,
    placeholderData: keepPreviousData,
  });

  const quickBySection = useMemo(() => {
    const groups = new Map<string, QuickReport[]>();
    for (const report of catalog?.quick ?? []) {
      const section = catalog?.datasets.find((d) => d.key === report.dataset)?.section ?? '';
      groups.set(section, [...(groups.get(section) ?? []), report]);
    }
    return groups;
  }, [catalog]);

  if (isLoading) return <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}><CircularProgress /></Box>;
  if (isError || !catalog) return <Alert severity="error">{t('errors.load_error')}</Alert>;
  if (!catalog.datasets.length) return <Alert severity="info">{t('report_builder.no_data')}</Alert>;

  // Любая правка параметров — уже свой отчёт, а не быстрый
  const change = (patch: Partial<ReportParams>) => {
    setQuickKey(null);
    setParams((current) => (current ? { ...current, ...patch } : current));
  };
  const chooseDataset = (key: string) => {
    const next = catalog.datasets.find((d) => d.key === key);
    if (!next) return;
    setQuickKey(null);
    setParams({ dataset: key, group_by: defaultGroup(next), split: null, measure: null, period: params?.period ?? 'month',
      from: params?.from, to: params?.to, project: params?.project });
  };

  const quick = catalog.quick.find((report) => report.key === quickKey);
  const dimensionTitle = (key: string | null | undefined) => dataset?.dimensions.find((d) => d.key === key)?.title;
  const title = quick?.title ?? [
    dataset?.title,
    params?.group_by ? dimensionTitle(params.group_by) : null,
    params?.split ? dimensionTitle(params.split) : null,
  ].filter(Boolean).join(' · ');

  const download = async () => {
    if (!params) return;
    setBusy(true);
    setDownloadError(false);
    try {
      await downloadReport(params, title, lang);
    } catch {
      setDownloadError(true);
    } finally {
      setBusy(false);
    }
  };

  const sectionTitle = (key: string) => catalog.sections.find((s) => s.key === key)?.title ?? key;
  const periodTitle = (key: string) => catalog.periods.find((p) => p.key === key)?.title ?? key;
  const columnTitle = (column: { title: string; kind: string }) =>
    (column.kind === 'money' ? `${column.title}, ${table?.currency ?? catalog.currency}` : column.title);

  return (
    <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems="flex-start">
      {/* Быстрые отчёты по разделам */}
      <Paper variant="outlined" sx={{ width: { xs: '100%', md: 290 }, flexShrink: 0, maxHeight: { md: 'calc(100vh - 230px)' },
        overflowY: 'auto' }}>
        <List dense disablePadding>
          {[...quickBySection.entries()].map(([section, reports]) => (
            <li key={section}>
              <ul style={{ padding: 0 }}>
                <ListSubheader sx={{ lineHeight: '32px', fontWeight: 700 }}>{sectionTitle(section)}</ListSubheader>
                {reports.map((report) => (
                  <ListItemButton key={report.key} selected={report.key === quickKey}
                    onClick={() => { setParams({ ...paramsOf(report), project: params?.project }); setQuickKey(report.key); }}>
                    <ListItemText primary={report.title} />
                  </ListItemButton>
                ))}
              </ul>
            </li>
          ))}
        </List>
      </Paper>

      <Box sx={{ flex: 1, minWidth: 0, width: '100%' }}>
        {/* Параметры отчёта */}
        <Grid container spacing={2} sx={{ mb: 2 }}>
          <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
            <FormControl fullWidth size="small">
              <InputLabel>{t('report_builder.dataset')}</InputLabel>
              <Select label={t('report_builder.dataset')} value={params?.dataset ?? ''}
                onChange={(event) => chooseDataset(String(event.target.value))}>
                {catalog.sections.flatMap((section) => {
                  const items = catalog.datasets.filter((d) => d.section === section.key);
                  if (!items.length) return [];
                  return [
                    <ListSubheader key={`s-${section.key}`}>{section.title}</ListSubheader>,
                    ...items.map((d) => <MenuItem key={d.key} value={d.key}>{d.title}</MenuItem>),
                  ];
                })}
              </Select>
            </FormControl>
          </Grid>
          <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
            <FormControl fullWidth size="small">
              <InputLabel>{t('report_builder.rows')}</InputLabel>
              <Select label={t('report_builder.rows')} value={params?.group_by ?? ''}
                onChange={(event) => change({ group_by: String(event.target.value) || null, split: null, measure: null })}>
                <MenuItem value=""><em>{t('report_builder.no_rows')}</em></MenuItem>
                {(dataset?.dimensions ?? []).map((d) => <MenuItem key={d.key} value={d.key}>{d.title}</MenuItem>)}
              </Select>
            </FormControl>
          </Grid>
          <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
            <FormControl fullWidth size="small" disabled={!params?.group_by}>
              <InputLabel>{t('report_builder.columns')}</InputLabel>
              <Select label={t('report_builder.columns')} value={params?.split ?? ''}
                onChange={(event) => change({ split: String(event.target.value) || null })}>
                <MenuItem value=""><em>{t('report_builder.all_measures')}</em></MenuItem>
                {(dataset?.dimensions ?? []).filter((d) => d.key !== params?.group_by).map((d) => (
                  <MenuItem key={d.key} value={d.key}>{d.title}</MenuItem>
                ))}
              </Select>
            </FormControl>
          </Grid>
          {params?.split && (
            <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
              <FormControl fullWidth size="small">
                <InputLabel>{t('report_builder.measure')}</InputLabel>
                <Select label={t('report_builder.measure')} value={params.measure ?? dataset?.measures[0]?.key ?? ''}
                  onChange={(event) => change({ measure: String(event.target.value) })}>
                  {(dataset?.measures ?? []).map((m) => <MenuItem key={m.key} value={m.key}>{m.title}</MenuItem>)}
                </Select>
              </FormControl>
            </Grid>
          )}
          {!dataset?.snapshot && (
            <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
              <FormControl fullWidth size="small">
                <InputLabel>{t('report_builder.period')}</InputLabel>
                <Select label={t('report_builder.period')} value={params?.period ?? 'month'}
                  onChange={(event) => change({ period: String(event.target.value) })}>
                  {catalog.periods.map((p) => <MenuItem key={p.key} value={p.key}>{p.title}</MenuItem>)}
                </Select>
              </FormControl>
            </Grid>
          )}
          {!dataset?.snapshot && params?.period === 'custom' && (
            <>
              <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
                <LocalizedDateField label={t('report_builder.from')} value={params.from || null}
                  onChange={(value) => change({ from: value })} />
              </Grid>
              <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
                <LocalizedDateField label={t('report_builder.to')} value={params.to || null}
                  onChange={(value) => change({ to: value })} />
              </Grid>
            </>
          )}
          {!dataset?.snapshot && (dataset?.date_fields.length ?? 0) > 1 && (
            <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
              <FormControl fullWidth size="small">
                <InputLabel>{t('report_builder.date_field')}</InputLabel>
                <Select label={t('report_builder.date_field')} value={params?.date_field ?? dataset?.date_fields[0]?.key ?? ''}
                  onChange={(event) => change({ date_field: String(event.target.value) })}>
                  {dataset?.date_fields.map((f) => <MenuItem key={f.key} value={f.key}>{f.title}</MenuItem>)}
                </Select>
              </FormControl>
            </Grid>
          )}
          {dataset?.has_project && catalog.projects.length > 1 && (
            <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
              <FormControl fullWidth size="small">
                <InputLabel>{t('report_builder.project')}</InputLabel>
                <Select label={t('report_builder.project')} value={params?.project ?? ''}
                  onChange={(event) => { const value = String(event.target.value); change({ project: value ? Number(value) : null }); }}>
                  <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                  {catalog.projects.map((p) => <MenuItem key={p.id} value={p.id}>{p.name}</MenuItem>)}
                </Select>
              </FormControl>
            </Grid>
          )}
        </Grid>

        <Stack direction="row" alignItems="center" spacing={2} sx={{ mb: 1 }}>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography variant="h6" sx={{ lineHeight: 1.3 }}>{title}</Typography>
            <Typography variant="caption" color="text.secondary">
              {dataset?.snapshot ? t('report_builder.now') : params ? periodTitle(params.period) : ''}
              {params?.split && table?.measure_title ? ` · ${table.measure_title}` : ''}
            </Typography>
          </Box>
          <Button variant="outlined" startIcon={busy ? <CircularProgress size={16} /> : <FileDownloadIcon />}
            disabled={!table || busy} onClick={download}>
            {t('export.button')}
          </Button>
        </Stack>
        {dataset?.description && (
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>{dataset.description}</Typography>
        )}
        {downloadError && <Alert severity="error" sx={{ mb: 1 }}>{t('export.error')}</Alert>}
        {tableError && <Alert severity="error" sx={{ mb: 1 }}>{t('report_builder.load_error')}</Alert>}
        {table && table.missing_rates.length > 0 && (
          <Alert severity="warning" sx={{ mb: 1 }}>{t('pages.finances.missing_rates', { currencies: table.missing_rates.join(', ') })}</Alert>
        )}
        {table?.truncated && <Alert severity="info" sx={{ mb: 1 }}>{t('report_builder.truncated')}</Alert>}

        {table && (
          <Paper variant="outlined" sx={{ position: 'relative' }}>
            {isFetching && <LinearProgress sx={{ position: 'absolute', top: 0, left: 0, right: 0, zIndex: 3 }} />}
            <TableContainer sx={{ maxHeight: 'calc(100vh - 360px)', minHeight: 160 }}>
              <Table size="small" stickyHeader>
                <TableHead>
                  <TableRow>
                    <TableCell sx={{ fontWeight: 700, minWidth: 180 }}>{table.group_title || t('report_builder.total_only')}</TableCell>
                    {table.columns.map((column) => (
                      <TableCell key={column.key} align="right" sx={{ fontWeight: 700, whiteSpace: 'nowrap' }}>
                        {columnTitle(column)}
                      </TableCell>
                    ))}
                  </TableRow>
                </TableHead>
                <TableBody>
                  {table.rows.map((row) => (
                    <TableRow key={row.key} hover>
                      <TableCell>{row.label}</TableCell>
                      {row.values.map((value, index) => (
                        <TableCell key={table.columns[index]?.key ?? index} align="right"
                          sx={{ whiteSpace: 'nowrap', fontWeight: table.row_totals && index === row.values.length - 1 ? 700 : undefined }}>
                          {formatValue(value, table.columns[index]?.kind ?? 'number', lang)}
                        </TableCell>
                      ))}
                    </TableRow>
                  ))}
                  {!table.rows.length && table.group_by && (
                    <TableRow>
                      <TableCell colSpan={table.columns.length + 1} sx={{ color: 'text.secondary' }}>
                        {t('report_builder.empty')}
                      </TableCell>
                    </TableRow>
                  )}
                  <TableRow sx={{ '& td': { fontWeight: 700, bgcolor: 'action.hover' } }}>
                    <TableCell>{t('report_builder.total')}</TableCell>
                    {table.total.map((value, index) => (
                      <TableCell key={table.columns[index]?.key ?? index} align="right" sx={{ whiteSpace: 'nowrap' }}>
                        {formatValue(value, table.columns[index]?.kind ?? 'number', lang)}
                      </TableCell>
                    ))}
                  </TableRow>
                </TableBody>
              </Table>
            </TableContainer>
          </Paper>
        )}
      </Box>
    </Stack>
  );
}
