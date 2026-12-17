// real_estate_crm/frontend-new/src/components/settings/LeadSourcesManager.tsx

/**
 * Вкладка «Источники»: откуда приходят обращения и по каким меткам это видно.
 *
 * Рекламщики пишут одну площадку по-разному — «instagram», «ig», «insta», —
 * поэтому у источника несколько меток. Незнакомые метки из заявок показаны
 * сверху: привязать такую — и источник получат и уже принятые заявки.
 *
 * Общие источники видны всем компаниям, и править их может только системный
 * администратор; свою метку к ним компания добавляет сама.
 */

import { useState } from 'react';
import {
  Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle,
  FormControlLabel, IconButton, MenuItem, Paper, Stack, Switch, Table, TableBody, TableCell,
  TableContainer, TableHead, TableRow, TextField, Tooltip, Typography,
} from '@mui/material';
import { Add as AddIcon, Delete as DeleteIcon, Edit as EditIcon } from '@mui/icons-material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import {
  createLeadSource, createLeadSourceTag, deleteLeadSource, deleteLeadSourceTag, getLeadSources,
  getUnknownLabels, updateLeadSource, LEAD_SOURCE_TYPES,
  type LeadSource, type LeadSourceType, type UnknownLabel,
} from '../../api/leadSources';
import { useAuthStore } from '../../store/authStore';
import { extractApiError } from '../../utils/apiError';
import { hasPermission, isSystemAdmin } from '../../utils/permissions';
import { translateApplicationSource } from '../../utils/translations';

const SOURCES_KEY = ['leadSources'];
const LABELS_KEY = ['leadSourceUnknownLabels'];

/** null — новый источник; label — метка, ради которой его заводят */
interface FormState {
  source: LeadSource | null;
  label: string;
}

function SourceForm({ state, onClose, onSaved }: {
  state: FormState; onClose: () => void; onSaved: () => void;
}) {
  const { t } = useTranslation();
  const { user } = useAuthStore();
  const { source } = state;
  const [name, setName] = useState(source?.name ?? '');
  const [type, setType] = useState<LeadSourceType>(source?.source_type ?? 'INTERNET');
  const [labels, setLabels] = useState(state.label);
  const [isActive, setIsActive] = useState(source?.is_active ?? true);

  const mutation = useMutation({
    mutationFn: () => (source
      ? updateLeadSource(source.id, { name: name.trim(), source_type: type, is_active: isActive })
      : createLeadSource({
        name: name.trim(), source_type: type, tag_values: labels.split(/[,\n]/),
        // Без явного указания запись администратора осела бы в его служебной компании
        ...(isSystemAdmin(user) ? { company: null } : {}),
      })),
    onSuccess: onSaved,
  });

  return (
    <Dialog open onClose={onClose} maxWidth="xs" fullWidth>
      <form onSubmit={(event) => { event.preventDefault(); mutation.mutate(); }}>
        <DialogTitle>{source ? t('pages.lead_sources.edit') : t('pages.lead_sources.add')}</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {mutation.isError && (
              <Alert severity="error">{extractApiError(mutation.error, t('errors.update_error'))}</Alert>
            )}
            <TextField label={t('common.name')} value={name} onChange={(e) => setName(e.target.value)} required autoFocus />
            <TextField
              select label={t('pages.lead_sources.type')} value={type}
              onChange={(e) => setType(e.target.value as LeadSourceType)}
            >
              {LEAD_SOURCE_TYPES.map((value) => (
                <MenuItem key={value} value={value}>{translateApplicationSource(value)}</MenuItem>
              ))}
            </TextField>
            {source ? (
              <FormControlLabel
                control={<Switch checked={isActive} onChange={(e) => setIsActive(e.target.checked)} />}
                label={t('pages.lead_sources.in_use')}
              />
            ) : (
              <TextField
                label={t('pages.lead_sources.labels')} value={labels} onChange={(e) => setLabels(e.target.value)}
                placeholder="uybor, uybor_uz" helperText={t('pages.lead_sources.labels_hint')}
              />
            )}
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" variant="contained" disabled={!name.trim() || mutation.isPending}>
            {mutation.isPending ? t('common.saving') : t('common.save')}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

export default function LeadSourcesManager() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { user } = useAuthStore();
  const isAdmin = isSystemAdmin(user);
  const canAdd = hasPermission(user, 'ADD', 'APPLICATION_STATUS');
  const canEdit = hasPermission(user, 'EDIT', 'APPLICATION_STATUS');
  const canDelete = hasPermission(user, 'DELETE', 'APPLICATION_STATUS');

  const [form, setForm] = useState<FormState | null>(null);
  const [tagFor, setTagFor] = useState<LeadSource | null>(null);
  const [tagValue, setTagValue] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const { data: sources, isLoading } = useQuery({ queryKey: SOURCES_KEY, queryFn: () => getLeadSources() });
  const { data: unknown } = useQuery({ queryKey: LABELS_KEY, queryFn: getUnknownLabels });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: SOURCES_KEY });
    queryClient.invalidateQueries({ queryKey: LABELS_KEY });
    // Привязка метки меняет источник у принятых заявок
    queryClient.invalidateQueries({ queryKey: ['applications'] });
    queryClient.invalidateQueries({ queryKey: ['applicationSummary'] });
  };
  const onError = (error: unknown) => setProblem(extractApiError(error, t('errors.update_error')));
  const clearMessages = () => { setNotice(null); setProblem(null); };

  const addTag = useMutation({
    mutationFn: createLeadSourceTag,
    onMutate: clearMessages,
    onSuccess: (tag) => {
      setTagFor(null);
      setTagValue('');
      setNotice(t('pages.lead_sources.label_added', { label: tag.value, count: tag.applied }));
      refresh();
    },
    onError,
  });
  const removeTag = useMutation({
    mutationFn: deleteLeadSourceTag, onMutate: clearMessages, onSuccess: refresh, onError,
  });
  const removeSource = useMutation({
    mutationFn: deleteLeadSource, onMutate: clearMessages, onSuccess: refresh, onError,
  });

  const bind = (label: UnknownLabel, value: string) => {
    if (value === 'new') setForm({ source: null, label: label.value });
    else addTag.mutate({ lead_source: Number(value), value: label.value });
  };

  if (isLoading) {
    return <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}><CircularProgress /></Box>;
  }

  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 2, mb: 2 }}>
        <Typography variant="h6">{t('pages.lead_sources.title')}</Typography>
        {canAdd && (
          <Button variant="contained" startIcon={<AddIcon />} onClick={() => setForm({ source: null, label: '' })}>
            {t('common.add')}
          </Button>
        )}
      </Box>
      <Alert severity="info" sx={{ mb: 2 }}>{t('pages.lead_sources.subtitle')}</Alert>
      {notice && <Alert severity="success" sx={{ mb: 2 }} onClose={() => setNotice(null)}>{notice}</Alert>}
      {problem && !tagFor && <Alert severity="error" sx={{ mb: 2 }} onClose={() => setProblem(null)}>{problem}</Alert>}

      {!!unknown?.length && (
        <Paper variant="outlined" sx={{ p: 2, mb: 3 }}>
          <Typography variant="subtitle1" fontWeight="medium">{t('pages.lead_sources.unknown_title')}</Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
            {t('pages.lead_sources.unknown_hint')}
          </Typography>
          <Stack spacing={1}>
            {unknown.map((label) => (
              <Box key={label.value} sx={{ display: 'flex', alignItems: 'center', gap: 2, flexWrap: 'wrap' }}>
                <Chip label={label.value} size="small" sx={{ maxWidth: 260 }} />
                <Typography variant="body2" color="text.secondary" sx={{ minWidth: 100 }}>
                  {t('pages.lead_sources.applications_count', { count: label.count })}
                </Typography>
                {canAdd && (
                  <TextField
                    select size="small" value="" label={t('pages.lead_sources.bind')} sx={{ minWidth: 220 }}
                    disabled={addTag.isPending} onChange={(e) => bind(label, e.target.value)}
                  >
                    <MenuItem value="new"><em>{t('pages.lead_sources.add')}</em></MenuItem>
                    {sources?.filter((row) => row.is_active).map((row) => (
                      <MenuItem key={row.id} value={row.id}>{row.name}</MenuItem>
                    ))}
                  </TextField>
                )}
              </Box>
            ))}
          </Stack>
        </Paper>
      )}

      <TableContainer component={Paper} variant="outlined">
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>{t('common.name')}</TableCell>
              <TableCell>{t('pages.lead_sources.type')}</TableCell>
              <TableCell>{t('pages.lead_sources.labels')}</TableCell>
              <TableCell align="right">{t('common.actions')}</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {sources?.map((source) => {
              // Общую запись правит только системный администратор
              const own = isAdmin || !source.is_shared;
              return (
                <TableRow key={source.id} sx={{ opacity: source.is_active ? 1 : 0.5 }}>
                  <TableCell>
                    {source.name}
                    {source.is_shared && (
                      <Typography variant="caption" color="text.secondary" display="block">
                        {t('pages.lead_sources.shared')}
                      </Typography>
                    )}
                  </TableCell>
                  <TableCell>{translateApplicationSource(source.source_type)}</TableCell>
                  <TableCell>
                    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, alignItems: 'center' }}>
                      {source.tags.map((tag) => (
                        <Chip
                          key={tag.id} label={tag.value} size="small" variant="outlined"
                          onDelete={canDelete && (isAdmin || !tag.is_shared) ? () => removeTag.mutate(tag.id) : undefined}
                        />
                      ))}
                      {canAdd && (
                        <Tooltip title={t('pages.lead_sources.add_label')}>
                          <IconButton
                            size="small" aria-label={`${t('pages.lead_sources.add_label')}: ${source.name}`}
                            onClick={() => { clearMessages(); setTagValue(''); setTagFor(source); }}
                          >
                            <AddIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      )}
                    </Box>
                  </TableCell>
                  <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                    {own && canEdit && (
                      <Tooltip title={t('common.edit')}>
                        <IconButton size="small" onClick={() => setForm({ source, label: '' })}>
                          <EditIcon fontSize="small" />
                        </IconButton>
                      </Tooltip>
                    )}
                    {own && canDelete && (
                      <Tooltip title={t('common.delete')}>
                        <IconButton
                          size="small" color="error"
                          onClick={() => {
                            if (confirm(t('pages.lead_sources.confirm_delete', { name: source.name }))) {
                              removeSource.mutate(source.id);
                            }
                          }}
                        >
                          <DeleteIcon fontSize="small" />
                        </IconButton>
                      </Tooltip>
                    )}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </TableContainer>

      {form && (
        <SourceForm state={form} onClose={() => setForm(null)} onSaved={() => { setForm(null); refresh(); }} />
      )}

      {tagFor && (
        <Dialog open onClose={() => setTagFor(null)} maxWidth="xs" fullWidth>
          <form onSubmit={(event) => {
            event.preventDefault();
            addTag.mutate({ lead_source: tagFor.id, value: tagValue });
          }}>
            <DialogTitle>{t('pages.lead_sources.add_label')}: {tagFor.name}</DialogTitle>
            <DialogContent>
              {problem && <Alert severity="error" sx={{ mb: 2 }}>{problem}</Alert>}
              <TextField
                label="utm_source" value={tagValue} onChange={(e) => setTagValue(e.target.value)}
                fullWidth required autoFocus sx={{ mt: 1 }} helperText={t('pages.lead_sources.label_hint')}
              />
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setTagFor(null)}>{t('common.cancel')}</Button>
              <Button type="submit" variant="contained" disabled={!tagValue.trim() || addTag.isPending}>
                {t('common.add')}
              </Button>
            </DialogActions>
          </form>
        </Dialog>
      )}
    </Box>
  );
}
