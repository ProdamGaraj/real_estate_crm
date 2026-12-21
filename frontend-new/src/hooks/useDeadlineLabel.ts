// src/hooks/useDeadlineLabel.ts
//
// Подпись срока на карточках досок: «Просрочена 2 дн.» и «Нет задач» —
// красным, «Сегодня 15:00» — оранжевым, дальше — серым. Одна логика для
// доски заявок (ближайшая задача) и доски задач (срок самой задачи).

import { useTranslation } from 'react-i18next';
import { getDateLocale } from '../utils/dateLocale';

export type DeadlineTone = 'error' | 'warning' | 'muted';

export interface DeadlineLabel {
  text: string;
  tone: DeadlineTone;
}

export function useDeadlineLabel() {
  const { t, i18n } = useTranslation();
  return (deadline: string | null | undefined): DeadlineLabel | null => {
    if (!deadline) return null;
    const date = new Date(deadline);
    const now = new Date();
    const startOfDay = (value: Date) => new Date(value.getFullYear(), value.getMonth(), value.getDate()).getTime();
    const days = Math.round((startOfDay(date) - startOfDay(now)) / 86400000);
    const time = date.toLocaleTimeString(getDateLocale(i18n.language), { hour: '2-digit', minute: '2-digit' });
    if (date < now) return { text: t('kanban.task_overdue', { count: Math.max(1, -days) }), tone: 'error' };
    if (days === 0) return { text: t('kanban.task_today', { time }), tone: 'warning' };
    if (days === 1) return { text: t('kanban.task_tomorrow', { time }), tone: 'muted' };
    return { text: t('kanban.task_in_days', { count: days }), tone: 'muted' };
  };
}
