// src/utils/calendar.ts
//
// Даты для календарей: локальный день, сдвиг на дни, границы сетки месяца.

const pad = (value: number) => String(value).padStart(2, '0');
/** Локальная дата ГГГГ-ММ-ДД (toISOString сдвигал бы день по UTC) */
export const isoDay = (date: Date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
export const addDays = (date: Date, days: number) =>
  new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);
export const capitalize = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** Первый и последний день сетки месяца (с захватом соседних недель) */
export function gridRange(month: Date) {
  const first = new Date(month.getFullYear(), month.getMonth(), 1);
  const start = addDays(first, -((first.getDay() + 6) % 7));
  const last = new Date(month.getFullYear(), month.getMonth() + 1, 0);
  const end = addDays(last, 6 - ((last.getDay() + 6) % 7));
  return { start, end };
}

