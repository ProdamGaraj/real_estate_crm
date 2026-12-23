// src/components/tasks/TaskFilterForm.tsx
//
// Поля окна «Фильтры задач». Отбор применяется сразу, как в остальных
// разделах: список обновляется, пока окно открыто, а «Сбросить все» и
// «Готово» — в подвале окна (FilterBar). Поиск — в строке над разделом.

import React from 'react';
import { Box, Chip, FormControl, Grid, InputLabel, MenuItem, OutlinedInput, Select, TextField } from '@mui/material';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { TaskFilters } from '../../api/tasks';
import { getCompanies } from '../../api/permissions';
import { usePeopleOptions } from '../../hooks/usePeopleOptions';
import { useAuthStore } from '../../store/authStore';
import { isSystemAdmin } from '../../utils/permissions';
import LocalizedDateField from '../common/LocalizedDateField';

interface TaskFilterFormProps {
  filters: TaskFilters;
  /** Изменение одного или нескольких полей; пустое значение снимает отбор */
  onChange: (patch: Partial<TaskFilters>) => void;
}

const STATUSES = ['NEW', 'IN_PROGRESS', 'REVIEW', 'BLOCKED', 'COMPLETED', 'CANCELLED'] as const;
const PRIORITIES = ['LOW', 'NORMAL', 'HIGH', 'URGENT'] as const;

const TaskFilterForm: React.FC<TaskFilterFormProps> = ({ filters, onChange }) => {
  const { t } = useTranslation();
  const { user } = useAuthStore();
  // Постановщики — из задач, которые видит сотрудник
  const creators = usePeopleOptions('/tasks/', true, 'creator');
  // Задачи разных компаний видит только системный администратор — ему и отбор по компании
  const admin = isSystemAdmin(user);
  const { data: companies } = useQuery({ queryKey: ['companies'], queryFn: () => getCompanies(), enabled: admin });

  // Несколько значений — метками внутри поля
  const multiSelect = (
    name: 'status' | 'priority', label: string, options: readonly string[], title: (code: string) => string,
  ) => (
    <FormControl fullWidth size="small">
      <InputLabel>{label}</InputLabel>
      <Select
        multiple
        value={filters[name] ?? []}
        input={<OutlinedInput label={label} />}
        onChange={(event) => {
          const value = event.target.value;
          const codes = typeof value === 'string' ? value.split(',') : value;
          onChange({ [name]: codes.length ? codes : undefined });
        }}
        renderValue={(selected) => (selected.length ? (
          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
            {selected.map((code) => <Chip key={code} label={title(code)} size="small" />)}
          </Box>
        ) : <em>{t('common.all')}</em>)}
      >
        {options.map((code) => <MenuItem key={code} value={code}>{title(code)}</MenuItem>)}
      </Select>
    </FormControl>
  );

  return (
    <Grid container spacing={2}>
      <Grid size={{ xs: 12, sm: 6 }}>
        {multiSelect('status', t('common.status'), STATUSES, (code) => t(`statuses.task.${code}`))}
      </Grid>
      <Grid size={{ xs: 12, sm: 6 }}>
        {multiSelect('priority', t('pages.tasks.priority'), PRIORITIES, (code) => t(`statuses.task_priority.${code}`))}
      </Grid>
      <Grid size={{ xs: 12, sm: 4 }}>
        <LocalizedDateField
          label={t('pages.tasks.deadline_from')}
          value={filters.deadline_from || null}
          onChange={(date) => onChange({ deadline_from: date || undefined })}
        />
      </Grid>
      <Grid size={{ xs: 12, sm: 4 }}>
        <LocalizedDateField
          label={t('pages.tasks.deadline_to')}
          value={filters.deadline_to || null}
          onChange={(date) => onChange({ deadline_to: date || undefined })}
        />
      </Grid>
      <Grid size={{ xs: 12, sm: 4 }}>
        <FormControl fullWidth size="small">
          <InputLabel>{t('pages.tasks.overdue')}</InputLabel>
          <Select
            label={t('pages.tasks.overdue')}
            value={filters.is_overdue === undefined ? '' : String(filters.is_overdue)}
            onChange={(event) => {
              const value = event.target.value;
              onChange({ is_overdue: value === '' ? undefined : value === 'true' });
            }}
          >
            <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
            <MenuItem value="true">{t('common.yes')}</MenuItem>
            <MenuItem value="false">{t('common.no')}</MenuItem>
          </Select>
        </FormControl>
      </Grid>
      <Grid size={{ xs: 12, sm: 4 }}>
        <FormControl fullWidth size="small">
          <InputLabel>{t('pages.tasks.author')}</InputLabel>
          <Select
            label={t('pages.tasks.author')}
            value={filters.creator === undefined ? '' : String(filters.creator)}
            onChange={(event) => onChange({ creator: event.target.value === '' ? undefined : String(event.target.value) })}
          >
            <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
            {creators.map((person) => <MenuItem key={person.key} value={person.key}>{person.name}</MenuItem>)}
          </Select>
        </FormControl>
      </Grid>
      <Grid size={{ xs: 12, sm: 4 }}>
        <LocalizedDateField
          label={t('list_filters.created_from')}
          value={filters.created_at_after || null}
          onChange={(date) => onChange({ created_at_after: date || undefined })}
        />
      </Grid>
      <Grid size={{ xs: 12, sm: 4 }}>
        <LocalizedDateField
          label={t('list_filters.created_to')}
          value={filters.created_at_before || null}
          onChange={(date) => onChange({ created_at_before: date || undefined })}
        />
      </Grid>
      <Grid size={{ xs: 12, sm: admin ? 4 : 6 }}>
        <TextField
          label={t('task_link.linked_to')}
          size="small"
          fullWidth
          value={filters.link ?? ''}
          onChange={(event) => onChange({ link: event.target.value || undefined })}
        />
      </Grid>
      {admin && (
        <Grid size={{ xs: 12, sm: 4 }}>
          <FormControl fullWidth size="small">
            <InputLabel>{t('common.company')}</InputLabel>
            <Select
              label={t('common.company')}
              value={filters.company === undefined ? '' : String(filters.company)}
              onChange={(event) => onChange({ company: event.target.value === '' ? undefined : Number(event.target.value) })}
            >
              <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
              {(companies ?? []).map((company) => <MenuItem key={company.id} value={company.id}>{company.name}</MenuItem>)}
            </Select>
          </FormControl>
        </Grid>
      )}
      <Grid size={{ xs: 12, sm: admin ? 4 : 6 }}>
        <TextField
          label={t('pages.tasks.tags')}
          size="small"
          fullWidth
          placeholder={t('pages.tasks.tags_placeholder')}
          value={filters.tags ?? ''}
          onChange={(event) => onChange({ tags: event.target.value || undefined })}
        />
      </Grid>
    </Grid>
  );
};

export default TaskFilterForm;
