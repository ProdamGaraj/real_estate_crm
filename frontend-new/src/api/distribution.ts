// real_estate_crm/frontend-new/src/api/distribution.ts
//
// Распределение заявок: одна очередь на компанию, группы с условиями,
// смены («На смене» в шапке) и время, за которое заявку надо взять.

import apiClient from './axios';
import type { LeadSourceType } from './leadSources';

/** Сотрудник в группе или в списке для выбора */
export interface DistributionPerson {
  id: number;
  name: string;
  /** Сегодня на смене */
  on_shift?: boolean;
  /** Действующие роли — только в списке для выбора, чтобы добавлять разом по роли */
  roles?: { id: number; name: string }[];
}

export interface DistributionSettings {
  /** Минут, чтобы начать задачу «Взять в работу» */
  take_minutes: number;
  notify: number[];
  notify_data: DistributionPerson[];
}

export interface DistributionGroup {
  id: number;
  company: number;
  name: string;
  order: number;
  is_active: boolean;
  participants: number[];
  participants_data: DistributionPerson[];
  source_types: LeadSourceType[];
  lead_sources: number[];
  /** Слова через запятую; достаточно одного совпадения в названии кампании или utm_campaign */
  campaign_keywords: string;
  projects: number[];
  meta_sources: number[];
  /** Без условий — группа принимает все заявки, не подошедшие группам выше */
  has_conditions: boolean;
  queue: { waiting: number; assigned: number; escalated: number };
}

export type DistributionGroupPayload = Partial<Pick<DistributionGroup,
  'name' | 'is_active' | 'participants' | 'source_types' | 'lead_sources' | 'campaign_keywords' | 'projects' | 'meta_sources'>>;

export interface MyShift {
  /** Входит ли сотрудник в группы очереди: кнопку видят только они */
  participant: boolean;
  on_shift: boolean;
}

const companyParams = (company?: number | null) => (company ? { company } : {});

export const getDistributionSettings = async (company?: number | null): Promise<DistributionSettings> =>
  (await apiClient.get('/distribution/settings/', { params: companyParams(company) })).data;

export const updateDistributionSettings = async (
  data: Partial<Pick<DistributionSettings, 'take_minutes' | 'notify'>>, company?: number | null,
): Promise<DistributionSettings> =>
  (await apiClient.patch('/distribution/settings/', data, { params: companyParams(company) })).data;

export const getDistributionGroups = async (company?: number | null): Promise<DistributionGroup[]> =>
  (await apiClient.get('/distribution/groups/', { params: companyParams(company) })).data;

export const createDistributionGroup = async (
  data: DistributionGroupPayload, company?: number | null,
): Promise<DistributionGroup> =>
  (await apiClient.post('/distribution/groups/', data, { params: companyParams(company) })).data;

export const updateDistributionGroup = async (id: number, data: DistributionGroupPayload): Promise<DistributionGroup> =>
  (await apiClient.patch(`/distribution/groups/${id}/`, data)).data;

export const deleteDistributionGroup = async (id: number): Promise<void> => {
  await apiClient.delete(`/distribution/groups/${id}/`);
};

export const reorderDistributionGroups = async (ids: number[], company?: number | null): Promise<DistributionGroup[]> =>
  (await apiClient.post('/distribution/groups/reorder/', { ids }, { params: companyParams(company) })).data;

export const getDistributionEmployees = async (company?: number | null): Promise<DistributionPerson[]> =>
  (await apiClient.get('/distribution/groups/employees/', { params: companyParams(company) })).data;

export const getMyShift = async (): Promise<MyShift> => (await apiClient.get('/distribution/me/')).data;

export const setMyShift = async (onShift: boolean): Promise<MyShift> =>
  (await apiClient.post('/distribution/me/', { on_shift: onShift })).data;
