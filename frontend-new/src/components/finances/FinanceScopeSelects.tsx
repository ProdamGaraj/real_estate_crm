// src/components/finances/FinanceScopeSelects.tsx
//
// Фильтры вкладок бухгалтерии: проект и ответственный менеджер.

import { MenuItem, TextField } from '@mui/material';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { getProjects } from '../../api/projects';
import { getUsers } from '../../api/users';
import type { FinanceScopeFilters } from '../../api/finances';

interface Props {
  value: FinanceScopeFilters;
  onChange: (value: FinanceScopeFilters) => void;
}

export default function FinanceScopeSelects({ value, onChange }: Props) {
  const { t } = useTranslation();
  const { data: projects } = useQuery({ queryKey: ['projects'], queryFn: () => getProjects() });
  const { data: users } = useQuery({ queryKey: ['users'], queryFn: getUsers });

  return (
    <>
      <TextField
        select
        size="small"
        label={t('finance_tabs.project')}
        value={value.project ?? ''}
        onChange={(event) => onChange({ ...value, project: event.target.value === '' ? '' : Number(event.target.value) })}
        sx={{ minWidth: 150 }}
      >
        <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
        {(projects ?? []).map((project) => <MenuItem key={project.id} value={project.id}>{project.name}</MenuItem>)}
      </TextField>
      <TextField
        select
        size="small"
        label={t('finance_tabs.manager')}
        value={value.manager ?? ''}
        onChange={(event) => onChange({ ...value, manager: event.target.value === '' ? '' : Number(event.target.value) })}
        sx={{ minWidth: 150 }}
      >
        <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
        {(users ?? []).map((row) => (
          <MenuItem key={row.id} value={row.id}>{`${row.first_name} ${row.last_name}`.trim() || row.username}</MenuItem>
        ))}
      </TextField>
    </>
  );
}
