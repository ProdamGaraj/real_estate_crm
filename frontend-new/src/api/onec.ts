// Обмен с 1С: подключение и сверка
import apiClient from './axios';
import { saveBlob } from './finances';

export interface OneCConnection {
  id: number;
  company: number;
  company_name: string;
  base_url: string;
  login: string;
  is_active: boolean;
  /** Оплаты вносятся только в 1С: принять платёж в CRM нельзя */
  payments_master: boolean;
  /** Передавать и договоры, расторгнутые до запуска обмена */
  send_terminated: boolean;
  last_sync_at: string | null;
  last_payments_at: string | null;
  last_error: string;
}

/** Пароль только отправляется; при правке пустая строка — «оставить прежний» */
export interface OneCConnectionPayload {
  company?: number;
  base_url: string;
  login: string;
  password?: string;
  is_active: boolean;
  payments_master: boolean;
  send_terminated: boolean;
}

export type OneCIssueType = 'UNMATCHED' | 'AMOUNT' | 'CURRENCY' | 'TRANSFER' | 'ORGANIZATION' | 'REJECTED' | 'NOT_READY';

export interface OneCIssue {
  type: OneCIssueType;
  note: string;
  deal_id: number | null;
  contract_number: string;
  client: string;
  receipt_id: number | null;
  date: string | null;
  currency: string;
  crm_amount: string | null;
  onec_amount: string | null;
}

export interface OneCReconciliation {
  connected: boolean;
  is_active?: boolean;
  payments_master?: boolean;
  last_sync_at?: string | null;
  last_error?: string;
  results: OneCIssue[];
}

const BASE = '/onec/connections/';

export const getOneCConnections = async (): Promise<OneCConnection[]> => (await apiClient.get(BASE)).data;

export const saveOneCConnection = async (
  { id, payload }: { id?: number; payload: Partial<OneCConnectionPayload> },
): Promise<OneCConnection> => (
  id ? await apiClient.patch(`${BASE}${id}/`, payload) : await apiClient.post(BASE, payload)
).data;

/** Проверяет адрес, логин и пароль */
export const checkOneCConnection = async (id: number): Promise<void> => {
  await apiClient.post(`${BASE}${id}/check/`);
};

export const getOneCReconciliation = async (): Promise<OneCReconciliation> =>
  (await apiClient.get('/onec/reconciliation/')).data;

export const downloadOneCReconciliation = async () => {
  const response = await apiClient.get('/onec/reconciliation/', {
    params: { export: 'excel' }, responseType: 'blob',
  });
  saveBlob(response.data, `sverka_1c_${new Date().toISOString().slice(0, 10)}.xlsx`);
};

/** Указать сделку для оплаты, которую CRM не смогла привязать сама */
export const assignOneCReceipt = async (
  { receipt, deal }: { receipt: number; deal: number },
): Promise<{ applied: boolean; note: string }> =>
  (await apiClient.post(`/onec/receipts/${receipt}/assign/`, { deal })).data;
