// src/components/dashboard/WidgetViews.tsx
//
// Как нарисовать данные виджета. Данные одни и те же (категории × серии,
// итоги), вид выбирает сотрудник: число, столбики, линия, круг, шкала,
// полоса долей, плитки или таблица. Списки и план-факт — свои виды.

import { useEffect, useRef, useState } from 'react';
import { Box, Chip, LinearProgress, Stack, Table, TableBody, TableCell, TableHead, TableRow, Tooltip, Typography } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { BarChart } from '@mui/x-charts/BarChart';
import { LineChart } from '@mui/x-charts/LineChart';
import { PieChart } from '@mui/x-charts/PieChart';
import { Gauge, gaugeClasses } from '@mui/x-charts/Gauge';
import ArrowUpwardIcon from '@mui/icons-material/ArrowUpward';
import ArrowDownwardIcon from '@mui/icons-material/ArrowDownward';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import type { ListData, ListRow, MetricData, MetricChart, PlanFactRow, ValueKind } from '../../api/dashboards';
import { PALETTE, formatBucket, formatDate, formatValue, lowerIsBetter } from './dashboardUtils';

interface MetricViewProps {
  data: MetricData;
  chart: MetricChart;
  height: number;
  stacked: boolean;
  onOpen?: () => void;
}

const categoryLabels = (data: MetricData, lang: string) =>
  data.categories.map(c => (data.bucket ? formatBucket(String(c.key), data.bucket, lang) : c.label));

/** Ширина блока — круг и плитки раскладываются по месту */
function useWidth<T extends HTMLElement>() {
  const ref = useRef<T | null>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const element = ref.current;
    if (!element) return undefined;
    const observer = new ResizeObserver(entries => setWidth(entries[0].contentRect.width));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

/** «Площадь, м²: 16 879 м²», «Собрано, %: 0,9 %» — единица и так в значении */
const bareTitle = (title: string, kind: ValueKind) =>
  (kind === 'area' || kind === 'percent' ? title.replace(/,\s*(м²|m²|%)$/, '') : title);

const colorOf = (color: string | null | undefined, index: number) => color || PALETTE[index % PALETTE.length];

export function Empty({ height }: { height: number }) {
  const { t } = useTranslation();
  return (
    <Box sx={{ height, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
      <Typography variant="body2" color="text.secondary">{t('pages.dashboard.no_data')}</Typography>
    </Box>
  );
}

// --- число -------------------------------------------------------------------

function KpiView({ data, onOpen }: { data: MetricData; onOpen?: () => void }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [ref, width] = useWidth<HTMLDivElement>();
  // Узкая плитка (два числа в ряд на телефоне) — шрифт меньше, иначе сумма обрезается
  const fontSize = width && width < 190 ? '1.05rem' : width && width < 240 ? '1.2rem' : '1.45rem';
  const [main, ...rest] = data.measures;
  const value = data.totals[main.key];
  const previous = data.compare?.totals[main.key];
  let delta: number | null = null;
  if (previous !== undefined && previous !== null && value !== null && value !== undefined && main.kind !== 'percent') {
    delta = previous === 0 ? (value === 0 ? 0 : null) : ((value - previous) / Math.abs(previous)) * 100;
  }
  const good = delta === null ? null : (lowerIsBetter(main.key) ? delta <= 0 : delta >= 0);
  return (
    <Box ref={ref} onClick={onOpen} sx={{ cursor: onOpen ? 'pointer' : 'default', minWidth: 0 }}>
      <Stack direction="row" alignItems="baseline" spacing={1} sx={{ minWidth: 0 }}>
        <Tooltip title={formatValue(value, main.kind, lang, data.currency)}>
          <Typography sx={{ fontSize, fontWeight: 700, lineHeight: 1.2, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
            {formatValue(value, main.kind, lang, main.kind === 'money' && !(width && width < 190) ? data.currency : undefined, true)}
          </Typography>
        </Tooltip>
        {delta !== null && Math.abs(delta) >= 0.05 && (
          <Tooltip title={t('pages.dashboard.builder.compare_hint', { value: formatValue(previous ?? null, main.kind, lang, data.currency, true) })}>
            <Chip
              size="small"
              icon={delta >= 0 ? <ArrowUpwardIcon /> : <ArrowDownwardIcon />}
              label={`${Math.abs(delta) >= 1000 ? '>999' : Math.abs(delta).toFixed(Math.abs(delta) < 10 ? 1 : 0)}%`}
              color={good ? 'success' : 'error'}
              variant="outlined"
              sx={{ height: 20, '& .MuiChip-label': { px: 0.5, fontSize: '0.7rem' }, '& .MuiChip-icon': { fontSize: 13, ml: 0.25 } }}
            />
          </Tooltip>
        )}
      </Stack>
      {rest.length > 0 && (
        <Typography variant="caption" color="text.secondary" component="div" sx={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
          {rest.map(m => `${bareTitle(m.title, m.kind)}: ${formatValue(data.totals[m.key], m.kind, lang, m.kind === 'money' ? data.currency : undefined, m.kind !== 'area')}`).join(' · ')}
        </Typography>
      )}
    </Box>
  );
}

// --- шкала -------------------------------------------------------------------

function GaugeView({ data, height }: { data: MetricData; height: number }) {
  const theme = useTheme();
  const { i18n } = useTranslation();
  const measure = data.measures[0];
  const value = data.totals[measure.key];
  return (
    <Box sx={{ height, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
      <Gauge
        value={value ?? 0}
        valueMax={100}
        startAngle={-110}
        endAngle={110}
        innerRadius="78%"
        cornerRadius="50%"
        height={height}
        text={() => formatValue(value, 'percent', i18n.language)}
        sx={{
          [`& .${gaugeClasses.valueText}`]: { fontSize: Math.max(16, Math.min(32, height / 7)), fontWeight: 700 },
          [`& .${gaugeClasses.valueArc}`]: { fill: (value ?? 0) >= 50 ? theme.palette.success.main : theme.palette.primary.main },
        }}
      />
    </Box>
  );
}

// --- столбики и линии ---------------------------------------------------------

function CartesianView({ data, chart, height, stacked }: MetricViewProps) {
  const theme = useTheme();
  const { i18n } = useTranslation();
  const lang = i18n.language;
  const labels = categoryLabels(data, lang);
  const kind: ValueKind = data.series[0]?.kind || 'count';
  const currency = kind === 'money' ? data.currency : undefined;
  const format = (v: number | null) => formatValue(v, kind, lang, currency);
  const axisFormat = (v: number | null) => formatValue(v, kind, lang, undefined, true);
  const single = data.series.length === 1;
  const categoryColors = single && data.categories.some(c => c.color);
  const multi = data.series.length > 1;
  const stack = stacked && multi && kind !== 'percent' ? 'total' : undefined;
  const series = data.series.map((s, i) => ({
    data: s.data,
    label: s.label,
    color: colorOf(s.color, i),
    valueFormatter: format,
    stack,
  }));
  const textColor = { fill: theme.palette.text.secondary, fontSize: 11 };
  const longest = Math.max(0, ...labels.map(l => l.length));
  const bandAxis = {
    scaleType: 'band' as const,
    data: labels,
    tickLabelStyle: textColor,
    ...(categoryColors ? {
      colorMap: {
        type: 'ordinal' as const,
        values: labels,
        colors: data.categories.map((c, i) => colorOf(c.color, i)),
      },
    } : {}),
  };
  // Штуки не дробятся: без шага 1 ось подписывала «0, 1, 1, 2»
  const valueAxis = { valueFormatter: axisFormat, tickLabelStyle: textColor, ...(kind === 'count' ? { tickMinStep: 1 } : {}) };
  const legend = multi ? undefined : true;
  if (chart === 'hbar') {
    return (
      <BarChart
        layout="horizontal"
        height={height}
        series={series}
        yAxis={[{ ...bandAxis, width: Math.min(170, 18 + longest * 6.2) }]}
        xAxis={[{ ...valueAxis, height: 24 }]}
        grid={{ vertical: true }}
        hideLegend={legend}
        margin={{ top: 4, right: 12, bottom: 0, left: 0 }}
        slotProps={{ legend: { direction: 'horizontal', position: { vertical: 'top', horizontal: 'start' } } }}
      />
    );
  }
  if (chart === 'bar') {
    return (
      <BarChart
        height={height}
        series={series}
        xAxis={[{ ...bandAxis, height: 28 }]}
        yAxis={[{ ...valueAxis, width: 58 }]}
        grid={{ horizontal: true }}
        hideLegend={legend}
        margin={{ top: 4, right: 8, bottom: 0, left: 0 }}
        slotProps={{ legend: { direction: 'horizontal', position: { vertical: 'top', horizontal: 'start' } } }}
      />
    );
  }
  const area = chart === 'area';
  return (
    <LineChart
      height={height}
      series={data.series.map((s, i) => ({
        data: s.data,
        label: s.label,
        color: colorOf(s.color, i),
        valueFormatter: format,
        area,
        stack: area ? stack : undefined,
        showMark: labels.length <= 16,
        curve: 'monotoneX' as const,
        connectNulls: true,
      }))}
      xAxis={[{ scaleType: 'point', data: labels, tickLabelStyle: textColor, height: 28 }]}
      yAxis={[{ ...valueAxis, width: 58 }]}
      grid={{ horizontal: true }}
      hideLegend={legend}
      margin={{ top: 8, right: 12, bottom: 0, left: 0 }}
      slotProps={{ legend: { direction: 'horizontal', position: { vertical: 'top', horizontal: 'start' } } }}
    />
  );
}

// --- доли --------------------------------------------------------------------

function shares(data: MetricData) {
  const values = data.series[0]?.data || [];
  const total = values.reduce<number>((sum, v) => sum + (v || 0), 0);
  return data.categories.map((c, i) => ({
    key: String(c.key),
    label: c.label,
    color: colorOf(c.color, i),
    value: values[i] || 0,
    share: total ? ((values[i] || 0) / total) * 100 : 0,
  }));
}

function Legend({ items, kind, currency, dense }: {
  items: ReturnType<typeof shares>; kind: ValueKind; currency?: string; dense?: boolean;
}) {
  const { i18n } = useTranslation();
  return (
    <Stack spacing={dense ? 0.25 : 0.5} sx={{ minWidth: 0, flex: 1, overflow: 'auto' }}>
      {items.map(item => (
        <Stack key={item.key} direction="row" spacing={1} alignItems="center" sx={{ minWidth: 0 }}>
          <Box sx={{ width: 10, height: 10, borderRadius: '3px', bgcolor: item.color, flexShrink: 0 }} />
          <Typography variant="body2" sx={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {item.label}
          </Typography>
          <Typography variant="body2" fontWeight={600} sx={{ whiteSpace: 'nowrap' }}>
            {formatValue(item.value, kind, i18n.language, currency, true)}
          </Typography>
          <Typography variant="caption" color="text.secondary" sx={{ width: 44, textAlign: 'right', flexShrink: 0 }}>
            {item.share.toFixed(item.share < 10 ? 1 : 0)}%
          </Typography>
        </Stack>
      ))}
    </Stack>
  );
}

function PieView({ data, chart, height }: MetricViewProps) {
  const { i18n } = useTranslation();
  const [ref, width] = useWidth<HTMLDivElement>();
  const items = shares(data);
  const kind = data.series[0]?.kind || 'count';
  const currency = kind === 'money' ? data.currency : undefined;
  // Узкий виджет: круг сверху, список под ним — иначе подписи обрезаются
  const vertical = width > 0 && width < 460 && height >= 260;
  const legendRows = Math.min(items.length, 6) * 24;
  const size = Math.max(90, vertical
    ? Math.min(height - legendRows - 12, width, 220)
    : Math.min(height, width ? width * 0.42 : 240, 240));
  const total = items.reduce((sum, i) => sum + i.value, 0);
  return (
    <Stack ref={ref} direction={vertical ? 'column' : 'row'} spacing={vertical ? 1 : 2}
      alignItems={vertical ? 'stretch' : 'center'} sx={{ height, overflow: 'hidden' }}>
      <Box sx={{ width: size, height: size, flexShrink: 0, position: 'relative', alignSelf: 'center' }}>
        <PieChart
          width={size}
          height={size}
          hideLegend
          margin={{ top: 0, right: 0, bottom: 0, left: 0 }}
          series={[{
            data: items.map((item, i) => ({ id: i, value: item.value, label: item.label, color: item.color })),
            innerRadius: chart === 'donut' ? size * 0.3 : 0,
            outerRadius: size / 2 - 4,
            paddingAngle: chart === 'donut' ? 1.5 : 0,
            cornerRadius: chart === 'donut' ? 4 : 0,
            highlightScope: { fade: 'global', highlight: 'item' },
            valueFormatter: (v) => formatValue(v.value, kind, i18n.language, currency),
          }]}
        />
        {chart === 'donut' && (
          <Box sx={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', pointerEvents: 'none' }}>
            <Typography fontWeight={700} sx={{ fontSize: size > 180 ? '1.05rem' : '0.85rem', textAlign: 'center', px: 1 }}>
              {formatValue(total, kind, i18n.language, undefined, true)}
            </Typography>
          </Box>
        )}
      </Box>
      <Legend items={items} kind={kind} currency={currency} dense={items.length > 6} />
    </Stack>
  );
}

function ProgressView({ data, height }: MetricViewProps) {
  const { i18n } = useTranslation();
  const items = shares(data);
  const kind = data.series[0]?.kind || 'count';
  const currency = kind === 'money' ? data.currency : undefined;
  const total = items.reduce((sum, i) => sum + i.value, 0);
  return (
    <Stack spacing={1.5} sx={{ height, overflow: 'hidden' }}>
      <Typography sx={{ fontSize: '1.35rem', fontWeight: 700 }}>
        {formatValue(total, kind, i18n.language, currency, true)}
      </Typography>
      <Box sx={{ display: 'flex', height: 14, borderRadius: 7, overflow: 'hidden', bgcolor: 'action.hover' }}>
        {items.filter(i => i.share > 0).map(item => (
          <Tooltip key={item.key} title={`${item.label}: ${formatValue(item.value, kind, i18n.language, currency)}`}>
            <Box sx={{ width: `${item.share}%`, bgcolor: item.color, minWidth: 3 }} />
          </Tooltip>
        ))}
      </Box>
      <Legend items={items} kind={kind} currency={currency} />
    </Stack>
  );
}

function TilesView({ data, height }: MetricViewProps) {
  const { i18n } = useTranslation();
  const [ref, width] = useWidth<HTMLDivElement>();
  const items = shares(data);
  const kind = data.series[0]?.kind || 'count';
  const currency = kind === 'money' ? data.currency : undefined;
  const additive = data.measures[0]?.kind !== 'percent';
  const minTile = items.length > 6 ? 130 : 150;
  const perRow = Math.max(1, Math.floor((width + 12) / (minTile + 12)));
  const rows = Math.ceil(items.length / perRow);
  // Одна строка плиток растягивается на всю высоту виджета, как плитки MemorCRM
  const tall = rows === 1 && height >= 110;
  return (
    <Box ref={ref} sx={{
      height, overflow: 'auto', display: 'grid', gap: 1.5,
      gridTemplateColumns: `repeat(auto-fill, minmax(${minTile}px, 1fr))`,
      gridAutoRows: tall ? `${height}px` : 'auto', alignContent: 'start',
    }}>
      {items.map(item => (
        <Box key={item.key} sx={{
          borderLeft: 3, borderColor: item.color, pl: 1.25, py: 0.5, minWidth: 0, borderRadius: '2px',
          ...(tall ? { display: 'flex', flexDirection: 'column', justifyContent: 'center', bgcolor: 'action.hover', px: 1.75 } : {}),
        }}>
          <Typography variant="caption" color="text.secondary" component="div" noWrap>{item.label}</Typography>
          <Typography sx={{ fontSize: tall ? '1.6rem' : '1.25rem', fontWeight: 700, lineHeight: 1.25 }} noWrap>
            {formatValue(item.value, kind, i18n.language, currency, true)}
          </Typography>
          {additive && (
            <Typography variant="caption" color="text.secondary">{item.share.toFixed(1)}%</Typography>
          )}
        </Box>
      ))}
    </Box>
  );
}

// --- таблица -----------------------------------------------------------------

function TableView({ data, height }: MetricViewProps) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const labels = categoryLabels(data, lang);
  // Серии — показатели, если разбивки нет, иначе значения второго разреза
  const split = !data.series.every(s => s.key === s.measure);
  const columns = data.series.map(s => ({ key: String(s.key), title: s.label, kind: s.kind }));
  const totalRow = split
    ? data.series.map(s => s.data.reduce<number>((sum, v) => sum + (v || 0), 0))
    : data.series.map(s => data.totals[s.measure] ?? null);
  const showTotal = labels.length > 1;
  const cellText = (v: number | null, kind: ValueKind) =>
    formatValue(v, kind, lang, kind === 'money' ? data.currency : undefined, true);
  return (
    <Box sx={{ height, overflow: 'auto' }}>
      <Table size="small" stickyHeader>
        <TableHead>
          <TableRow>
            <TableCell />
            {columns.map(c => <TableCell key={c.key} align="right" sx={{ whiteSpace: 'nowrap' }}>{c.title}</TableCell>)}
            {split && <TableCell align="right">{t('pages.dashboard.builder.total')}</TableCell>}
          </TableRow>
        </TableHead>
        <TableBody>
          {labels.map((label, row) => (
            <TableRow key={`${label}-${row}`} hover>
              <TableCell sx={{ maxWidth: 260, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{label}</TableCell>
              {data.series.map(s => <TableCell key={String(s.key)} align="right">{cellText(s.data[row], s.kind)}</TableCell>)}
              {split && (
                <TableCell align="right" sx={{ fontWeight: 600 }}>
                  {cellText(data.series.reduce<number>((sum, s) => sum + (s.data[row] || 0), 0), data.series[0].kind)}
                </TableCell>
              )}
            </TableRow>
          ))}
          {showTotal && (
            <TableRow>
              <TableCell sx={{ fontWeight: 700 }}>{t('pages.dashboard.builder.total')}</TableCell>
              {data.series.map((s, i) => <TableCell key={String(s.key)} align="right" sx={{ fontWeight: 700 }}>{cellText(totalRow[i], s.kind)}</TableCell>)}
              {split && (
                <TableCell align="right" sx={{ fontWeight: 700 }}>
                  {cellText(totalRow.reduce<number>((sum, v) => sum + (v || 0), 0), data.series[0].kind)}
                </TableCell>
              )}
            </TableRow>
          )}
        </TableBody>
      </Table>
    </Box>
  );
}

export function MetricView(props: MetricViewProps) {
  const { data, chart, height } = props;
  if (chart === 'kpi') return <KpiView data={data} onOpen={props.onOpen} />;
  if (chart === 'gauge') return <GaugeView data={data} height={height} />;
  const empty = data.categories.length === 0
    || data.series.every(s => s.data.every(v => !v));
  if (empty) return <Empty height={height} />;
  if (chart === 'pie' || chart === 'donut') return <PieView {...props} />;
  if (chart === 'progress') return <ProgressView {...props} />;
  if (chart === 'tiles') return <TilesView {...props} />;
  if (chart === 'table') return <TableView {...props} />;
  return <CartesianView {...props} />;
}

// --- списки ------------------------------------------------------------------

export function ListView({ data, height }: { data: ListData; height: number }) {
  const { i18n } = useTranslation();
  const navigate = useNavigate();
  const rows = data.rows as ListRow[];
  if (!rows.length) return <Empty height={height} />;
  return (
    <Box sx={{ height, overflow: 'auto', mx: -1 }}>
      {rows.map(row => (
        <Box
          key={row.id}
          onClick={() => row.link && navigate(row.link)}
          sx={{
            display: 'flex', alignItems: 'center', gap: 1.5, px: 1, py: 0.75, borderRadius: 1,
            cursor: row.link ? 'pointer' : 'default', '&:hover': { bgcolor: 'action.hover' },
            borderBottom: 1, borderColor: 'divider',
          }}
        >
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography variant="body2" fontWeight={500} noWrap>{row.primary}</Typography>
            <Typography variant="caption" color="text.secondary" component="div" noWrap>
              {[row.secondary, row.person].filter(Boolean).join(' · ')}
            </Typography>
          </Box>
          <Box sx={{ textAlign: 'right', flexShrink: 0 }}>
            {row.amount !== undefined && row.amount !== null && (
              <Typography variant="body2" fontWeight={600}>
                {formatValue(row.amount, 'money', i18n.language, row.currency, true)}
              </Typography>
            )}
            {row.date && (
              <Typography variant="caption" color="text.secondary" component="div">
                {formatDate(row.date, i18n.language, row.date_kind === 'datetime')}
              </Typography>
            )}
            {row.badge && (
              <Chip
                size="small" label={row.badge.label}
                sx={{ height: 18, fontSize: '0.68rem', bgcolor: row.badge.color || undefined, color: row.badge.color ? '#fff' : undefined }}
              />
            )}
          </Box>
        </Box>
      ))}
    </Box>
  );
}

export function DealsTableView({ data, height }: { data: ListData; height: number }) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const rows = data.rows as ListRow[];
  if (!rows.length) return <Empty height={height} />;
  const columns = data.columns || [];
  return (
    <Box sx={{ height, overflow: 'auto' }}>
      <Table size="small" stickyHeader>
        <TableHead>
          <TableRow>
            {columns.map(c => <TableCell key={c.key} align={c.kind === 'money' ? 'right' : 'left'} sx={{ whiteSpace: 'nowrap' }}>{c.title}</TableCell>)}
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map(row => (
            <TableRow key={row.id} hover onClick={() => row.link && navigate(row.link)} sx={{ cursor: 'pointer' }}>
              {columns.map(c => {
                const value = row[c.key];
                if (c.kind === 'money') {
                  const overdue = c.key === 'overdue' && value;
                  return (
                    <TableCell key={c.key} align="right" sx={{ whiteSpace: 'nowrap', color: overdue ? 'error.main' : c.key === 'paid' ? 'success.main' : undefined }}>
                      {value === null || value === undefined ? '—' : formatValue(value as number, 'money', i18n.language, undefined, true)}
                      {overdue && row.overdue_days ? (
                        <Typography variant="caption" component="div">{t('pages.dashboard.builder.days', { count: row.overdue_days as number })}</Typography>
                      ) : null}
                    </TableCell>
                  );
                }
                if (c.key === 'contract') {
                  return (
                    <TableCell key={c.key} sx={{ whiteSpace: 'nowrap' }}>
                      <Typography variant="body2" fontWeight={600}>{String(value)}</Typography>
                      <Typography variant="caption" color="text.secondary">{formatDate(row.contract_date as string, i18n.language)}</Typography>
                    </TableCell>
                  );
                }
                return (
                  <TableCell key={c.key} sx={{ maxWidth: 280, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {String(value ?? '')}
                  </TableCell>
                );
              })}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Box>
  );
}

export function PlanFactView({ data, height }: { data: ListData; height: number }) {
  const { t, i18n } = useTranslation();
  const rows = data.rows as PlanFactRow[];
  const lang = i18n.language;
  return (
    <Stack spacing={1.75} sx={{ height, overflow: 'auto', pt: 0.5 }}>
      {!data.has_plan && (
        <Typography variant="caption" color="text.secondary">{t('pages.dashboard.builder.no_plan')}</Typography>
      )}
      {rows.map(row => {
        const pct = row.percentage ?? 0;
        const currency = row.kind === 'money' ? data.currency : undefined;
        return (
          <Box key={row.key}>
            <Stack direction="row" justifyContent="space-between" alignItems="baseline" spacing={1}>
              <Typography variant="body2" fontWeight={600}>{row.title}</Typography>
              <Typography variant="body2" sx={{ whiteSpace: 'nowrap' }}>
                <b>{formatValue(row.fact, row.kind, lang, currency, true)}</b>
                {row.plan ? ` / ${formatValue(row.plan, row.kind, lang, undefined, true)}` : ''}
              </Typography>
            </Stack>
            <LinearProgress
              variant="determinate"
              value={Math.min(100, pct)}
              color={pct >= 100 ? 'success' : pct >= 70 ? 'primary' : 'warning'}
              // Дорожка нейтральная: окрашенная по умолчанию, при 0 % она выглядела выполненным планом
              sx={{ height: 8, borderRadius: 4, my: 0.5, bgcolor: 'action.hover' }}
            />
            <Stack direction="row" justifyContent="space-between">
              <Typography variant="caption" color="text.secondary">
                {row.percentage === null ? t('pages.dashboard.builder.plan_not_set') : `${formatValue(row.percentage, 'percent', lang)}`}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                {t('pages.dashboard.builder.forecast')}: {formatValue(row.forecast, row.kind, lang, undefined, true)}
                {row.forecast_percentage !== null ? ` (${formatValue(row.forecast_percentage, 'percent', lang)})` : ''}
              </Typography>
            </Stack>
          </Box>
        );
      })}
    </Stack>
  );
}
