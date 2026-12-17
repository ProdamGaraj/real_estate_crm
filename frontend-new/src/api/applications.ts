import apiClient from './axios';
import type { Client } from './clients'; // Импортируем тип клиента для вложенности
import type { Meeting } from './meetings'; // Импортируем тип встречи

/**
 * Тип для заявки в общем списке (краткая информация).
 */
export interface Application {
  id: number;
  status: string;
  source: string;
  client: string; // В списке это просто имя клиента
  /** Источник из справочника: Instagram, Google… null — известен только тип */
  lead_source_name: string | null;
  /** Название кампании */
  precise_source: string | null;
  created_by: string | null;
  created_at: string;
}

/**
 * Расширенный тип для детальной карточки заявки.
 */
export interface ApplicationDetail extends Application {
  id: number;
  client: Client; // Здесь уже полный объект клиента
  status: string;
  source: string;
  lead_source: number | null;
  lead_source_name: string | null;
  precise_source: number | null; // ID
  campaign: string | null;
  /** Метки рекламы в том виде, в каком пришли. Только для чтения */
  utm_source: string;
  utm_medium: string;
  utm_campaign: string;
  utm_content: string;
  utm_term: string;
  interested_projects: number[]; // Массив ID
  interested_property_type: string;
  min_area: string | null;
  max_area: string | null;
  min_floor: number | null;
  max_floor: number | null;
  notes: string;
  created_by: string | null;
  created_at: string;
  updated_at: string;
  logs: any[];
  /** Всего записей в журнале; в logs приходят последние 50 */
  logs_total?: number;
  rejection_reason: RejectionReason | null;
  meetings: Meeting[];  // Встречи по заявке
  /** Заявка удалена (мягко): скрыта из списков, но её можно восстановить */
  is_deleted?: boolean;
  deleted_at?: string | null;
}

/**
 * Тип для данных, отправляемых на бэкенд при создании заявки.
 */
export interface ApplicationPayload {
  client_id?: number;
  source?: 'INTERNET' | 'SOCIAL_MEDIA' | 'OFFICE' | 'CALL';
  lead_source?: number | null;
  status?: string;
  notes?: string;
  rejection_reason_id?: number | null;
  // Добавляем поля интересов
  interested_property_type?: string;
  min_area?: number | null;
  max_area?: number | null;
  min_floor?: number | null;
  max_floor?: number | null;
}
/**
 * Восстанавливает удалённую заявку.
 *
 * Удаление мягкое: запись и её логи остаются в базе, поэтому возврат
 * не теряет историю.
 */
export const restoreApplication = async (id: number): Promise<ApplicationDetail> => {
  const response = await apiClient.post(`/applications/${id}/restore/`);
  return response.data;
};

export const deleteApplication = async (id: number): Promise<void> => {
  await apiClient.delete(`/applications/${id}/`);
};
/**
 * Получает список всех заявок.
 */
export const getApplications = async (filters: ApplicationFilters = {}): Promise<Application[]> => {
  const params = Object.fromEntries(
    Object.entries(filters).filter(([_, v]) => v != null && v !== '')
  );
  const response = await apiClient.get('/applications/', { params });
  return response.data;
};

/**
 * Получает одну заявку по ее ID.
 */
export const getApplicationById = async (id: number): Promise<ApplicationDetail> => {
  // include_deleted: карточка удалённой заявки должна открываться —
  // иначе её нельзя ни посмотреть, ни восстановить
  const response = await apiClient.get(`/applications/${id}/`, {
    params: { include_deleted: 'true' },
  });
  return response.data;
};

/**
 * Создает новую заявку.
 */
export const createApplication = async (payload: ApplicationPayload): Promise<ApplicationDetail> => {
  const response = await apiClient.post('/applications/', payload);
  return response.data;
};

export interface RejectionReason {
  id: number;
  name: string;
}
export const getRejectionReasons = async (): Promise<RejectionReason[]> => {
  const response = await apiClient.get('/rejection-reasons/');
  return response.data;
};

// Новая функция для обновления заявки
export const updateApplication = async (
  { id, payload }: { id: number; payload: ApplicationPayload }
): Promise<ApplicationDetail> => {
  const response = await apiClient.patch(`/applications/${id}/`, payload);
  return response.data;
};
/**
 * Тип для объекта с параметрами фильтрации заявок.
 */
export interface ApplicationFilters {
  /** true — показать в списке и удалённые заявки */
  include_deleted?: boolean;
  status?: string;
  source?: string;
  lead_source?: number | string;
  campaign?: string;
  client_id?: number | null;
  interested_projects?: number | null;
  created_at_after?: string;
  created_at_before?: string;
  updated_at_before?: string;
}

export interface ApplicationSummaryFilters {
    group_by: 'created_by' | 'status' | 'project' | 'source' | 'lead_source' | 'campaign';
    days_since_update?: number;
    created_at_after?: string;
    created_at_before?: string;
}

export interface ApplicationSummaryResponse {
    summary: any[];
    forgotten_count: number;
}

export const getApplicationSummary = async (filters: ApplicationSummaryFilters): Promise<ApplicationSummaryResponse> => {
    const response = await apiClient.get('/applications/summary/', { params: filters });
    return response.data;
};

export const downloadApplicationSummary = async (filters: ApplicationSummaryFilters) => {
    const response = await apiClient.get('/applications/summary/', {
        // «export», а не «format»: format DRF принимает за выбор рендерера и отвечает 404
        params: { ...filters, export: 'excel' },
        responseType: 'blob',
    });
    const url = window.URL.createObjectURL(new Blob([response.data]));
    const link = document.createElement('a');
    link.href = url;
    link.setAttribute('download', `application_summary_${filters.group_by}.xlsx`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(url);
};