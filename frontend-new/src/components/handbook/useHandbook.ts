// Данные учебника: оглавление раздела, главы выбранного учебника и прогресс.

import { useEffect, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { getHandbook, getTutorial } from '../../api/handbook';
import type { HandbookLanguage } from '../../api/handbook';
import { useAuthStore } from '../../store/authStore';
import { useHandbookStore } from '../../store/handbookStore';
import { parseTutorial } from './chapters';
import type { Chapter } from './chapters';
import { suggestTutorial } from './suggest';

/** Ссылки на документы живут час — оглавление обновляется раньше */
const FRESH = 30 * 60 * 1000;

export function useHandbookIndex() {
  const signedIn = useAuthStore((state) => state.isAuthenticated && !state.isRestoring);
  const userId = useAuthStore((state) => state.user?.id);
  // Отвечает только тем, кому положено: у другого пользователя список другой
  return useQuery({
    queryKey: ['handbook', userId], queryFn: getHandbook, enabled: signedIn,
    staleTime: FRESH, refetchInterval: FRESH,
  });
}

export function tutorialQuery(id: string, language: HandbookLanguage) {
  return {
    queryKey: ['handbook', 'tutorial', id, language],
    queryFn: async (): Promise<Chapter[]> => parseTutorial(await getTutorial(id, language)),
    staleTime: FRESH,
  };
}

/** Какой учебник и на каком языке читает пользователь */
export function useHandbookChoice() {
  const { i18n } = useTranslation();
  const user = useAuthStore((state) => state.user);
  const load = useHandbookStore((state) => state.load);
  const chosen = useHandbookStore((state) => state.tutorial);
  const chosenLanguage = useHandbookStore((state) => state.language);
  useEffect(() => {
    if (user) load(user.id);
  }, [user, load]);
  const suggested = useMemo(() => suggestTutorial(user), [user]);
  // Учебники есть на русском и узбекском; при английском интерфейсе — русский
  const language: HandbookLanguage = chosenLanguage ?? (i18n.language === 'uz' ? 'uz' : 'ru');
  return { user, suggested, tutorial: chosen ?? suggested, language };
}

export function useTutorial(id: string, language: HandbookLanguage) {
  const signedIn = useAuthStore((state) => state.isAuthenticated && !state.isRestoring);
  return useQuery({ ...tutorialQuery(id, language), enabled: signedIn });
}
