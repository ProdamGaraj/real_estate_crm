// src/utils/people.ts
//
// Кружки сотрудников на досках и в фильтрах: инициалы и постоянный цвет.

/** «Нодир Саидов» → «НС» */
export const initials = (name: string | null | undefined) => {
  if (!name) return '?';
  const parts = name.trim().split(/\s+/);
  return (parts.length > 1 ? parts[0][0] + parts[1][0] : name.slice(0, 2)).toUpperCase();
};

const PALETTE = ['#2c3e50', '#8d6e63', '#00897b', '#5e35b1', '#c0392b', '#1565c0', '#6d4c41', '#2e7d32'];

/** Цвет кружка: один и тот же у одного человека на всех экранах */
export const avatarColor = (seed: number | string | null | undefined) => {
  const text = String(seed ?? '');
  let hash = 0;
  for (let i = 0; i < text.length; i += 1) hash = (hash * 31 + text.charCodeAt(i)) >>> 0;
  return PALETTE[hash % PALETTE.length];
};
