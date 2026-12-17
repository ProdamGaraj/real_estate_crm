// real_estate_crm/frontend-new/src/components/settings/MetaLeadsManager.tsx

/**
 * Вкладка «Реклама Meta»: приём лидов из Instagram и Facebook.
 *
 * Подключение состоит из двух половин. Здесь вводят ключи и выбирают
 * менеджеров, а в кабинете разработчика Meta — адрес и маркер, которые
 * выдаёт CRM. Пока не сделаны обе, лиды не идут, поэтому карточка прямо
 * говорит, какого шага не хватает.
 */

import { useState } from 'react';
import {
  Alert, Autocomplete, Box, Button, Chip, CircularProgress, Collapse, Dialog, DialogActions,
  DialogContent, DialogTitle, FormControl, FormControlLabel, IconButton, InputLabel, Link, MenuItem,
  Paper, Select, Stack, Switch, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  TextField, Tooltip, Typography,
} from '@mui/material';
import {
  Add as AddIcon, ContentCopy as CopyIcon, Delete as DeleteIcon, Edit as EditIcon,
} from '@mui/icons-material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router-dom';

import {
  connectMetaLeadSource, createMetaLeadSource, deleteMetaLeadSource, getMetaEmployees,
  getMetaLeads, getMetaLeadSources, updateMetaLeadSource,
  type MetaEmployee, type MetaLeadRow, type MetaLeadSource, type MetaLeadSourcePayload,
} from '../../api/metaLeads';
import { getCompanies } from '../../api/permissions';
import { useAuthStore } from '../../store/authStore';
import { extractApiError } from '../../utils/apiError';
import { formatDateTime } from '../../utils/dateLocale';
import { hasPermission, isSystemAdmin } from '../../utils/permissions';

const QUERY_KEY = ['metaLeadSources'];

type ChipColor = 'default' | 'success' | 'warning' | 'error';

const LEAD_COLORS: Record<MetaLeadRow['status'], ChipColor> = {
  DONE: 'success', PENDING: 'warning', SKIPPED: 'default', FAILED: 'error',
};

/** Чего не хватает подключению: от самого важного к менее важному */
function sourceState(source: MetaLeadSource): { key: string; color: ChipColor } {
  if (!source.is_active) return { key: 'disabled', color: 'default' };
  if (source.last_error) return { key: 'error', color: 'error' };
  if (!source.subscribed_at) return { key: 'not_subscribed', color: 'warning' };
  if (!source.verified_at) return { key: 'not_verified', color: 'warning' };
  return { key: 'working', color: 'success' };
}

function CopyField({ label, value }: { label: string; value: string }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    await navigator.clipboard.writeText(value);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <Box>
      <Typography variant="caption" color="text.secondary">{label}</Typography>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        <Typography
          variant="body2"
          sx={{
            fontFamily: 'monospace', wordBreak: 'break-all', bgcolor: 'action.hover',
            borderRadius: 1, px: 1.5, py: 1, flexGrow: 1,
          }}
        >
          {value}
        </Typography>
        <Tooltip title={copied ? t('common.copied') : t('common.copy')}>
          <IconButton onClick={copy} color={copied ? 'success' : 'default'} aria-label={t('common.copy')}>
            <CopyIcon fontSize="small" />
          </IconButton>
        </Tooltip>
      </Box>
    </Box>
  );
}

function RecentLeads({ sourceId }: { sourceId: number }) {
  const { t, i18n } = useTranslation();
  const { data, isLoading } = useQuery({
    queryKey: [...QUERY_KEY, sourceId, 'leads'],
    queryFn: () => getMetaLeads(sourceId),
  });

  if (isLoading) return <CircularProgress size={24} />;
  if (!data?.length) {
    return <Typography variant="body2" color="text.secondary">{t('pages.meta_leads.no_leads')}</Typography>;
  }
  return (
    <TableContainer>
      <Table size="small">
        <TableHead>
          <TableRow>
            <TableCell>{t('pages.meta_leads.received')}</TableCell>
            <TableCell>{t('common.status')}</TableCell>
            <TableCell>{t('pages.meta_leads.assignee')}</TableCell>
            <TableCell>{t('pages.meta_leads.result')}</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {data.map((lead) => (
            <TableRow key={lead.id}>
              <TableCell sx={{ whiteSpace: 'nowrap' }}>{formatDateTime(lead.received_at, i18n.language)}</TableCell>
              <TableCell>
                <Chip size="small" color={LEAD_COLORS[lead.status]} label={t(`pages.meta_leads.lead_status.${lead.status}`)} />
              </TableCell>
              <TableCell>{lead.assignee || '—'}</TableCell>
              <TableCell>
                {lead.application
                  ? <Link component={RouterLink} to={`/applications/${lead.application}`}>№{lead.application}</Link>
                  : lead.error || '—'}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  );
}

interface FormProps {
  source: MetaLeadSource | null;
  onClose: () => void;
  onSaved: (source: MetaLeadSource, reconnect: boolean) => void;
}

function SourceForm({ source, onClose, onSaved }: FormProps) {
  const { t } = useTranslation();
  const { user } = useAuthStore();
  // Компанию выбирает только системный администратор и только при создании:
  // потом за ней закреплены принятые лиды
  const choosesCompany = isSystemAdmin(user) && !source;

  const [name, setName] = useState(source?.name ?? '');
  const [company, setCompany] = useState<number | ''>(source?.company ?? '');
  const [pageId, setPageId] = useState(source?.page_id ?? '');
  const [appSecret, setAppSecret] = useState('');
  const [accessToken, setAccessToken] = useState('');
  const [assignees, setAssignees] = useState<MetaEmployee[]>(source?.assignees_data ?? []);
  const [isActive, setIsActive] = useState(source?.is_active ?? true);

  const { data: companies } = useQuery({
    queryKey: ['companies'], queryFn: () => getCompanies(), enabled: choosesCompany,
  });
  const { data: employees } = useQuery({
    queryKey: [...QUERY_KEY, 'employees', company],
    queryFn: () => getMetaEmployees(company || null),
    enabled: !choosesCompany || !!company,
  });

  const reconnect = !source || !!appSecret.trim() || !!accessToken.trim() || pageId.trim() !== source.page_id;
  const mutation = useMutation({
    mutationFn: () => {
      const payload: MetaLeadSourcePayload = {
        name: name.trim(), page_id: pageId.trim(), is_active: isActive,
        app_secret: appSecret.trim(), access_token: accessToken.trim(),
        assignees: assignees.map((row) => row.id),
        ...(choosesCompany ? { company: company || null } : {}),
      };
      return source ? updateMetaLeadSource(source.id, payload) : createMetaLeadSource(payload);
    },
    onSuccess: (saved) => onSaved(saved, reconnect),
  });

  const complete = name.trim() && pageId.trim() && (!choosesCompany || company)
    && (source || (appSecret.trim() && accessToken.trim()));
  const keepHint = source ? ` ${t('pages.meta_leads.keep_secret')}` : '';

  return (
    <Dialog open onClose={onClose} maxWidth="sm" fullWidth>
      <form onSubmit={(event) => { event.preventDefault(); mutation.mutate(); }}>
        <DialogTitle>{source ? t('pages.meta_leads.edit') : t('pages.meta_leads.add')}</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {mutation.isError && (
              <Alert severity="error">{extractApiError(mutation.error, t('errors.update_error'))}</Alert>
            )}
            <TextField
              label={t('common.name')} value={name} onChange={(e) => setName(e.target.value)}
              placeholder="Instagram" required fullWidth
            />
            {choosesCompany && (
              <FormControl fullWidth required>
                <InputLabel>{t('common.company')}</InputLabel>
                <Select
                  label={t('common.company')} value={company}
                  onChange={(e) => { setCompany(Number(e.target.value)); setAssignees([]); }}
                >
                  {companies?.map((row) => <MenuItem key={row.id} value={row.id}>{row.name}</MenuItem>)}
                </Select>
              </FormControl>
            )}
            <TextField
              label={t('pages.meta_leads.page_id')} value={pageId} onChange={(e) => setPageId(e.target.value)}
              helperText={t('pages.meta_leads.page_id_hint')} required fullWidth
              inputProps={{ inputMode: 'numeric' }}
            />
            <TextField
              label={t('pages.meta_leads.app_secret')} value={appSecret} type="password" autoComplete="new-password"
              onChange={(e) => setAppSecret(e.target.value)} required={!source} fullWidth
              helperText={t('pages.meta_leads.app_secret_hint') + keepHint}
            />
            <TextField
              label={t('pages.meta_leads.access_token')} value={accessToken} type="password" autoComplete="new-password"
              onChange={(e) => setAccessToken(e.target.value)} required={!source} fullWidth
              helperText={t('pages.meta_leads.access_token_hint') + keepHint}
            />
            <Autocomplete
              multiple
              options={employees ?? []}
              value={assignees}
              onChange={(_, value) => setAssignees(value)}
              getOptionLabel={(row) => row.name}
              getOptionKey={(row) => row.id}
              isOptionEqualToValue={(a, b) => a.id === b.id}
              disabled={choosesCompany && !company}
              renderInput={(params) => (
                <TextField {...params} label={t('pages.meta_leads.assignees')} helperText={t('pages.meta_leads.assignees_hint')} />
              )}
            />
            {!assignees.length && <Alert severity="warning">{t('pages.meta_leads.no_assignees')}</Alert>}
            <FormControlLabel
              control={<Switch checked={isActive} onChange={(e) => setIsActive(e.target.checked)} />}
              label={t('pages.meta_leads.accept_leads')}
            />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" variant="contained" disabled={!complete || mutation.isPending}>
            {mutation.isPending ? t('common.saving') : t('common.save')}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

export default function MetaLeadsManager() {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const { user } = useAuthStore();
  const canAdd = hasPermission(user, 'ADD', 'PARTNER_API_KEY');
  const canEdit = hasPermission(user, 'EDIT', 'PARTNER_API_KEY');
  const canDelete = hasPermission(user, 'DELETE', 'PARTNER_API_KEY');

  // null — окно закрыто, 'new' — новое подключение
  const [editing, setEditing] = useState<MetaLeadSource | 'new' | null>(null);
  const [openLeads, setOpenLeads] = useState<number | null>(null);

  const { data: sources, isLoading, isError } = useQuery({ queryKey: QUERY_KEY, queryFn: getMetaLeadSources });
  const refresh = () => queryClient.invalidateQueries({ queryKey: QUERY_KEY });

  // Отказ Meta сервер запоминает в подключении, поэтому после обновления
  // списка причина видна в карточке — отдельно показывать её не нужно
  const connect = useMutation({ mutationFn: connectMetaLeadSource, onSettled: refresh });
  const remove = useMutation({ mutationFn: deleteMetaLeadSource, onSuccess: refresh });

  const handleSaved = (saved: MetaLeadSource, reconnect: boolean) => {
    setEditing(null);
    refresh();
    if (reconnect) connect.mutate(saved.id);
  };

  if (isLoading) {
    return <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}><CircularProgress /></Box>;
  }

  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 2, mb: 2 }}>
        <Typography variant="h6">{t('pages.meta_leads.title')}</Typography>
        {canAdd && (
          <Button variant="contained" startIcon={<AddIcon />} onClick={() => setEditing('new')}>
            {t('pages.meta_leads.add')}
          </Button>
        )}
      </Box>
      <Alert severity="info" sx={{ mb: 2 }}>{t('pages.meta_leads.subtitle')}</Alert>
      {isError && <Alert severity="error" sx={{ mb: 2 }}>{t('common.error')}</Alert>}
      {remove.isError && (
        <Alert severity="error" sx={{ mb: 2 }}>{extractApiError(remove.error, t('common.error'))}</Alert>
      )}
      {sources?.length === 0 && (
        <Typography color="text.secondary" align="center" sx={{ py: 4 }}>{t('pages.meta_leads.empty')}</Typography>
      )}

      <Stack spacing={2}>
        {sources?.map((source) => {
          const state = sourceState(source);
          const connecting = connect.isPending && connect.variables === source.id;
          return (
            <Paper key={source.id} variant="outlined" sx={{ p: 2 }}>
              <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
                <Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                    <Typography variant="subtitle1" fontWeight="medium">{source.name}</Typography>
                    <Chip size="small" color={state.color} label={t(`pages.meta_leads.state.${state.key}`)} />
                    {source.pending_leads > 0 && (
                      <Chip size="small" color="warning" variant="outlined"
                        label={t('pages.meta_leads.pending', { count: source.pending_leads })} />
                    )}
                  </Box>
                  <Typography variant="body2" color="text.secondary">
                    {[source.company_name, source.page_name || source.page_id].join(' · ')}
                  </Typography>
                  <Typography variant="body2" color="text.secondary">
                    {t('pages.meta_leads.assignees')}: {source.assignees_data.map((row) => row.name).join(', ') || '—'}
                  </Typography>
                  <Typography variant="body2" color="text.secondary">
                    {t('pages.meta_leads.last_lead')}: {formatDateTime(source.last_lead_at, i18n.language) || '—'}
                    {' · '}
                    {t('pages.meta_leads.last_event')}: {formatDateTime(source.last_event_at, i18n.language) || '—'}
                  </Typography>
                </Box>
                <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1 }}>
                  {canEdit && (
                    <Button size="small" variant="outlined" disabled={connecting} onClick={() => connect.mutate(source.id)}>
                      {connecting ? t('common.loading') : t('pages.meta_leads.connect')}
                    </Button>
                  )}
                  {canEdit && (
                    <Tooltip title={t('common.edit')}>
                      <IconButton size="small" onClick={() => setEditing(source)}><EditIcon fontSize="small" /></IconButton>
                    </Tooltip>
                  )}
                  {canDelete && (
                    <Tooltip title={t('common.delete')}>
                      <IconButton
                        size="small" color="error"
                        onClick={() => { if (confirm(t('pages.meta_leads.confirm_delete'))) remove.mutate(source.id); }}
                      >
                        <DeleteIcon fontSize="small" />
                      </IconButton>
                    </Tooltip>
                  )}
                </Box>
              </Box>

              {source.last_error && <Alert severity="error" sx={{ mt: 2 }}>{source.last_error}</Alert>}

              {/* Адрес нужен, пока Meta его не подтвердила; потом только мешает */}
              {!source.verified_at && (
                <Stack spacing={1.5} sx={{ mt: 2 }}>
                  <Typography variant="body2">{t('pages.meta_leads.webhook_hint')}</Typography>
                  <CopyField label={t('pages.meta_leads.callback_url')} value={source.callback_url} />
                  <CopyField label={t('pages.meta_leads.verify_token')} value={source.verify_token} />
                </Stack>
              )}

              <Button size="small" sx={{ mt: 1 }} onClick={() => setOpenLeads(openLeads === source.id ? null : source.id)}>
                {openLeads === source.id ? t('pages.meta_leads.hide_details') : t('pages.meta_leads.show_details')}
              </Button>
              <Collapse in={openLeads === source.id} unmountOnExit>
                <Stack spacing={1.5} sx={{ mt: 1 }}>
                  {source.verified_at && (
                    <>
                      <CopyField label={t('pages.meta_leads.callback_url')} value={source.callback_url} />
                      <CopyField label={t('pages.meta_leads.verify_token')} value={source.verify_token} />
                    </>
                  )}
                  <Typography variant="subtitle2">{t('pages.meta_leads.recent')}</Typography>
                  <RecentLeads sourceId={source.id} />
                </Stack>
              </Collapse>
            </Paper>
          );
        })}
      </Stack>

      {editing && (
        <SourceForm source={editing === 'new' ? null : editing} onClose={() => setEditing(null)} onSaved={handleSaved} />
      )}
    </Box>
  );
}
