// Источники обращений (Instagram, Google…) и метки, по которым они узнаются
import apiClient from './axios';

export type LeadSourceType = 'INTERNET' | 'SOCIAL_MEDIA' | 'OFFICE' | 'CALL';

export const LEAD_SOURCE_TYPES: LeadSourceType[] = ['INTERNET', 'SOCIAL_MEDIA', 'OFFICE', 'CALL'];

export interface LeadSourceTag {
  id: number;
  lead_source: number;
  value: string;
  /** Общая для всех компаний: удалить её может только системный администратор */
  is_shared: boolean;
}

export interface LeadSource {
  id: number;
  name: string;
  source_type: LeadSourceType;
  order: number;
  is_active: boolean;
  is_shared: boolean;
  tags: LeadSourceTag[];
}

export interface LeadSourcePayload {
  name: string;
  source_type: LeadSourceType;
  is_active?: boolean;
  /** Только при создании: дальше метки добавляются по одной */
  tag_values?: string[];
  /** null — общий источник; указывает только системный администратор */
  company?: number | null;
}

/** Метка из заявок, которой нет в справочнике */
export interface UnknownLabel {
  value: string;
  count: number;
  last_at: string;
}

export const getLeadSources = async (onlyActive = false): Promise<LeadSource[]> =>
  (await apiClient.get('/lead-sources/', { params: onlyActive ? { is_active: 'true' } : {} })).data;

export const createLeadSource = async (data: LeadSourcePayload): Promise<LeadSource> =>
  (await apiClient.post('/lead-sources/', data)).data;

export const updateLeadSource = async (id: number, data: Partial<LeadSourcePayload>): Promise<LeadSource> =>
  (await apiClient.patch(`/lead-sources/${id}/`, data)).data;

export const deleteLeadSource = async (id: number): Promise<void> => {
  await apiClient.delete(`/lead-sources/${id}/`);
};

/** applied — скольким уже принятым заявкам метка проставила источник */
export const createLeadSourceTag = async (
  data: { lead_source: number; value: string },
): Promise<LeadSourceTag & { applied: number }> => (await apiClient.post('/lead-source-tags/', data)).data;

export const deleteLeadSourceTag = async (id: number): Promise<void> => {
  await apiClient.delete(`/lead-source-tags/${id}/`);
};

export const getUnknownLabels = async (): Promise<UnknownLabel[]> =>
  (await apiClient.get('/lead-sources/unknown-labels/')).data;
