// src/api/tableExport.ts
//
// Выгрузка списков в Excel с выбором столбцов и сводных листов.
// Сервер отдаёт файл тем же адресом, что и список, с теми же фильтрами
// (см. backend/apps/table_export.py): ?export=columns — что можно выбрать,
// ?export=excel — сам файл.

import apiClient from './axios';

export interface ExportOption {
  key: string;
  title: string;
  default?: boolean;
}

export interface ExportOptions {
  columns: ExportOption[];
  summaries: ExportOption[];
}

export interface ExportChoice {
  columns: string[];
  summaries: string[];
}

/** Фильтры в параметры запроса так же, как их отправляет список: массивы — через запятую, пустые — не отправляются */
export const filterParams = (filters: object): Record<string, unknown> => Object.fromEntries(
  Object.entries(filters)
    .map(([key, value]) => [key, Array.isArray(value) ? value.join(',') : value])
    .filter(([, value]) => value !== undefined && value !== null && value !== ''),
);

export const getExportOptions = async (endpoint: string, lang: string): Promise<ExportOptions> => {
  const response = await apiClient.get(endpoint, { params: { export: 'columns', lang } });
  return response.data;
};

export const downloadTable = async (
  endpoint: string, filters: object, choice: ExportChoice, lang: string, fallbackName: string,
): Promise<void> => {
  const response = await apiClient.get(endpoint, {
    params: {
      ...filterParams(filters),
      export: 'excel',
      columns: choice.columns.join(','),
      summaries: choice.summaries.join(','),
      lang,
    },
    responseType: 'blob',
  });
  const disposition = String(response.headers['content-disposition'] || '');
  const filename = /filename="?([^";]+)"?/.exec(disposition)?.[1] || `${fallbackName}.xlsx`;
  const url = window.URL.createObjectURL(new Blob([response.data]));
  const link = document.createElement('a');
  link.href = url;
  link.setAttribute('download', filename);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.URL.revokeObjectURL(url);
};
