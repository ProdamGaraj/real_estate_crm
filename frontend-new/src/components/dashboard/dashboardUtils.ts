// src/components/dashboard/dashboardUtils.ts
//
// Общее для дашборда: подписи, форматы чисел, допустимые виды графиков.
// Список видов повторяет apps/dashboards/config.py: окно настройки
// предлагает только то, что сервер примет.

import type {
  Board, Catalog, CatalogDataset, CatalogDimension, CatalogMeasure, ChartType, Localized, MetricChart,
  MetricWidget, ValueKind, WidgetConfig,
} from '../../api/dashboards';
import { formatNumber, numberLocale } from '../../utils/currency';

export const ROW_HEIGHT = 96;
export const GAP = 16;
export const WIDTHS: MetricWidget['size']['w'][] = [3, 4, 6, 8, 12];

export const localized = (value: Localized | undefined | null, lang: string): string => {
  if (!value) return '';
  if (typeof value === 'string') return value;
  return value[lang as 'ru' | 'en' | 'uz'] || value.ru || value.en || value.uz || '';
};

const COMPACT: Record<string, [number, string][]> = {
  ru: [[1e9, 'млрд'], [1e6, 'млн'], [1e3, 'тыс.']],
  en: [[1e9, 'B'], [1e6, 'M'], [1e3, 'K']],
  uz: [[1e9, 'mlrd'], [1e6, 'mln'], [1e3, 'ming']],
};

/** «258,04 млрд»: большие суммы на плитках и осях читаются только так */
export function compactNumber(value: number, lang: string, digits = 2): string {
  const abs = Math.abs(value);
  for (const [base, suffix] of COMPACT[lang] || COMPACT.ru) {
    if (abs >= base * (base === 1e3 ? 10 : 1)) {
      return `${formatNumber(value / base, lang, { maximumFractionDigits: digits })}\u00A0${suffix}`;
    }
  }
  return formatNumber(value, lang, { maximumFractionDigits: digits });
}

const UNITS: Record<string, Record<string, string>> = {
  ru: { minutes: 'мин', seconds: 'с', area: 'м²' },
  en: { minutes: 'min', seconds: 's', area: 'm²' },
  uz: { minutes: 'daq', seconds: 's', area: 'm²' },
};

/** Значение по виду показателя. compact — для плиток, осей и таблиц */
export function formatValue(
  value: number | null | undefined, kind: ValueKind, lang: string, currency?: string, compact = false,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  const units = UNITS[lang] || UNITS.ru;
  switch (kind) {
    case 'count':
      return compact && Math.abs(value) >= 1e5 ? compactNumber(value, lang, 1) : formatNumber(Math.round(value), lang);
    case 'percent':
      return `${formatNumber(value, lang, { maximumFractionDigits: 1 })}\u00A0%`;
    case 'money': {
      const text = compact ? compactNumber(value, lang) : formatNumber(value, lang, { maximumFractionDigits: 0 });
      return currency ? `${text}\u00A0${currency}` : text;
    }
    case 'seconds': {
      const total = Math.round(value);
      if (total < 60) return `${total}\u00A0${units.seconds}`;
      return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
    }
    case 'minutes':
      return `${formatNumber(value, lang, { maximumFractionDigits: compact ? 0 : 1 })}\u00A0${units.minutes}`;
    case 'area':
      return `${compact ? compactNumber(value, lang, 1) : formatNumber(value, lang, { maximumFractionDigits: 1 })}\u00A0${units.area}`;
    default:
      return compact ? compactNumber(value, lang) : formatNumber(value, lang);
  }
}

/** Подпись отрезка времени на оси: день, неделя или месяц */
export function formatBucket(key: string, bucket: 'day' | 'week' | 'month' | null, lang: string): string {
  if (!bucket || !/^\d{4}-\d{2}-\d{2}$/.test(key)) return key;
  const [y, m, d] = key.split('-').map(Number);
  const date = new Date(y, m - 1, d);
  const locale = numberLocale(lang);
  if (bucket === 'month') {
    return date.toLocaleDateString(locale, { month: 'short', year: '2-digit' });
  }
  return date.toLocaleDateString(locale, { day: 'numeric', month: 'short' });
}

export function formatDate(value: string | null | undefined, lang: string, withTime = false): string {
  if (!value) return '';
  const date = new Date(value.length === 10 ? `${value}T00:00:00` : value);
  if (Number.isNaN(date.getTime())) return value;
  const locale = numberLocale(lang);
  return withTime
    ? date.toLocaleString(locale, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
    : date.toLocaleDateString(locale, { day: 'numeric', month: 'short', year: 'numeric' });
}

/** Чем меньше, тем лучше: стрелка сравнения у таких показателей красится наоборот */
const LOWER_IS_BETTER = new Set([
  'overdue', 'missed_incoming', 'lost', 'not_held', 'overdue_count', 'debtors', 'remaining',
  'completed_late', 'no_result',
]);
export const lowerIsBetter = (measure: string) => LOWER_IS_BETTER.has(measure);

export function allowedCharts(
  dataset: CatalogDataset | undefined, measures: string[], groupBy: string | null, split: string | null,
): MetricChart[] {
  if (!dataset) return ['kpi'];
  const ms = measures.map(key => dataset.measures.find(m => m.key === key)).filter(Boolean) as CatalogMeasure[];
  const group = groupBy ? dataset.dimensions.find(d => d.key === groupBy) : undefined;
  if (!group) {
    return ms.length === 1 && ms[0].kind === 'percent' ? ['kpi', 'gauge'] : ['kpi'];
  }
  let charts: MetricChart[];
  if (group.kind === 'time') charts = ['line', 'area', 'bar', 'table'];
  else if (group.kind === 'ordinal') charts = ['bar', 'line', 'area', 'hbar', 'table'];
  else {
    charts = ['bar', 'hbar', 'table'];
    if (!split && ms.length === 1) {
      if (ms[0].additive) charts.splice(1, 0, 'donut', 'pie', 'progress');
      charts.push('tiles');
    }
  }
  if (split) charts = charts.filter(c => ['bar', 'hbar', 'line', 'area', 'table'].includes(c));
  return charts;
}

export function findDataset(catalog: Catalog | undefined, key: string) {
  return catalog?.datasets.find(d => d.key === key);
}

export function findDimension(dataset: CatalogDataset | undefined, key: string | null): CatalogDimension | undefined {
  return key ? dataset?.dimensions.find(d => d.key === key) : undefined;
}

/** Подпись виджета: своя или собранная из показателя и разреза */
export function widgetTitle(widget: WidgetConfig, catalog: Catalog | undefined, lang: string): string {
  const own = localized(widget.title, lang);
  if (own) return own;
  if (widget.type === 'list') {
    return catalog?.lists.find(l => l.key === widget.list)?.title || widget.list;
  }
  const dataset = findDataset(catalog, widget.dataset);
  if (!dataset) return widget.dataset;
  const measure = dataset.measures.find(m => m.key === widget.measures[0])?.title || dataset.title;
  const group = findDimension(dataset, widget.group_by)?.title;
  return group ? `${measure} · ${group.toLowerCase()}` : measure;
}

export function periodTitle(
  catalog: Catalog | undefined, period: string | null | undefined, from?: string | null, to?: string | null,
  lang = 'ru',
): string {
  if (!period) return '';
  if (period === 'custom') {
    return [formatDate(from, lang), formatDate(to, lang)].filter(Boolean).join(' — ');
  }
  return catalog?.periods.find(p => p.key === period)?.title || period;
}

export function effectivePeriod(widget: WidgetConfig, board: Board) {
  if (widget.period) return { period: widget.period, from: widget.from, to: widget.to, own: true };
  return { period: board.period, from: board.from, to: board.to, own: false };
}

export const CHART_ORDER: ChartType[] = [
  'kpi', 'gauge', 'bar', 'hbar', 'line', 'area', 'donut', 'pie', 'progress', 'tiles', 'table',
];

export const cardHeight = (h: number) => h * ROW_HEIGHT + (h - 1) * GAP;

export const PALETTE = ['#D4A017', '#42a5f5', '#66bb6a', '#ab47bc', '#ffa726', '#26c6da', '#ef5350', '#8d6e63', '#78909c', '#ec407a'];

export function newMetricWidget(dataset: CatalogDataset): MetricWidget {
  return {
    id: newId(), type: 'metric', dataset: dataset.key, title: '', measures: [dataset.measures[0].key],
    group_by: null, split: null, where: {}, mine: false, limit: 10, sort: 'auto',
    date_field: dataset.date_fields[0]?.key ?? null, period: '', chart: 'kpi', stacked: true,
    size: { w: 3, h: 1 },
  };
}

export const newId = (prefix = 'w') => `${prefix}${Math.random().toString(36).slice(2, 12)}`;

/** Переход из виджета в раздел — с тем же периодом там, где раздел это умеет */
export function sectionLink(
  widget: WidgetConfig, catalog: Catalog | undefined, period?: { from: string | null; to: string | null },
) {
  if (widget.type !== 'metric') return null;
  const dataset = findDataset(catalog, widget.dataset);
  if (!dataset?.link) return null;
  const status = widget.where?.status;
  if (widget.dataset === 'contracting' && period?.from) {
    return { to: '/deals', state: { tab: 0, filters: { contract_date_after: period.from, contract_date_before: period.to } } };
  }
  if (widget.dataset === 'receipts') {
    const dates = period?.from ? { payment_date_after: period.from, payment_date_before: period.to } : {};
    return { to: '/finances', state: { tab: 0, filters: { status: 'PAID', ...dates } } };
  }
  if (widget.dataset === 'schedule' && status?.length === 1) {
    return { to: '/finances', state: { tab: 0, filters: { status: status[0] } } };
  }
  return { to: dataset.link, state: undefined };
}
