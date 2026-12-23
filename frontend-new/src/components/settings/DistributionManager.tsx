// src/components/settings/DistributionManager.tsx
//
// «Настройки → Распределение»: одна очередь заявок на компанию.
//
// Сверху — общие правила: сколько минут даётся, чтобы взять заявку, и кому
// сообщать, если её никто не взял. Ниже — группы в порядке проверки: заявка
// уходит в первую, чьи условия подходят; группа без условий принимает всё
// остальное. У каждой группы видно, кто сейчас на смене и что ждёт в очереди.

import { useEffect, useMemo, useState } from 'react';
import {
  Alert, Autocomplete, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle,
  Divider, FormControl, FormControlLabel, IconButton, InputLabel, MenuItem, Paper, Select, Stack, Switch,
  TextField, Tooltip, Typography,
} from '@mui/material';
import {
  Add as AddIcon, ArrowDownward as DownIcon, ArrowUpward as UpIcon, Delete as DeleteIcon, Edit as EditIcon,
} from '@mui/icons-material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import {
  createDistributionGroup, deleteDistributionGroup, getDistributionEmployees, getDistributionGroups,
  getDistributionSettings, reorderDistributionGroups, updateDistributionGroup, updateDistributionSettings,
  type DistributionGroup, type DistributionGroupPayload, type DistributionPerson,
} from '../../api/distribution';
import { getLeadSources, LEAD_SOURCE_TYPES, type LeadSourceType } from '../../api/leadSources';
import { getMetaLeadSources } from '../../api/metaLeads';
import { getCompanies } from '../../api/permissions';
import { getProjects } from '../../api/projects';
import { useAuthStore } from '../../store/authStore';
import { extractApiError } from '../../utils/apiError';
import { hasPermission, isSystemAdmin } from '../../utils/permissions';
import { translateApplicationSource } from '../../utils/translations';
import PeoplePicker from '../distribution/PeoplePicker';

const KEY = ['distribution'];

/** Справочники для условий: загружаются один раз на вкладку */
function useReferences(company: number | null) {
  const { user } = useAuthStore();
  const leadSources = useQuery({ queryKey: ['leadSources', 'all'], queryFn: () => getLeadSources() });
  const projects = useQuery({ queryKey: ['projects'], queryFn: () => getProjects() });
  // Подключения Meta видят те, кто ведёт рекламу; без права условие просто не показываем
  const meta = useQuery({
    queryKey: ['metaLeadSources'], queryFn: getMetaLeadSources, retry: false,
    enabled: hasPermission(user, 'VIEW', 'PARTNER_API_KEY'),
  });
  const ownCompany = (row: { company?: number | null }) => !company || row.company == null || row.company === company;
  return {
    leadSources: leadSources.data ?? [],
    projects: (projects.data ?? []).filter(ownCompany),
    metaSources: (meta.data ?? []).filter(ownCompany),
    metaAvailable: meta.isSuccess,
  };
}

function SettingsCard({ company, employees, canEdit }: { company: number | null; employees: DistributionPerson[]; canEdit: boolean }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { data } = useQuery({ queryKey: [...KEY, 'settings', company], queryFn: () => getDistributionSettings(company) });
  const [minutes, setMinutes] = useState('');
  const [notify, setNotify] = useState<DistributionPerson[]>([]);
  useEffect(() => {
    if (data) {
      setMinutes(String(data.take_minutes));
      setNotify(data.notify_data);
    }
  }, [data]);
  const save = useMutation({
    mutationFn: () => updateDistributionSettings({ take_minutes: Number(minutes), notify: notify.map((row) => row.id) }, company),
    onSuccess: (saved) => queryClient.setQueryData([...KEY, 'settings', company], saved),
  });
  if (!data) return <CircularProgress size={24} />;
  const dirty = String(data.take_minutes) !== minutes
    || data.notify_data.map((row) => row.id).join() !== notify.map((row) => row.id).join();

  return (
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Typography variant="subtitle1" fontWeight="medium" sx={{ mb: 2 }}>{t('distribution.settings_title')}</Typography>
      <Stack spacing={2}>
        {save.isError && <Alert severity="error">{extractApiError(save.error, t('errors.update_error'))}</Alert>}
        <TextField
          type="number" label={t('distribution.take_minutes')} value={minutes} disabled={!canEdit}
          onChange={(event) => setMinutes(event.target.value)}
          helperText={t('distribution.take_minutes_hint')}
          slotProps={{ htmlInput: { min: 1, max: 1440 } }} sx={{ maxWidth: 420 }}
        />
        <PeoplePicker
          employees={employees} value={notify} onChange={setNotify} bulk={false} disabled={!canEdit}
          label={t('distribution.notify')} helperText={t('distribution.notify_hint')}
        />
        {canEdit && (
          <Box>
            <Button variant="contained" disabled={!dirty || !Number(minutes) || save.isPending} onClick={() => save.mutate()}>
              {save.isPending ? t('common.saving') : t('common.save')}
            </Button>
            {save.isSuccess && !dirty && (
              <Typography component="span" variant="body2" color="success.main" sx={{ ml: 2 }}>{t('distribution.saved')}</Typography>
            )}
          </Box>
        )}
      </Stack>
    </Paper>
  );
}

interface GroupDialogProps {
  group: DistributionGroup | null;
  company: number | null;
  employees: DistributionPerson[];
  onClose: () => void;
  onSaved: () => void;
}

function GroupDialog({ group, company, employees, onClose, onSaved }: GroupDialogProps) {
  const { t } = useTranslation();
  const refs = useReferences(company);
  const [name, setName] = useState(group?.name ?? '');
  const [isActive, setIsActive] = useState(group?.is_active ?? true);
  // Участники — те же объекты, что в списке сотрудников: с ролями и сменой
  const [participants, setParticipants] = useState<DistributionPerson[]>(() => (group?.participants_data ?? [])
    .map((person) => employees.find((row) => row.id === person.id) ?? person));
  const [sourceTypes, setSourceTypes] = useState<LeadSourceType[]>(group?.source_types ?? []);
  const [leadSources, setLeadSources] = useState<number[]>(group?.lead_sources ?? []);
  const [keywords, setKeywords] = useState(group?.campaign_keywords ?? '');
  const [projects, setProjects] = useState<number[]>(group?.projects ?? []);
  const [metaSources, setMetaSources] = useState<number[]>(group?.meta_sources ?? []);

  const mutation = useMutation({
    mutationFn: () => {
      const payload: DistributionGroupPayload = {
        name: name.trim(), is_active: isActive, participants: participants.map((row) => row.id),
        source_types: sourceTypes, lead_sources: leadSources, campaign_keywords: keywords,
        projects, ...(refs.metaAvailable ? { meta_sources: metaSources } : {}),
      };
      return group ? updateDistributionGroup(group.id, payload) : createDistributionGroup(payload, company);
    },
    onSuccess: onSaved,
  });

  const pick = <T extends { id: number; name: string }>(options: T[], ids: number[]) => options.filter((row) => ids.includes(row.id));

  return (
    <Dialog open onClose={onClose} maxWidth="md" fullWidth>
      <DialogTitle>{t('distribution.edit_group')}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 1 }}>
          {mutation.isError && <Alert severity="error">{extractApiError(mutation.error, t('errors.update_error'))}</Alert>}
          <TextField label={t('distribution.group_name')} value={name} onChange={(event) => setName(event.target.value)} required fullWidth />
          <FormControlLabel
            control={<Switch checked={isActive} onChange={(event) => setIsActive(event.target.checked)} />}
            label={t('distribution.group_active')}
          />
          <PeoplePicker
            employees={employees} value={participants} onChange={setParticipants}
            label={t('distribution.participants')} helperText={t('distribution.participants_hint')}
          />
          {!participants.length && <Alert severity="warning">{t('distribution.no_participants')}</Alert>}

          <Divider />
          <Typography variant="subtitle2">{t('distribution.conditions')}</Typography>
          <Typography variant="body2" color="text.secondary">{t('distribution.conditions_hint')}</Typography>
          <FormControl fullWidth>
            <InputLabel>{t('distribution.source_types')}</InputLabel>
            <Select
              multiple label={t('distribution.source_types')} value={sourceTypes}
              onChange={(event) => setSourceTypes(event.target.value as LeadSourceType[])}
              renderValue={(selected) => (
                <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                  {selected.map((code) => <Chip key={code} size="small" label={translateApplicationSource(code)} />)}
                </Box>
              )}
            >
              {LEAD_SOURCE_TYPES.map((code) => <MenuItem key={code} value={code}>{translateApplicationSource(code)}</MenuItem>)}
            </Select>
          </FormControl>
          <Autocomplete
            multiple options={refs.leadSources} value={pick(refs.leadSources, leadSources)}
            onChange={(_, value) => setLeadSources(value.map((row) => row.id))}
            getOptionLabel={(row) => row.name} isOptionEqualToValue={(a, b) => a.id === b.id}
            renderInput={(params) => <TextField {...params} label={t('distribution.lead_sources')} />}
          />
          <TextField
            label={t('distribution.campaign_keywords')} value={keywords} onChange={(event) => setKeywords(event.target.value)}
            helperText={t('distribution.campaign_keywords_hint')} fullWidth
          />
          <Autocomplete
            multiple options={refs.projects} value={pick(refs.projects, projects)}
            onChange={(_, value) => setProjects(value.map((row) => row.id))}
            getOptionLabel={(row) => row.name} isOptionEqualToValue={(a, b) => a.id === b.id}
            renderInput={(params) => <TextField {...params} label={t('distribution.projects')} />}
          />
          {refs.metaAvailable && (
            <Autocomplete
              multiple options={refs.metaSources} value={pick(refs.metaSources, metaSources)}
              onChange={(_, value) => setMetaSources(value.map((row) => row.id))}
              getOptionLabel={(row) => row.page_name ? `${row.name} · ${row.page_name}` : row.name}
              isOptionEqualToValue={(a, b) => a.id === b.id}
              renderInput={(params) => <TextField {...params} label={t('distribution.meta_sources')} />}
            />
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t('common.cancel')}</Button>
        <Button variant="contained" disabled={!name.trim() || mutation.isPending} onClick={() => mutation.mutate()}>
          {mutation.isPending ? t('common.saving') : t('common.save')}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

/** Условия группы одной строкой: «Соц.сети · Instagram · кампания: jahon» */
function useConditionText(company: number | null) {
  const { t } = useTranslation();
  const refs = useReferences(company);
  return (group: DistributionGroup) => {
    const names = <T extends { id: number; name: string }>(rows: T[], ids: number[]) =>
      rows.filter((row) => ids.includes(row.id)).map((row) => row.name).join(', ');
    return [
      group.source_types.map(translateApplicationSource).join(', '),
      names(refs.leadSources, group.lead_sources),
      group.campaign_keywords && `${t('distribution.campaign_keywords')}: ${group.campaign_keywords}`,
      names(refs.projects, group.projects),
      names(refs.metaSources, group.meta_sources),
    ].filter(Boolean).join(' · ');
  };
}

export default function DistributionManager() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { user } = useAuthStore();
  const admin = isSystemAdmin(user);
  const canAdd = hasPermission(user, 'ADD', 'APPLICATION_STATUS');
  const canEdit = hasPermission(user, 'EDIT', 'APPLICATION_STATUS');
  const canDelete = hasPermission(user, 'DELETE', 'APPLICATION_STATUS');

  // Системный администратор настраивает очередь любой компании; остальные — своей
  const [company, setCompany] = useState<number | null>(null);
  const { data: companies } = useQuery({ queryKey: ['companies'], queryFn: () => getCompanies(), enabled: admin });
  const { data: groups, isLoading, isError } = useQuery({
    queryKey: [...KEY, 'groups', company], queryFn: () => getDistributionGroups(company),
  });
  const { data: employees } = useQuery({
    queryKey: [...KEY, 'employees', company], queryFn: () => getDistributionEmployees(company),
  });
  const conditionText = useConditionText(company);
  const [editing, setEditing] = useState<DistributionGroup | 'new' | null>(null);

  const refresh = () => queryClient.invalidateQueries({ queryKey: KEY });
  const remove = useMutation({ mutationFn: deleteDistributionGroup, onSuccess: refresh });
  const reorder = useMutation({
    mutationFn: (ids: number[]) => reorderDistributionGroups(ids, company),
    onSuccess: (rows) => queryClient.setQueryData([...KEY, 'groups', company], rows),
  });
  const move = (index: number, step: -1 | 1) => {
    const ids = (groups ?? []).map((group) => group.id);
    [ids[index], ids[index + step]] = [ids[index + step], ids[index]];
    reorder.mutate(ids);
  };
  const people = useMemo(() => employees ?? [], [employees]);

  if (isLoading) return <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}><CircularProgress /></Box>;

  return (
    <Stack spacing={2}>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 2, flexWrap: 'wrap' }}>
        <Typography variant="h6">{t('distribution.title')}</Typography>
        {admin && (
          <FormControl size="small" sx={{ minWidth: 220 }}>
            <InputLabel>{t('common.company')}</InputLabel>
            <Select label={t('common.company')} value={company ?? ''}
              onChange={(event) => setCompany(event.target.value === '' ? null : Number(event.target.value))}>
              <MenuItem value=""><em>{t('distribution.own_company')}</em></MenuItem>
              {(companies ?? []).map((row) => <MenuItem key={row.id} value={row.id}>{row.name}</MenuItem>)}
            </Select>
          </FormControl>
        )}
      </Box>
      <Alert severity="info">{t('distribution.intro')}</Alert>
      {isError && <Alert severity="error">{t('common.error')}</Alert>}
      {(remove.isError || reorder.isError) && (
        <Alert severity="error">{extractApiError(remove.error ?? reorder.error, t('common.error'))}</Alert>
      )}

      <SettingsCard company={company} employees={people} canEdit={canEdit} />

      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 2, pt: 1 }}>
        <Typography variant="subtitle1" fontWeight="medium">{t('distribution.groups_title')}</Typography>
        {canAdd && (
          <Button variant="contained" startIcon={<AddIcon />} onClick={() => setEditing('new')}>{t('distribution.add_group')}</Button>
        )}
      </Box>
      {groups?.length === 0 && (
        <Typography color="text.secondary" align="center" sx={{ py: 3 }}>{t('distribution.empty')}</Typography>
      )}

      {groups?.map((group, index) => {
        const onShift = group.participants_data.filter((person) => person.on_shift).length;
        const queue = [
          group.queue.waiting > 0 && t('distribution.queue_waiting', { count: group.queue.waiting }),
          group.queue.assigned > 0 && t('distribution.queue_assigned', { count: group.queue.assigned }),
          group.queue.escalated > 0 && t('distribution.queue_escalated', { count: group.queue.escalated }),
        ].filter(Boolean).join(' · ');
        return (
          <Paper key={group.id} variant="outlined" sx={{ p: 2, opacity: group.is_active ? 1 : 0.6 }}>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
              <Box sx={{ minWidth: 0, flex: 1 }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                  <Typography variant="body2" color="text.secondary">{index + 1}.</Typography>
                  <Typography variant="subtitle1" fontWeight="medium">{group.name}</Typography>
                  {!group.is_active && <Chip size="small" label={t('distribution.inactive')} />}
                </Box>
                <Typography variant="body2" color="text.secondary">
                  {group.has_conditions ? conditionText(group) : t('distribution.catch_all')}
                </Typography>
                <Typography variant="body2" sx={{ mt: 1 }}>
                  {t('distribution.on_shift_count', { count: onShift, total: group.participants_data.length })}
                  {queue && <Typography component="span" variant="body2" color="warning.main"> · {queue}</Typography>}
                </Typography>
                <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap', mt: 0.5 }}>
                  {group.participants_data.map((person) => (
                    <Chip key={person.id} size="small" label={person.name}
                      color={person.on_shift ? 'success' : 'default'} variant={person.on_shift ? 'filled' : 'outlined'} />
                  ))}
                </Box>
              </Box>
              <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 0.5 }}>
                {canEdit && (
                  <>
                    <Tooltip title={t('distribution.move_up')}>
                      <span><IconButton size="small" disabled={index === 0 || reorder.isPending} onClick={() => move(index, -1)}><UpIcon fontSize="small" /></IconButton></span>
                    </Tooltip>
                    <Tooltip title={t('distribution.move_down')}>
                      <span><IconButton size="small" disabled={index === (groups.length - 1) || reorder.isPending} onClick={() => move(index, 1)}><DownIcon fontSize="small" /></IconButton></span>
                    </Tooltip>
                    <Tooltip title={t('common.edit')}>
                      <IconButton size="small" onClick={() => setEditing(group)}><EditIcon fontSize="small" /></IconButton>
                    </Tooltip>
                  </>
                )}
                {canDelete && (
                  <Tooltip title={t('common.delete')}>
                    <IconButton size="small" color="error"
                      onClick={() => { if (confirm(t('distribution.confirm_delete'))) remove.mutate(group.id); }}>
                      <DeleteIcon fontSize="small" />
                    </IconButton>
                  </Tooltip>
                )}
              </Box>
            </Box>
          </Paper>
        );
      })}

      {editing && (
        <GroupDialog
          group={editing === 'new' ? null : editing}
          company={company}
          employees={people}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); refresh(); }}
        />
      )}
    </Stack>
  );
}
