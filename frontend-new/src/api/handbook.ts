// real_estate_crm/frontend-new/src/api/handbook.ts
//
// Раздел «Учебник»: учебники по ролям (видят все) и документы — ГОСТ,
// техническая документация (по праву «Документация»).

import apiClient from './axios';

export type HandbookLanguage = 'ru' | 'uz';

/** Глава и разделы CRM, о которых она рассказывает */
export interface ChapterInfo {
  id: string;
  title: string;
  routes: string[];
}

export interface TutorialInfo {
  id: string;
  languages: Record<HandbookLanguage, ChapterInfo[]>;
}

export interface HandbookFile {
  type: 'pdf' | 'docx' | 'md';
  size: number;
  /** Подписанная ссылка относительно адреса API; срок действия — час */
  url: string;
}

export interface HandbookDocument {
  id: string;
  group: 'gost' | 'tech' | 'project';
  title: string;
  note: string;
  files: HandbookFile[];
}

export interface Handbook {
  tutorials: TutorialInfo[];
  can_view_documents: boolean;
  documents: HandbookDocument[];
}

export async function getHandbook(): Promise<Handbook> {
  return (await apiClient.get<Handbook>('/handbook/')).data;
}

export async function getTutorial(id: string, language: HandbookLanguage): Promise<string> {
  return (await apiClient.get<{ html: string }>(`/handbook/tutorials/${id}/${language}/`)).data.html;
}

/** Учебник одним файлом: открывается без сети, есть печать */
export async function downloadTutorial(id: string, language: HandbookLanguage, name: string): Promise<void> {
  const { data } = await apiClient.get(`/handbook/tutorials/${id}/${language}/file/`, { responseType: 'blob' });
  const url = window.URL.createObjectURL(new Blob([data], { type: 'text/html' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = `${name}.html`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(url);
}

export function documentUrl(file: HandbookFile, download = false): string {
  const base = String(apiClient.defaults.baseURL ?? '/api').replace(/\/$/, '');
  return `${base}/${file.url}${download ? '&download=1' : ''}`;
}

export async function getDocumentText(file: HandbookFile): Promise<string> {
  const response = await fetch(documentUrl(file));
  if (!response.ok) throw new Error(String(response.status));
  return response.text();
}
