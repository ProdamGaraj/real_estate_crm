// real_estate_crm/frontend-new/src/store/handbookStore.ts
//
// Учебник: открыта ли панель рядом со страницей, что в ней читают и что уже
// пройдено. Прогресс и выбранный учебник лежат в браузере, отдельно на
// каждого пользователя: за одним компьютером могут работать двое.

import { create } from 'zustand';
import type { HandbookLanguage } from '../api/handbook';

interface Saved {
  tutorial: string | null;
  language: HandbookLanguage | null;
  /** «manager:c3» — глава пройдена, «manager:c3.0.1» — отмечен шаг */
  done: Record<string, true>;
}

interface HandbookState extends Saved {
  userId: number | null;
  open: boolean;
  /** Глава в панели; null — оглавление */
  chapter: string | null;
  /** Ответ на нажатие: «кнопки сейчас не видно», «раздел закрыт» */
  message: string | null;
  setMessage: (message: string | null) => void;
  load: (userId: number) => void;
  openPanel: (chapter: string | null) => void;
  closePanel: () => void;
  setChapter: (chapter: string | null) => void;
  setTutorial: (tutorial: string) => void;
  setLanguage: (language: HandbookLanguage) => void;
  setDone: (key: string, value: boolean) => void;
}

const EMPTY: Saved = { tutorial: null, language: null, done: {} };
const storageKey = (userId: number) => `handbook:${userId}`;

function read(userId: number): Saved {
  try {
    return { ...EMPTY, ...JSON.parse(localStorage.getItem(storageKey(userId)) || '{}') };
  } catch {
    return EMPTY;
  }
}

export const useHandbookStore = create<HandbookState>()((set, get) => {
  const save = (patch: Partial<Saved>) => {
    set(patch);
    const { userId, tutorial, language, done } = get();
    if (userId === null) return;
    try {
      localStorage.setItem(storageKey(userId), JSON.stringify({ tutorial, language, done }));
    } catch {
      // Хранилище закрыто или переполнено: отметки проживут до перезагрузки
    }
  };
  return {
    ...EMPTY,
    userId: null,
    open: false,
    chapter: null,
    message: null,
    setMessage: (message) => set({ message }),
    load: (userId) => {
      if (get().userId !== userId) set({ ...read(userId), userId, open: false, chapter: null });
    },
    openPanel: (chapter) => set({ open: true, chapter }),
    closePanel: () => set({ open: false }),
    setChapter: (chapter) => set({ chapter }),
    setTutorial: (tutorial) => save({ tutorial }),
    setLanguage: (language) => save({ language }),
    setDone: (key, value) => {
      const done = { ...get().done };
      if (value) done[key] = true;
      else delete done[key];
      save({ done });
    },
  };
});
