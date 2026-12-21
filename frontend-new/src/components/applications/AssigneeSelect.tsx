// Выбор сотрудника, которому передают заявку
import { Autocomplete, TextField } from '@mui/material';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { getAssignees, type Assignee } from '../../api/leadOptions';

interface AssigneeSelectProps {
  /** Заявка, чья компания определяет список сотрудников */
  applicationId?: number;
  value: number | null;
  onChange: (id: number | null) => void;
  /** Кто ведёт заявку сейчас — его в списке нет */
  exclude?: number | null;
  autoFocus?: boolean;
}

export default function AssigneeSelect({ applicationId, value, onChange, exclude, autoFocus }: AssigneeSelectProps) {
  const { t } = useTranslation();
  const { data, isLoading } = useQuery({
    queryKey: ['assignees', applicationId ?? null], queryFn: () => getAssignees(applicationId),
  });
  const options = (data ?? []).filter((row) => row.id !== exclude);

  return (
    <Autocomplete<Assignee>
      options={options} loading={isLoading} size="small"
      value={options.find((row) => row.id === value) ?? null}
      onChange={(_, row) => onChange(row?.id ?? null)}
      getOptionLabel={(row) => row.name}
      getOptionKey={(row) => row.id}
      isOptionEqualToValue={(a, b) => a.id === b.id}
      renderInput={(params) => (
        <TextField {...params} required autoFocus={autoFocus} label={t('lead_fields.responsible')} />
      )}
    />
  );
}
