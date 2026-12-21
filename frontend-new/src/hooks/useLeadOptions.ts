// Варианты полей-меню заявки: загрузка, названия на языке интерфейса и
// проверка, чего не хватает для этапа
import { useCallback, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import {
  getLeadOptions, type LeadField, type LeadOption, type LeadValues, type RequirableField,
} from '../api/leadOptions';

export const optionLabel = (option: LeadOption, language: string) => {
  const lang = language.slice(0, 2);
  return (lang === 'en' && option.name_en) || (lang === 'uz' && option.name_uz) || option.name;
};

export function useLeadOptions() {
  const { i18n } = useTranslation();
  const { data } = useQuery({
    queryKey: ['leadOptions'], queryFn: getLeadOptions, staleTime: 5 * 60 * 1000,
  });

  const byId = useMemo(() => new Map((data ?? []).map((option) => [option.id, option])), [data]);
  const label = useCallback((id: number | null | undefined) => {
    const option = id ? byId.get(id) : undefined;
    return option ? optionLabel(option, i18n.language) : '';
  }, [byId, i18n.language]);
  /** Варианты поля для выбора: действующие и тот, что уже стоит в заявке */
  const optionsFor = useCallback((field: LeadField, current?: number | null) =>
    (data ?? []).filter((option) => option.field === field && (option.is_active || option.id === current)), [data]);

  return { options: data, byId, label, optionsFor };
}

/** Обязательные поля этапа, которых ещё нет. Окончательно проверяет сервер */
export function missingFields(
  required: RequirableField[] | undefined, values: LeadValues, responsibleId: number | null | undefined,
): RequirableField[] {
  return (required ?? []).filter((key) => (key === 'responsible' ? !responsibleId : !values[key]));
}
