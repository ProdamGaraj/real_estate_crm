// src/utils/filterChips.ts
//
// Метки включённых отборов для FilterBar: по описанию полей и текущим
// значениям. Пустые значения меток не дают.

import type { FilterChip } from '../components/common/FilterBar';

export interface ChipDef {
  key: string;
  label: string;
  /** Как показать значение: имя статуса вместо кода, «да» вместо true */
  format?: (value: unknown) => string;
}

const isEmpty = (value: unknown) =>
  value === undefined || value === null || value === '' || value === false
  || (Array.isArray(value) && value.length === 0);

export function buildChips(
  values: Record<string, unknown>,
  defs: ChipDef[],
  clear: (key: string) => void,
): FilterChip[] {
  return defs
    .filter((def) => !isEmpty(values[def.key]))
    .map((def) => {
      const value = values[def.key];
      const text = def.format ? def.format(value) : Array.isArray(value) ? value.join(', ') : String(value);
      return { key: def.key, label: text ? `${def.label}: ${text}` : def.label, onDelete: () => clear(def.key) };
    });
}

/** Значение по id из справочника: «Проект: ЖК Нур» вместо «Проект: 3» */
export const byId = <T extends { id: number }>(rows: T[] | undefined, name: (row: T) => string) =>
  (value: unknown) => {
    const row = rows?.find((item) => String(item.id) === String(value));
    return row ? name(row) : String(value);
  };

/** Дата из ISO в местном виде */
export const asDate = (value: unknown) => {
  const date = new Date(String(value));
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleDateString();
};
