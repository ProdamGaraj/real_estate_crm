// Подключение рекламы Instagram и Facebook (Meta Lead Ads)
import apiClient from './axios';

export interface MetaEmployee {
  id: number;
  name: string;
}

export interface MetaLeadSource {
  id: number;
  name: string;
  company: number;
  company_name: string;
  page_id: string;
  /** Название страницы приходит от Meta после подключения */
  page_name: string;
  assignees: number[];
  assignees_data: MetaEmployee[];
  is_active: boolean;
  /** Адрес и маркер, которые вводят в кабинете разработчика Meta */
  callback_url: string;
  verify_token: string;
  verified_at: string | null;
  subscribed_at: string | null;
  last_event_at: string | null;
  last_lead_at: string | null;
  last_error: string;
  /** Лиды, которые пока не удалось превратить в заявки */
  pending_leads: number;
}

/**
 * Секрет и токен только отправляются: сервер их не возвращает.
 * При правке пустая строка означает «оставить прежние».
 */
export interface MetaLeadSourcePayload {
  name: string;
  company?: number | null;
  page_id: string;
  app_secret?: string;
  access_token?: string;
  assignees: number[];
  is_active: boolean;
}

export interface MetaLeadRow {
  id: number;
  leadgen_id: string;
  status: 'PENDING' | 'DONE' | 'SKIPPED' | 'FAILED';
  attempts: number;
  error: string;
  application: number | null;
  assignee: string | null;
  received_at: string;
}

const BASE = '/meta-lead-sources/';

export const getMetaLeadSources = async (): Promise<MetaLeadSource[]> =>
  (await apiClient.get(BASE)).data;

export const createMetaLeadSource = async (data: MetaLeadSourcePayload): Promise<MetaLeadSource> =>
  (await apiClient.post(BASE, data)).data;

export const updateMetaLeadSource = async (
  id: number, data: Partial<MetaLeadSourcePayload>,
): Promise<MetaLeadSource> => (await apiClient.patch(`${BASE}${id}/`, data)).data;

export const deleteMetaLeadSource = async (id: number): Promise<void> => {
  await apiClient.delete(`${BASE}${id}/`);
};

/** Проверяет ключи и подписывает страницу на уведомления о лидах */
export const connectMetaLeadSource = async (id: number): Promise<MetaLeadSource> =>
  (await apiClient.post(`${BASE}${id}/connect/`)).data;

export const getMetaLeads = async (id: number): Promise<MetaLeadRow[]> =>
  (await apiClient.get(`${BASE}${id}/leads/`)).data;

export const getMetaEmployees = async (company?: number | null): Promise<MetaEmployee[]> =>
  (await apiClient.get(`${BASE}employees/`, { params: company ? { company } : {} })).data;
