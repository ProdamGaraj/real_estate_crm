// Отчёты «Конверсия» и «Звонки по сотрудникам» и списки записей за числами
import apiClient from './axios';
import type { PersonOption } from '../hooks/usePeopleOptions';

export interface ConversionParams {
  period: string;
  from?: string | null;
  to?: string | null;
  /** id сотрудников через запятую; «none» — записи без ответственного */
  people?: string;
  /** none | prev | year — с каким отрезком сравнивать */
  compare?: string;
}

export type ConversionSource = 'leads' | 'calls' | 'visits' | 'sales';

export interface ConversionMetric {
  key: string;
  title: string;
  source: ConversionSource;
  hint: string;
}

/** От good — зелёный, от warn — жёлтый, ниже — красный */
export interface ConversionThreshold {
  warn: number;
  good: number;
}

export interface ConversionRatio {
  thresholds: ConversionThreshold;
  default_thresholds: ConversionThreshold;
  key: string;
  title: string;
  formula: string;
  numerator: string;
  denominator: string;
}

/** Числа показателей; у звонков ещё talk_sec и avg_talk_sec */
export type ConversionValues = Record<string, number>;

export interface ConversionPrevious {
  values: ConversionValues;
  ratios: Record<string, number | null>;
}

export interface ConversionRow {
  previous: ConversionPrevious | null;
  user: number | null;
  name: string;
  values: ConversionValues;
  ratios: Record<string, number | null>;
}

export interface ConversionReport {
  period: { key: string; from: string | null; to: string | null };
  periods: { key: string; title: string }[];
  /** Прошлый отрезок и его итоги; null — сравнение выключено или не с чем */
  compare: (ConversionPrevious & { key: string; from: string; to: string }) | null;
  compare_options: { key: string; title: string }[];
  /** Показатели вкладки «Конверсия» по порядку */
  conversion_columns: string[];
  can_edit_thresholds: boolean;
  sources: Record<ConversionSource, boolean>;
  metrics: ConversionMetric[];
  ratios: ConversionRatio[];
  rows: ConversionRow[];
  people: PersonOption[];
  totals: ConversionValues;
  total_ratios: Record<string, number | null>;
}

export interface ConversionItem {
  id: number;
  date: string | null;
  client: string;
  phone: string;
  person: string;
  status: string;
  duration_sec?: number;
  link: string | null;
}

export interface ConversionItems {
  metric: string;
  title: string;
  source: ConversionSource;
  rows: ConversionItem[];
  total: number;
  truncated: boolean;
}

const clean = (params: ConversionParams) => {
  const result: Record<string, string> = { period: params.period };
  if (params.period === 'custom') {
    if (params.from) result.from = params.from;
    if (params.to) result.to = params.to;
  }
  if (params.people) result.people = params.people;
  if (params.compare && params.compare !== 'none') result.compare = params.compare;
  return result;
};

export const getConversionReport = async (params: ConversionParams, lang: string): Promise<ConversionReport> =>
  (await apiClient.get('/reports/conversion/', { params: { ...clean(params), lang } })).data;

export const getConversionItems = async (
  params: ConversionParams, metric: string, user: number | null | undefined, lang: string,
): Promise<ConversionItems> => {
  // user: число — строка сотрудника, null — «без ответственного», undefined — итог по отбору
  const extra: Record<string, string> = { metric };
  if (user === null) extra.user = 'none';
  else if (user !== undefined) extra.user = String(user);
  return (await apiClient.get('/reports/conversion/items/', { params: { ...clean(params), ...extra, lang } })).data;
};

export const saveConversionThresholds = async (thresholds: Record<string, ConversionThreshold>) =>
  (await apiClient.put('/reports/conversion/settings/', { thresholds })).data;

export const downloadConversion = async (params: ConversionParams, kind: 'conversion' | 'calls', lang: string) => {
  const response = await apiClient.get('/reports/conversion/', {
    params: { ...clean(params), lang, kind, export: 'excel' },
    responseType: 'blob',
  });
  const disposition = String(response.headers['content-disposition'] || '');
  const filename = /filename="?([^";]+)"?/.exec(disposition)?.[1] || `${kind}.xlsx`;
  const url = window.URL.createObjectURL(new Blob([response.data]));
  const link = document.createElement('a');
  link.href = url;
  link.setAttribute('download', filename);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.URL.revokeObjectURL(url);
};

/** Секунды → ЧЧ:ММ:СС, как в отчёте MemorCRM */
export function hms(seconds: number | undefined | null): string {
  const total = Math.max(0, Math.round(seconds || 0));
  const pad = (value: number) => String(value).padStart(2, '0');
  return `${pad(Math.floor(total / 3600))}:${pad(Math.floor((total % 3600) / 60))}:${pad(total % 60)}`;
}
