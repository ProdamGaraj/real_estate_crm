// src/api/reportBuilder.ts
//
// Отчёты на данных дашборда (backend/apps/dashboards/reports.py): любой набор
// данных дашборда — таблицей, по любому разрезу и периоду, с выгрузкой в Excel.

import apiClient from './axios';
import type { CatalogDataset, ValueKind } from './dashboards';

export interface QuickReport {
  key: string;
  title: string;
  dataset: string;
  group_by: string | null;
  split: string | null;
  measure: string | null;
  period: string;
  date_field: string | null;
}

export interface ReportCatalog {
  sections: { key: string; title: string }[];
  datasets: CatalogDataset[];
  quick: QuickReport[];
  periods: { key: string; title: string }[];
  projects: { id: number; name: string }[];
  currency: string;
}

export interface ReportParams {
  dataset: string;
  group_by?: string | null;
  split?: string | null;
  measure?: string | null;
  period: string;
  from?: string | null;
  to?: string | null;
  date_field?: string | null;
  project?: number | null;
}

export interface ReportTable {
  dataset: string;
  dataset_title: string;
  group_by: string | null;
  group_title: string;
  split: string | null;
  split_title: string | null;
  measure: string | null;
  measure_title: string | null;
  columns: { key: string; title: string; kind: ValueKind }[];
  rows: { key: string; label: string; values: (number | null)[] }[];
  total: (number | null)[];
  row_totals: boolean;
  truncated: boolean;
  period: { key: string | null; from: string | null; to: string | null };
  currency: string;
  missing_rates: string[];
  snapshot: boolean;
}

const clean = (params: ReportParams) => Object.fromEntries(
  Object.entries(params).filter(([, value]) => value !== null && value !== undefined && value !== ''),
);

export const getReportCatalog = async (lang: string): Promise<ReportCatalog> =>
  (await apiClient.get('/reports/catalog/', { params: { lang } })).data;

export const getReportTable = async (params: ReportParams, lang: string): Promise<ReportTable> =>
  (await apiClient.get('/reports/table/', { params: { ...clean(params), lang } })).data;

export const downloadReport = async (params: ReportParams, title: string, lang: string): Promise<void> => {
  const response = await apiClient.get('/reports/table/', {
    params: { ...clean(params), lang, title, export: 'excel' },
    responseType: 'blob',
  });
  const disposition = String(response.headers['content-disposition'] || '');
  const filename = /filename="?([^";]+)"?/.exec(disposition)?.[1] || 'report.xlsx';
  const url = window.URL.createObjectURL(new Blob([response.data]));
  const link = document.createElement('a');
  link.href = url;
  link.setAttribute('download', filename);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.URL.revokeObjectURL(url);
};
