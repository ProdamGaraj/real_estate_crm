// src/components/common/YesNoSelect.tsx
//
// Отбор «не важно / да / нет» для окна фильтров: «договор оформлен»,
// «подписан клиентом», «со скидкой». Значение — строка, как её ждёт
// BooleanFilter на сервере: '' (не важно), 'true' или 'false'.

import { FormControl, InputLabel, MenuItem, Select } from '@mui/material';
import { useTranslation } from 'react-i18next';

export type YesNo = '' | 'true' | 'false';

interface YesNoSelectProps {
  label: string;
  value: YesNo | undefined;
  onChange: (value: YesNo) => void;
  /** Подписи вместо «Да» и «Нет»: «Оформлен», «Без договора» */
  yesLabel?: string;
  noLabel?: string;
}

export default function YesNoSelect({ label, value, onChange, yesLabel, noLabel }: YesNoSelectProps) {
  const { t } = useTranslation();
  return (
    <FormControl fullWidth size="small">
      <InputLabel>{label}</InputLabel>
      <Select label={label} value={value ?? ''} onChange={(event) => onChange(event.target.value as YesNo)}>
        <MenuItem value=""><em>{t('list_filters.any')}</em></MenuItem>
        <MenuItem value="true">{yesLabel ?? t('common.yes')}</MenuItem>
        <MenuItem value="false">{noLabel ?? t('common.no')}</MenuItem>
      </Select>
    </FormControl>
  );
}
