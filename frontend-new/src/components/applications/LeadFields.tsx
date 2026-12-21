// Поля-меню заявки: качество лида, тип клиента, взнос, площадь… Одни и те же
// в карточке заявки и в окне перехода на этап.

import { FormControl, FormHelperText, Grid, InputLabel, MenuItem, Select } from '@mui/material';
import { useTranslation } from 'react-i18next';
import { type LeadField, type LeadValues } from '../../api/leadOptions';
import { optionLabel, useLeadOptions } from '../../hooks/useLeadOptions';

interface LeadFieldsProps {
  fields: readonly LeadField[];
  values: LeadValues;
  onChange: (field: LeadField, value: number | null) => void;
  /** Чего не хватает для этапа — подсвечивается */
  missing?: readonly string[];
  required?: boolean;
  disabled?: boolean;
  columns?: 1 | 2;
}

export default function LeadFields({ fields, values, onChange, missing = [], required, disabled, columns = 2 }: LeadFieldsProps) {
  const { t, i18n } = useTranslation();
  const { optionsFor } = useLeadOptions();

  return (
    <Grid container spacing={2}>
      {fields.map((field) => {
        const value = values[field] ?? null;
        const isMissing = missing.includes(field) && !value;
        const label = t(`lead_fields.${field}`);
        return (
          <Grid key={field} size={{ xs: 12, sm: columns === 2 ? 6 : 12 }}>
            <FormControl fullWidth size="small" disabled={disabled} required={required} error={isMissing && !required}>
              <InputLabel id={`lead-${field}`}>{label}</InputLabel>
              <Select
                labelId={`lead-${field}`} label={label} value={value ? String(value) : ''} displayEmpty
                onChange={(event) => onChange(field, event.target.value ? Number(event.target.value) : null)}
                renderValue={(id) => {
                  const option = optionsFor(field, value).find((row) => String(row.id) === id);
                  return option ? optionLabel(option, i18n.language) : t('lead_fields.not_set');
                }}
              >
                <MenuItem value=""><em>{t('lead_fields.not_set')}</em></MenuItem>
                {optionsFor(field, value).map((option) => (
                  <MenuItem key={option.id} value={String(option.id)}>{optionLabel(option, i18n.language)}</MenuItem>
                ))}
              </Select>
              {isMissing && !required && <FormHelperText>{t('lead_fields.needed_for_stage')}</FormHelperText>}
            </FormControl>
          </Grid>
        );
      })}
    </Grid>
  );
}
