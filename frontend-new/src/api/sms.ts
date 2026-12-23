// Подключения к SMS-провайдерам (Eskiz, SMS Xabar), напоминания о платежах и журнал SMS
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
  client_name: string | null;
  deal: number | null;
  contract_number: string | null;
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

/** Ключ журнала в кеше react-query: его обновляют и подключения, и сам журнал */
export const SMS_MESSAGES_KEY = ['smsMessages'];

/** Отбор журнала: по полю на каждый столбец */
export interface SmsMessageFilters {
  company?: number | null;
  date_from?: string;
  date_to?: string;
  client_name?: string;
  phone?: string;
  contract?: string;
  purpose?: SmsPurpose | '';
  text?: string;
  provider?: SmsProvider | '';
  status?: SmsStatus | '';
  result?: string;
}

export const getSmsMessages = async (
  filters: SmsMessageFilters, page: number, pageSize: number,
): Promise<{ count: number; results: SmsMessage[] }> =>
  (await apiClient.get('/sms-messages/', { params: { ...filters, page, page_size: pageSize } })).data;

// --- Напоминания о платежах ---

export interface ReminderRules {
  is_enabled: boolean;
  /** За сколько дней до срока; пусто — не напоминать */
  days_before: number[];
  /** 0 — о просрочке не напоминать */
  overdue_every_days: number;
  /** null — пока долг не погашен */
  overdue_limit_days: number | null;
  send_from: number;
  send_until: number;
  text_before: string;
  text_overdue: string;
}

export interface ReminderSettings extends ReminderRules {
  has_gateway: boolean;
  updated_at: string | null;
}

export interface ReminderPreviewRow {
  deal: number;
  client: string;
  contract_number: string;
  kind: 'before' | 'overdue';
  days: number;
  phone: string;
  text: string;
  skip: '' | 'NO_PHONE' | 'NO_CONTRACT';
}

export interface ReminderPreview {
  before: number;
  overdue: number;
  parts: number;
  rows: ReminderPreviewRow[];
  skipped_count: number;
  skipped: ReminderPreviewRow[];
}

const REMINDERS = '/sms-reminders/';
const forCompany = (company: number | null) => ({ params: company ? { company } : {} });

export const getReminderSettings = async (company: number | null): Promise<ReminderSettings> =>
  (await apiClient.get(REMINDERS, forCompany(company))).data;

export const saveReminderSettings = async (rules: ReminderRules, company: number | null): Promise<ReminderSettings> =>
  (await apiClient.patch(REMINDERS, rules, forCompany(company))).data;

/** Что ушло бы сегодня по этим, ещё не сохранённым правилам. Ничего не отправляет */
export const previewReminders = async (rules: ReminderRules, company: number | null): Promise<ReminderPreview> =>
  (await apiClient.post(`${REMINDERS}preview/`, rules, forCompany(company))).data;

// --- Модерация текстов (только Eskiz) ---

export interface SmsTemplate {
  id: number;
  text: string;
  /** moderation, inproccess, service, reklama, rejected */
  status: string;
}

export const getSmsTemplates = async (gatewayId: number): Promise<SmsTemplate[]> =>
  (await apiClient.get(`${BASE}${gatewayId}/templates/`)).data;

/** Отдать текст на модерацию: подстановки сервер заполнит примером */
export const submitSmsTemplate = async (gatewayId: number, text: string): Promise<SmsTemplate[]> =>
  (await apiClient.post(`${BASE}${gatewayId}/templates/`, { text })).data;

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
