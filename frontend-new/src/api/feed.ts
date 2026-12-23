// src/api/feed.ts
//
// Лента карточки заявки и клиента: журнал, заметки, задачи, звонки, встречи и SMS
// одним списком по времени. Каждый вид событий сервер отбирает по правам:
// без права видеть звонки их не будет и в ленте.

import apiClient from './axios';

interface FeedEventBase {
  /** Уникален в пределах ленты: «call-15», «note-3» */
  id: string;
  /** Когда событие случилось (ISO). У задачи — когда её поставили */
  at: string | null;
  /** Кто: автор записи, менеджер звонка, постановщик задачи */
  user: string | null;
}

export interface FeedLogEvent extends FeedEventBase {
  kind: 'log';
  action: string;
}

export interface FeedNoteEvent extends FeedEventBase {
  kind: 'note';
  note_id: number;
  text: string;
  application_id: number | null;
}

export interface FeedTaskEvent extends FeedEventBase {
  kind: 'task';
  task_id: number;
  title: string;
  description: string;
  status: 'NEW' | 'IN_PROGRESS' | 'REVIEW' | 'COMPLETED' | 'CANCELLED' | 'BLOCKED';
  deadline: string | null;
  assignee: string | null;
  is_overdue: boolean;
  application_id: number | null;
}

export interface FeedCallEvent extends FeedEventBase {
  kind: 'call';
  call_id: number;
  direction: 'in' | 'out';
  status: 'answered' | 'no_answer' | 'busy' | 'failed' | 'canceled';
  talk_sec: number;
  duration_sec: number;
  client_phone: string;
  comment: string;
  recording: { id: number; status: 'pending' | 'ready' | 'failed' | 'expired'; duration_sec: number } | null;
}

export interface FeedMeetingEvent extends FeedEventBase {
  kind: 'meeting';
  meeting_id: number;
  status: string;
  planned_date: string | null;
  executor: string | null;
  comment: string;
}

export interface FeedSmsEvent extends FeedEventBase {
  kind: 'sms';
  text: string;
  phone: string;
  purpose: 'TEST' | 'MANUAL' | 'PAYMENT_REMINDER';
  status: 'PENDING' | 'SENT' | 'DELIVERED' | 'UNDELIVERED' | 'FAILED';
}

export type FeedEvent =
  FeedLogEvent | FeedNoteEvent | FeedTaskEvent | FeedCallEvent | FeedMeetingEvent | FeedSmsEvent;

export interface Feed {
  results: FeedEvent[];
  /** Событий больше, чем отдано: показаны последние */
  truncated: boolean;
}

/** Чья лента: заявки или клиента */
export interface FeedTarget {
  kind: 'application' | 'client';
  id: number;
}

const basePath = (target: FeedTarget) =>
  target.kind === 'application' ? `/applications/${target.id}` : `/clients/${target.id}`;

export const feedQueryKey = (target: FeedTarget) => ['feed', target.kind, target.id] as const;

export const getFeed = async (target: FeedTarget): Promise<Feed> => {
  const response = await apiClient.get(`${basePath(target)}/feed/`);
  return response.data;
};

export const addNote = async (target: FeedTarget, text: string): Promise<FeedNoteEvent> => {
  const response = await apiClient.post(`${basePath(target)}/notes/`, { text });
  return response.data;
};
