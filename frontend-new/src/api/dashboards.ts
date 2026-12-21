// src/api/dashboards.ts
//
// Настраиваемый дашборд: каталог данных, доски сотрудника, данные виджетов
// и шаблоны компании. Каталог и проверки — на сервере (apps/dashboards):
// виджет раздела без прав туда просто не попадает.

import apiClient from './axios';

export type Localized = string | { ru?: string; en?: string; uz?: string };

export type MetricChart =
  | 'kpi' | 'gauge' | 'bar' | 'hbar' | 'line' | 'area' | 'pie' | 'donut' | 'progress' | 'tiles' | 'table';
export type ChartType = MetricChart | 'list' | 'plan_fact';
export type ValueKind = 'count' | 'money' | 'percent' | 'seconds' | 'minutes' | 'area' | 'number';
export type FilterValue = string | number | boolean | null;

export interface WidgetSize { w: 3 | 4 | 6 | 8 | 12; h: number }

export interface MetricWidget {
  id: string;
  type: 'metric';
  dataset: string;
  title: Localized;
  measures: string[];
  group_by: string | null;
  split: string | null;
  where: Record<string, FilterValue[]>;
  mine: boolean;
  limit: number;
  sort: 'auto' | 'value' | 'label';
  date_field: string | null;
  /** Пусто — период доски */
  period: string;
  from?: string | null;
  to?: string | null;
  chart: MetricChart;
  stacked: boolean;
  size: WidgetSize;
}

export interface ListWidgetConfig {
  id: string;
  type: 'list';
  list: string;
  title: Localized;
  mine: boolean;
  limit: number;
  period: string;
  from?: string | null;
  to?: string | null;
  options: Record<string, FilterValue>;
  size: WidgetSize;
}

export type WidgetConfig = MetricWidget | ListWidgetConfig;

export interface Board {
  id: string;
  title: Localized;
  preset: string;
  period: string;
  from?: string | null;
  to?: string | null;
  project: number | null;
  widgets: WidgetConfig[];
}

export interface Layout {
  boards: Board[];
  active: string;
  /** Сотрудник ещё не настраивал дашборд: доски по его ролям, не сохранены */
  is_default: boolean;
}

export interface CatalogMeasure { key: string; title: string; kind: ValueKind; additive: boolean }
export interface CatalogChoice { value: FilterValue; label: string; color: string | null }
export interface CatalogDimension {
  key: string;
  title: string;
  kind: 'category' | 'time' | 'ordinal';
  filterable: boolean;
  choices?: CatalogChoice[];
}
export interface CatalogDataset {
  key: string;
  section: string;
  title: string;
  description: string;
  link: string;
  snapshot: boolean;
  has_project: boolean;
  owner_title: string | null;
  measures: CatalogMeasure[];
  dimensions: CatalogDimension[];
  date_fields: { key: string; title: string }[];
}
export interface CatalogList {
  key: string;
  section: string;
  title: string;
  description: string;
  chart: 'list' | 'table' | 'plan_fact';
  has_period: boolean;
  default_period: string;
  has_mine: boolean;
  mine_default: boolean;
  options: Record<string, { value: FilterValue; label: string }[]>;
}
export interface DashboardTemplate {
  id: number;
  name: string;
  order: number;
  roles: number[];
  board: Board;
  widgets_total: number;
}
export interface Catalog {
  sections: { key: string; title: string }[];
  datasets: CatalogDataset[];
  lists: CatalogList[];
  periods: { key: string; title: string }[];
  presets: { key: string; title: string; description: string; widgets: number }[];
  templates: DashboardTemplate[];
  can_manage_templates: boolean;
  roles: { id: number; name: string }[];
  projects: { id: number; name: string }[];
  currency: string;
}

export interface SeriesData {
  key: string | number | boolean | null;
  label: string;
  measure: string;
  kind: ValueKind;
  color: string | null;
  data: (number | null)[];
}
export interface MetricData {
  error?: string;
  measures: { key: string; title: string; kind: ValueKind }[];
  totals: Record<string, number | null>;
  compare: { totals: Record<string, number | null>; from: string; to: string } | null;
  categories: { key: string | number | boolean | null; label: string; color: string | null }[];
  series: SeriesData[];
  bucket: 'day' | 'week' | 'month' | null;
  period: { key: string | null; from: string | null; to: string | null };
  currency: string;
  missing_rates: string[];
}
export interface ListRow {
  id: number;
  primary?: string;
  secondary?: string;
  date?: string | null;
  date_kind?: 'date' | 'datetime';
  person?: string;
  amount?: number | null;
  currency?: string;
  badge?: { label: string; color: string | null } | null;
  link?: string;
  [key: string]: unknown;
}
export interface PlanFactRow {
  key: string;
  title: string;
  kind: ValueKind;
  plan: number;
  fact: number;
  percentage: number | null;
  forecast: number;
  forecast_percentage: number | null;
}
export interface ListData {
  error?: string;
  rows: ListRow[] | PlanFactRow[];
  columns?: { key: string; title: string; kind: string }[];
  currency?: string;
  missing_rates?: string[];
  has_plan?: boolean;
  target?: string;
  period?: { key: string; from: string; to: string };
}
export type WidgetData = MetricData | ListData;

export const getCatalog = async (lang: string): Promise<Catalog> =>
  (await apiClient.get('/dashboard/catalog/', { params: { lang } })).data;

export const getLayout = async (): Promise<Layout> => (await apiClient.get('/dashboard/layout/')).data;

export const saveLayout = async (layout: { boards: Board[]; active: string }): Promise<Layout> =>
  (await apiClient.put('/dashboard/layout/', layout)).data;

export const resetLayout = async (): Promise<Layout> => (await apiClient.delete('/dashboard/layout/')).data;

export const getPresetBoard = async (key: string): Promise<Board> =>
  (await apiClient.get(`/dashboard/presets/${key}/`)).data;

/** Только то, от чего зависят данные: подпись и размер виджета запрос не меняют */
export const widgetDataKey = (widget: WidgetConfig, board: Pick<Board, 'period' | 'from' | 'to' | 'project'>) => {
  const key: Record<string, unknown> = { ...widget };
  delete key.id;
  delete key.title;
  delete key.size;
  delete key.stacked;
  // От вида зависит только сравнение с прошлым периодом — оно есть у числа
  if (widget.type === 'metric') key.chart = widget.chart === 'kpi';
  return [key, board.period, board.from ?? null, board.to ?? null, board.project ?? null];
};

export const getWidgetData = async (
  widget: WidgetConfig,
  board: Pick<Board, 'period' | 'from' | 'to' | 'project'>,
  lang: string,
): Promise<WidgetData> =>
  (await apiClient.post('/dashboard/widget/', { widget, board }, { params: { lang } })).data;

export const createTemplate = async (payload: { name: string; board: Board; roles: number[] }) =>
  (await apiClient.post('/dashboard/templates/', payload)).data as DashboardTemplate;

export const updateTemplate = async (id: number, payload: Partial<{ name: string; board: Board; roles: number[] }>) =>
  (await apiClient.patch(`/dashboard/templates/${id}/`, payload)).data as DashboardTemplate;

export const deleteTemplate = async (id: number) => apiClient.delete(`/dashboard/templates/${id}/`);
