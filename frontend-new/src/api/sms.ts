// Подключения к SMS-провайдерам (Eskiz, SMS Xabar) и журнал отправленных SMS
import apiClient from './axios';

export type SmsProvider = 'ESKIZ' | 'PLAYMOBILE';
export type SmsStatus = 'PENDING' | 'SENT' | 'DELIVERED' | 'UNDELIVERED' | 'FAILED';
export type SmsPurpose = 'TEST' | 'MANUAL' | 'PAYMENT_REMINDER';

export interface SmsGateway {
  id: number;
  company: number;
  company_name: string;
  provider: SmsProvider;
  provider_label: string;
  is_active: boolean;
  /** 0 — основной, остальные запасные по возрастанию */
  priority: number;
  login: string;
  sender: string;
  api_url: string;
  /** Куда провайдер присылает отчёты о доставке */
  callback_url: string;
  last_check_at: string | null;
  last_check_info: string;
  last_sent_at: string | null;
  last_error: string;
}

/** Пароль только отправляется; при правке пустая строка — «оставить прежний» */
export interface SmsGatewayPayload {
  company?: number | null;
  provider: SmsProvider;
  login: string;
  password?: string;
  sender: string;
  api_url: string;
  is_active: boolean;
}

export interface SmsMessage {
  id: number;
  phone: string;
  text: string;
  purpose: SmsPurpose;
  status: SmsStatus;
  provider: SmsProvider | '';
  provider_label: string;
  provider_status: string;
  error: string;
  client: number | null;
  created_by_name: string | null;
  created_at: string;
  sent_at: string | null;
  delivered_at: string | null;
}

const BASE = '/sms-gateways/';

export const getSmsGateways = async (): Promise<SmsGateway[]> => (await apiClient.get(BASE)).data;

export const createSmsGateway = async (payload: SmsGatewayPayload): Promise<SmsGateway> =>
  (await apiClient.post(BASE, payload)).data;

export const updateSmsGateway = async (id: number, payload: SmsGatewayPayload): Promise<SmsGateway> =>
  (await apiClient.patch(`${BASE}${id}/`, payload)).data;

export const deleteSmsGateway = async (id: number): Promise<void> => {
  await apiClient.delete(`${BASE}${id}/`);
};

/** Проверить вход у провайдера: SMS не отправляется */
export const checkSmsGateway = async (id: number): Promise<SmsGateway> =>
  (await apiClient.post(`${BASE}${id}/check/`)).data;

export const makeSmsGatewayPrimary = async (id: number): Promise<SmsGateway> =>
  (await apiClient.post(`${BASE}${id}/primary/`)).data;

export const sendTestSms = async (id: number, phone: string, text: string): Promise<SmsMessage> =>
  (await apiClient.post(`${BASE}${id}/test/`, { phone, text })).data;

export const getSmsMessages = async (company?: number | null): Promise<SmsMessage[]> =>
  (await apiClient.get('/sms-messages/', { params: company ? { company } : {} })).data;

/** Сколько SMS займёт текст: латиница — 160 знаков, кириллица — 70; части короче */
export function smsParts(text: string): number {
  if (!text) return 0;
  // eslint-disable-next-line no-control-regex
  const gsm = /^[\x0A\x0D\x20-\x7E£¥èéùìòÇØøÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ¡ÄÖÑÜ§¿äöñüà€]*$/.test(text);
  const extended = gsm ? (text.match(/[\^{}\\[\]~|€]/g) || []).length : 0;
  const length = text.length + extended;
  const [single, part] = gsm ? [160, 153] : [70, 67];
  return length <= single ? 1 : Math.ceil(length / part);
}
