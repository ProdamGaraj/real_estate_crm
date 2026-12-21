// Поля-меню заявки (взнос, площадь, качество лида…), их варианты и передача заявок
import apiClient from './axios';

/** Порядок — как в карточке заявки. Имена совпадают с полями заявки на сервере */
export const LEAD_FIELDS = [
  'lead_quality', 'client_type', 'initial_payment', 'payment_method', 'desired_area', 'purchase_term', 'region',
] as const;
export type LeadField = typeof LEAD_FIELDS[number];

/** Что можно сделать обязательным на этапе */
export type RequirableField = LeadField | 'responsible';
export const REQUIRABLE_FIELDS: RequirableField[] = ['responsible', ...LEAD_FIELDS];

/** Выбранные варианты: номер варианта или null */
export type LeadValues = Partial<Record<LeadField, number | null>>;

export interface LeadOption {
  id: number;
  field: LeadField;
  name: string;
  name_en: string;
  name_uz: string;
  order: number;
  is_active: boolean;
  /** Только у качества лида: такой лид — качественный в отчёте «Конверсия» */
  is_qualified: boolean;
  /** Общесистемный вариант: правит только системный администратор */
  is_shared: boolean;
}

export type LeadOptionPayload = Pick<LeadOption, 'field' | 'name' | 'name_en' | 'name_uz' | 'order' | 'is_active' | 'is_qualified'>;

const BASE = '/lead-options/';

export const getLeadOptions = async (): Promise<LeadOption[]> => (await apiClient.get(BASE)).data;

export const createLeadOption = async (payload: LeadOptionPayload): Promise<LeadOption> =>
  (await apiClient.post(BASE, payload)).data;

export const updateLeadOption = async (
  { id, payload }: { id: number; payload: Partial<LeadOptionPayload> },
): Promise<LeadOption> => (await apiClient.patch(`${BASE}${id}/`, payload)).data;

export const deleteLeadOption = async (id: number): Promise<void> => {
  await apiClient.delete(`${BASE}${id}/`);
};

export interface Assignee {
  id: number;
  name: string;
}

/** Кому можно передать заявку — сотрудники её компании */
export const getAssignees = async (applicationId?: number): Promise<Assignee[]> =>
  (await apiClient.get('/applications/assignees/', { params: applicationId ? { application: applicationId } : {} })).data;

/** Передать заявки вместе с открытыми задачами и встречами */
export const transferApplications = async (
  { ids, user }: { ids: number[]; user: number },
): Promise<{ moved: number; denied: number[] }> =>
  (await apiClient.post('/applications/transfer/', { ids, user })).data;
