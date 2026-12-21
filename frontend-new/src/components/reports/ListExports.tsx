// src/components/reports/ListExports.tsx
//
// «Выгрузки»: любой список системы — одной кнопкой Excel, как в самом
// разделе (то же окно выбора столбцов и сводных листов, тот же выбор в
// браузере). Общий период переводится в отбор каждого списка по его главной
// дате; карточка показывается, только если раздел открыт сотруднику.
// Тонкие отборы (статус, менеджер…) — в самих разделах, у кнопки Excel там.

import { useMemo, useState } from 'react';
import { Box, Card, CardContent, FormControl, Grid, InputLabel, MenuItem, Select, Stack, Typography } from '@mui/material';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import ExportButton from '../common/ExportButton';
import LocalizedDateField from '../common/LocalizedDateField';
import { getProjects } from '../../api/projects';
import { useAuthStore } from '../../store/authStore';
import { hasPermission, type ResourceType } from '../../utils/permissions';
import { asDate } from '../../utils/filterChips';

interface ListDef {
  key: string;
  resource: ResourceType;
  endpoint: string;
  title: string;
  /** По какой дате отбирается период */
  dateBasis: string;
  /** Период → параметры отбора списка */
  period: (from: string, to: string) => Record<string, string>;
}

const range = (fromKey: string, toKey: string) => (from: string, to: string) => ({
  ...(from ? { [fromKey]: from } : {}),
  ...(to ? { [toKey]: to } : {}),
});

export default function ListExports() {
  const { t } = useTranslation();
  const { user } = useAuthStore();
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [projectId, setProjectId] = useState<number | ''>('');
  const [buildingId, setBuildingId] = useState<number | ''>('');

  const lists: ListDef[] = useMemo(() => [
    { key: 'applications', resource: 'APPLICATION', endpoint: '/applications/', title: t('pages.applications.title'),
      dateBasis: t('list_exports.by_created'), period: range('created_at_after', 'created_at_before') },
    { key: 'clients', resource: 'CLIENT', endpoint: '/clients/', title: t('pages.clients.title'),
      dateBasis: t('list_exports.by_created'), period: range('created_at_after', 'created_at_before') },
    { key: 'meetings', resource: 'MEETING', endpoint: '/meetings/', title: t('pages.meetings.title'),
      dateBasis: t('list_exports.by_meeting'), period: range('planned_date_after', 'planned_date_before') },
    { key: 'calls', resource: 'CALL', endpoint: '/calls/', title: t('calls.title'),
      dateBasis: t('list_exports.by_call'),
      period: (start, end) => ({ ...(start ? { date_from: `${start}T00:00:00` } : {}), ...(end ? { date_to: `${end}T23:59:59` } : {}) }) },
    { key: 'tasks', resource: 'TASK', endpoint: '/tasks/', title: t('pages.tasks.title'),
      dateBasis: t('list_exports.by_created'),
      period: (start, end) => ({ ...(start ? { created_at_from: `${start}T00:00:00` } : {}), ...(end ? { created_at_to: `${end}T23:59:59` } : {}) }) },
    { key: 'bookings', resource: 'BOOKING', endpoint: '/bookings/', title: t('pages.bookings.title'),
      dateBasis: t('list_exports.by_created'), period: range('created_at_after', 'created_at_before') },
    { key: 'deals', resource: 'DEAL', endpoint: '/deals/', title: t('pages.deals.title'),
      dateBasis: t('list_exports.by_contract'), period: range('contract_date_after', 'contract_date_before') },
    { key: 'payments', resource: 'PAYMENT', endpoint: '/finances/payments/', title: t('pages.finances.payment_list'),
      dateBasis: t('list_exports.by_due'), period: range('due_date_after', 'due_date_before') },
  ], [t]);

  const canUnits = hasPermission(user, 'VIEW', 'PROPERTY') && hasPermission(user, 'EXPORT', 'PROPERTY');
  const { data: projects } = useQuery({ queryKey: ['projects'], queryFn: () => getProjects(), enabled: canUnits });
  const buildings = (projects ?? []).find((project) => project.id === projectId)?.buildings ?? [];
  const periodChips = [
    ...(from ? [{ key: 'from', label: `${t('report_builder.from')}: ${asDate(from)}`, onDelete: () => setFrom('') }] : []),
    ...(to ? [{ key: 'to', label: `${t('report_builder.to')}: ${asDate(to)}`, onDelete: () => setTo('') }] : []),
  ];
  // Просмотра мало: выгрузка — отдельное право раздела
  const visible = lists.filter((list) =>
    hasPermission(user, 'VIEW', list.resource) && hasPermission(user, 'EXPORT', list.resource));

  return (
    <Box>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t('list_exports.hint')}</Typography>
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} sx={{ mb: 2, maxWidth: 520 }}>
        <LocalizedDateField label={t('report_builder.from')} value={from || null} onChange={(value) => setFrom(value ?? '')} />
        <LocalizedDateField label={t('report_builder.to')} value={to || null} onChange={(value) => setTo(value ?? '')} />
      </Stack>

      <Grid container spacing={2}>
        {visible.map((list) => (
          <Grid key={list.key} size={{ xs: 12, sm: 6, lg: 4 }}>
            <Card variant="outlined" sx={{ height: '100%' }}>
              <CardContent sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>{list.title}</Typography>
                  <Typography variant="caption" color="text.secondary">
                    {from || to ? list.dateBasis : t('list_exports.whole_list')}
                  </Typography>
                </Box>
                <ExportButton resource={list.resource} endpoint={list.endpoint} filters={list.period(from, to)} storageKey={list.key}
                  chips={from || to ? periodChips : []} />
              </CardContent>
            </Card>
          </Grid>
        ))}

        {canUnits && (
          <Grid size={{ xs: 12, sm: 6, lg: 4 }}>
            <Card variant="outlined" sx={{ height: '100%' }}>
              <CardContent>
                <Stack direction="row" alignItems="center" spacing={2} sx={{ mb: 1.5 }}>
                  <Box sx={{ flex: 1 }}>
                    <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>{t('list_exports.units')}</Typography>
                    <Typography variant="caption" color="text.secondary">{t('list_exports.units_hint')}</Typography>
                  </Box>
                  {projectId && buildingId ? (
                    <ExportButton resource="PROPERTY" endpoint={`/projects/${projectId}/buildings/${buildingId}/properties/`} filters={{}}
                      storageKey="units" />
                  ) : null}
                </Stack>
                <Stack direction="row" spacing={1}>
                  <FormControl fullWidth size="small">
                    <InputLabel>{t('report_builder.project')}</InputLabel>
                    <Select label={t('report_builder.project')} value={projectId}
                      onChange={(event) => { const value = String(event.target.value); setProjectId(value ? Number(value) : ''); setBuildingId(''); }}>
                      <MenuItem value=""><em>{t('common.not_selected')}</em></MenuItem>
                      {(projects ?? []).map((project) => <MenuItem key={project.id} value={project.id}>{project.name}</MenuItem>)}
                    </Select>
                  </FormControl>
                  <FormControl fullWidth size="small" disabled={!projectId}>
                    <InputLabel>{t('list_filters.building')}</InputLabel>
                    <Select label={t('list_filters.building')} value={buildingId}
                      onChange={(event) => { const value = String(event.target.value); setBuildingId(value ? Number(value) : ''); }}>
                      <MenuItem value=""><em>{t('common.not_selected')}</em></MenuItem>
                      {buildings.map((building) => <MenuItem key={building.id} value={building.id}>{building.name}</MenuItem>)}
                    </Select>
                  </FormControl>
                </Stack>
              </CardContent>
            </Card>
          </Grid>
        )}
      </Grid>
    </Box>
  );
}
