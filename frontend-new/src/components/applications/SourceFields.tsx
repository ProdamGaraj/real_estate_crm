// real_estate_crm/frontend-new/src/components/applications/SourceFields.tsx

/**
 * Выбор происхождения заявки: тип («Соц.сети») и источник («Instagram»).
 *
 * Источник — только из справочника, без свободного текста: иначе
 * «Инстаграм», «инста» и «instagram» в отчёте стали бы тремя источниками.
 * Он необязателен: для «Офиса» или «Звонка» уточнять бывает нечего.
 */

import { MenuItem, TextField } from '@mui/material';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { getLeadSources, LEAD_SOURCE_TYPES, type LeadSourceType } from '../../api/leadSources';
import { translateApplicationSource } from '../../utils/translations';

export interface SourceValue {
  source: LeadSourceType;
  lead_source: number | null;
}

interface SourceFieldsProps {
  value: SourceValue;
  onChange: (value: SourceValue) => void;
  disabled?: boolean;
  /** Название выбранного источника: он мог быть отключён и выпасть из списка */
  currentName?: string | null;
}

export default function SourceFields({ value, onChange, disabled, currentName }: SourceFieldsProps) {
  const { t } = useTranslation();
  const { data } = useQuery({ queryKey: ['leadSources', 'active'], queryFn: () => getLeadSources(true) });
  const options = (data ?? []).filter((row) => row.source_type === value.source);
  const missing = value.lead_source !== null && !options.some((row) => row.id === value.lead_source);

  return (
    <>
      <TextField
        select fullWidth required disabled={disabled} label={t('pages.lead_sources.type')} value={value.source}
        // Источник принадлежит типу: при смене типа прежний больше не подходит
        onChange={(e) => onChange({ source: e.target.value as LeadSourceType, lead_source: null })}
      >
        {LEAD_SOURCE_TYPES.map((type) => (
          <MenuItem key={type} value={type}>{translateApplicationSource(type)}</MenuItem>
        ))}
      </TextField>
      <TextField
        select fullWidth disabled={disabled || (!options.length && !missing)} label={t('pages.lead_sources.source')}
        value={value.lead_source ?? ''}
        onChange={(e) => onChange({ ...value, lead_source: e.target.value === '' ? null : Number(e.target.value) })}
      >
        <MenuItem value=""><em>{t('common.not_selected')}</em></MenuItem>
        {missing && <MenuItem value={value.lead_source ?? ''}>{currentName || value.lead_source}</MenuItem>}
        {options.map((row) => <MenuItem key={row.id} value={row.id}>{row.name}</MenuItem>)}
      </TextField>
    </>
  );
}
