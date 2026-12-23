import apiClient from './axios';

/**
 * Звонки колл-центра.
 *
 * Список и карточка различаются составом полей: в таблице нужны только
 * видимые колонки, подробности догружаются при открытии. Поэтому тип
 * карточки расширяет тип строки, а не дублирует его.
 */

export type CallDirection = 'in' | 'out';
export type CallStatus = 'answered' | 'no_answer' | 'busy' | 'failed' | 'canceled';
export type CallSource = 'mobile' | 'pbx' | 'manual';
export type RecordingStatus = 'pending' | 'ready' | 'failed' | 'expired';

export interface Call {
  id: number;
  direction: CallDirection;
  direction_display: string;
  status: CallStatus;
  status_display: string;
  source: CallSource;
  client_phone: string;
  company_phone: string;
  started_at: string;
  duration_sec: number;
  talk_sec: number;
  user: number | null;
  user_name: string | null;
  client: number | null;
  client_name: string | null;
  application: number | null;
  result: number | null;
  result_name: string | null;
  comment: string;
  /**
   * Отметка «запись есть» для таблицы.
   *
   * Сама ссылка в списке не приходит намеренно: право видеть звонок и
   * право слушать разговор выдаются отдельно, и ссылку выдаёт только
   * отдельный запрос за записью.
   */
  has_recording: boolean;
}

export interface CallRecordingInfo {
  id: number;
  status: RecordingStatus;
  status_display: string;
  duration_sec: number;
  size_bytes: number;
  content_type: string;
  downloaded_at: string | null;
}

export interface CallDetail extends Call {
  provider: string;
  external_id: string;
  tracking_number: number | null;
  company: number | null;
  department: number | null;
  department_name: string | null;
  answered_at: string | null;
  ended_at: string | null;
  recording: CallRecordingInfo | null;
  created_at: string;
  updated_at: string;
}

export interface CallFilters {
  date_from?: string;
  date_to?: string;
  direction?: CallDirection | '';
  status?: CallStatus | '';
  source?: CallSource | '';
  /** Один или несколько id через запятую — кружки сотрудников */
  user?: number | string;
  client?: number | '';
  result?: number | '';
  department?: number | '';
  phone?: string;
  has_recording?: boolean | '';
  has_result?: boolean | '';
  min_talk?: number | '';
  max_talk?: number | '';
  /** Имя клиента, «содержит» — столбец «Клиент» */
  client_name?: string;
  ordering?: string;
}

export interface CallStats {
  total: number;
  answered: number;
  missed: number;
  incoming: number;
  outgoing: number;
  talk_sec: number;
  avg_talk_sec: number;
  with_recording: number;
  without_result: number;
}

export interface CallResult {
  id: number;
  company: number | null;
  code: string;
  name: string;
  is_success: boolean;
  order: number;
  is_active: boolean;
}

export interface TrackingNumber {
  id: number;
  company: number | null;
  number: string;
  label: string;
  source: 'mobile' | 'pbx';
  source_display: string;
  user: number | null;
  user_name: string | null;
  external_id: string;
  is_active: boolean;
}

/** Пустые фильтры в запрос не уходят: иначе бэкенд получит `?user=` и ответит 400 */
const clean = <T extends object>(filters: T): Record<string, unknown> =>
  Object.fromEntries(
    Object.entries(filters).filter(([, value]) => value !== null && value !== undefined && value !== '')
  );

export const getCalls = async (filters: CallFilters = {}): Promise<Call[]> => {
  const response = await apiClient.get('/calls/', { params: clean(filters) });
  return response.data;
};

export const getCall = async (id: number): Promise<CallDetail> => {
  const response = await apiClient.get(`/calls/${id}/`);
  return response.data;
};

export const getCallStats = async (filters: CallFilters = {}): Promise<CallStats> => {
  const response = await apiClient.get('/calls/stats/', { params: clean(filters) });
  return response.data;
};

export interface CallUpdatePayload {
  result?: number | null;
  comment?: string;
  client?: number | null;
  application?: number | null;
}

export const updateCall = async (
  { id, payload }: { id: number; payload: CallUpdatePayload }
): Promise<CallDetail> => {
  const response = await apiClient.patch(`/calls/${id}/`, payload);
  return response.data;
};

export interface ManualCallPayload {
  direction: CallDirection;
  status: CallStatus;
  client_phone: string;
  company_phone?: string;
  started_at: string;
  duration_sec: number;
  talk_sec: number;
  client?: number | null;
  application?: number | null;
  result?: number | null;
  comment?: string;
}

export const createManualCall = async (payload: ManualCallPayload): Promise<CallDetail> => {
  const response = await apiClient.post('/calls/', payload);
  return response.data;
};

export interface RecordingLink {
  url: string;
  duration_sec: number;
  content_type: string;
}

/**
 * Ссылка на запись разговора.
 *
 * Ссылка подписана и живёт ограниченное время, поэтому запрашивается в
 * момент прослушивания, а не вместе со списком: сохранённая в состоянии
 * страницы, она успела бы протухнуть.
 *
 * Коды ответа различают три разные ситуации, и показывать их надо
 * по-разному: 403 — нет права слушать, 404 — записи не было,
 * 410 — запись удалена у поставщика и не восстановится.
 */
export const getRecordingLink = async (callId: number): Promise<RecordingLink> => {
  const response = await apiClient.get(`/calls/${callId}/recording/`);
  return response.data;
};

export const getCallResults = async (): Promise<CallResult[]> => {
  const response = await apiClient.get('/call-results/', { params: { is_active: true } });
  return response.data;
};

export const getTrackingNumbers = async (): Promise<TrackingNumber[]> => {
  const response = await apiClient.get('/tracking-numbers/');
  return response.data;
};

/** Звонок, который идёт у сотрудника прямо сейчас (сообщает АТС) */
export interface LiveCall {
  call_id: string;
  state: 'ringing' | 'answered';
  client_phone: string;
  since: string;
  /** Карточки с этим номером: пусто — номер незнаком */
  clients: { id: number; full_name: string }[];
}

export interface LiveCallState {
  /** Есть ли у сотрудника внутренний номер АТС */
  participant: boolean;
  call: LiveCall | null;
}

export const getLiveCall = async (): Promise<LiveCallState> => {
  const response = await apiClient.get('/calls/live/');
  return response.data;
};

export interface PbxConnection {
  /** id ключа API, с которым АТС присылает звонки */
  id: number;
  name: string;
  is_active: boolean;
  online: boolean;
  last_seen: string | null;
  error: string;
  lines: { line: string; connected: boolean }[];
  queued: number;
}

export interface PbxOverview {
  connections: PbxConnection[];
  extensions: {
    extension: string;
    /** Имя, под которым номер заведён на АТС */
    name: string;
    on_pbx: boolean;
    user: number | null;
    last_call: string | null;
  }[];
  employees: { id: number; name: string }[];
}

/** Состояние АТС и внутренние номера. `company` — только для системного администратора */
export const getPbxOverview = async (company: number | null): Promise<PbxOverview> => {
  const response = await apiClient.get('/tracking-numbers/pbx/', { params: clean({ company }) });
  return response.data;
};

/** Закрепить внутренний номер за сотрудником; `user: null` — снять */
export const assignExtension = async (
  payload: { extension: string; user: number | null; company: number | null }
): Promise<void> => {
  await apiClient.post('/tracking-numbers/assign/', clean({ company: payload.company, extension: payload.extension, user: payload.user }));
};

/** Длительность в виде «3:07» — секунды в таблице читаются плохо */
export const formatDuration = (seconds: number): string => {
  const total = Math.max(0, Math.round(seconds || 0));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  if (minutes < 60) {
    return `${minutes}:${String(rest).padStart(2, '0')}`;
  }
  const hours = Math.floor(minutes / 60);
  return `${hours}:${String(minutes % 60).padStart(2, '0')}:${String(rest).padStart(2, '0')}`;
};
