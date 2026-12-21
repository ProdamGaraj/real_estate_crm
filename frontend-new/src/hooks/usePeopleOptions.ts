// src/hooks/usePeopleOptions.ts
//
// Варианты кружков сотрудников для раздела и перевод значения фильтра
// («3,7») в выбор и обратно. Сам кружок — components/common/PeopleFilter.tsx.

import { useQuery } from '@tanstack/react-query';
import apiClient from '../api/axios';

export interface PersonOption {
  key: string;
  name: string;
  seed?: number | string | null;
  /** Сколько записей у человека — для подсказки и порядка */
  count?: number;
}

interface PeopleOptionRow {
  id: number;
  name: string;
  count: number;
}

/**
 * Сотрудники для отбора: адрес списка, например '/tasks/'. `field` — другое
 * поле сотрудника того же списка (у встреч — 'creator', «Кто назначил»).
 */
export function usePeopleOptions(endpoint: string, enabled = true, field?: string): PersonOption[] {
  const { data } = useQuery({
    queryKey: ['people-options', endpoint, field ?? ''],
    queryFn: async () => (await apiClient.get<PeopleOptionRow[]>(endpoint, {
      params: { people: 'options', ...(field ? { field } : {}) },
    })).data,
    enabled,
    staleTime: 5 * 60 * 1000,
  });
  return (data ?? []).map((row) => ({ key: String(row.id), name: row.name, seed: row.id, count: row.count }));
}

/** Значение фильтра «3,7» (или число) → ['3', '7'] */
export const splitPeople = (value: unknown): string[] =>
  value === undefined || value === null || value === '' ? [] : String(value).split(',').filter(Boolean);

/** ['3', '7'] → «3,7»; пустой выбор снимает отбор */
export const joinPeople = (keys: string[]): string | undefined => (keys.length ? keys.join(',') : undefined);

/**
 * Имена выбранных — для метки в окне выгрузки. Больше трёх — первые три и
 * «+N»: тридцать имён метка всё равно не вместила бы.
 */
export const peopleNames = (options: PersonOption[], value: unknown) => {
  const names = splitPeople(value).map((key) => options.find((person) => person.key === key)?.name ?? `#${key}`);
  return names.length > 3 ? `${names.slice(0, 3).join(', ')} +${names.length - 3}` : names.join(', ');
};
