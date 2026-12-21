// real_estate_crm/frontend-new/src/components/settings/LeadOptionManager.tsx

/**
 * «Настройки → Заявки», варианты полей-меню заявки: взнос, площадь, качество
 * лида… Диапазоны и причины у каждой компании свои, поэтому их правит
 * администратор, а не программист.
 *
 * Вариант, который уже стоит в заявках, не удаляется, а отключается: из
 * выбора он пропадает, в старых заявках остаётся.
 */

import { useState } from 'react';
import {
  Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, IconButton,
  Paper, Stack, Switch, Tab, Table, TableBody, TableCell, TableContainer, TableRow, Tabs, TextField, Tooltip, Typography,
} from '@mui/material';
import { Add as AddIcon, CheckCircle as CheckCircleIcon, Delete as DeleteIcon, Edit as EditIcon } from '@mui/icons-material';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import {
  LEAD_FIELDS, createLeadOption, deleteLeadOption, updateLeadOption, type LeadField, type LeadOption, type LeadOptionPayload,
} from '../../api/leadOptions';
import { optionLabel, useLeadOptions } from '../../hooks/useLeadOptions';
import { useAuthStore } from '../../store/authStore';
import { extractApiError } from '../../utils/apiError';
import { isSystemAdmin } from '../../utils/permissions';

function OptionDialog({ field, option, nextOrder, onClose }: {
  field: LeadField; option: LeadOption | null; nextOrder: number; onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [form, setForm] = useState<LeadOptionPayload>({
    field, name: option?.name ?? '', name_en: option?.name_en ?? '', name_uz: option?.name_uz ?? '',
    order: option?.order ?? nextOrder, is_active: option?.is_active ?? true, is_qualified: option?.is_qualified ?? false,
  });
  const set = (patch: Partial<LeadOptionPayload>) => setForm((current) => ({ ...current, ...patch }));
  const mutation = useMutation({
    mutationFn: () => (option ? updateLeadOption({ id: option.id, payload: form }) : createLeadOption(form)),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['leadOptions'] }); onClose(); },
  });

  return (
    <Dialog open onClose={onClose} maxWidth="xs" fullWidth>
      <form onSubmit={(event) => { event.preventDefault(); if (form.name.trim()) mutation.mutate(); }}>
        <DialogTitle>{t(`lead_fields.${field}`)}: {option ? t('lead_options.edit') : t('lead_options.add')}</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {mutation.isError && <Alert severity="error">{extractApiError(mutation.error, t('common.error'))}</Alert>}
            <TextField autoFocus required size="small" label={t('common.name')} value={form.name}
              onChange={(event) => set({ name: event.target.value })} />
            <TextField size="small" label={t('lead_options.name_uz')} value={form.name_uz}
              onChange={(event) => set({ name_uz: event.target.value })} />
            <TextField size="small" label={t('lead_options.name_en')} value={form.name_en} helperText={t('lead_options.translation_hint')}
              onChange={(event) => set({ name_en: event.target.value })} />
            <TextField size="small" type="number" label={t('pages.settings.application_statuses.order')} value={form.order}
              onChange={(event) => set({ order: Math.max(0, Number(event.target.value) || 0) })} />
            {field === 'lead_quality' && (
              <FormControlLabel label={t('lead_options.is_qualified')}
                control={<Switch checked={form.is_qualified} onChange={(event) => set({ is_qualified: event.target.checked })} />} />
            )}
            <FormControlLabel label={t('lead_options.is_active')}
              control={<Switch checked={form.is_active} onChange={(event) => set({ is_active: event.target.checked })} />} />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" variant="contained" disabled={!form.name.trim() || mutation.isPending}>
            {mutation.isPending ? t('common.saving') : t('common.save')}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

export default function LeadOptionManager() {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const { user } = useAuthStore();
  const { options } = useLeadOptions();
  const [field, setField] = useState<LeadField>(LEAD_FIELDS[0]);
  const [editing, setEditing] = useState<LeadOption | 'new' | null>(null);
  const remove = useMutation({
    mutationFn: deleteLeadOption,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['leadOptions'] }),
  });

  const rows = (options ?? []).filter((option) => option.field === field);
  const nextOrder = Math.max(0, ...rows.map((row) => row.order)) + 10;

  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 2, mb: 1 }}>
        <Typography variant="h6">{t('lead_options.title')}</Typography>
        <Button variant="contained" startIcon={<AddIcon />} onClick={() => setEditing('new')}>{t('common.add')}</Button>
      </Box>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>{t('lead_options.hint')}</Typography>
      <Tabs value={field} onChange={(_, value) => { setField(value); remove.reset(); }} variant="scrollable" allowScrollButtonsMobile
        sx={{ borderBottom: 1, borderColor: 'divider', mb: 1.5 }}>
        {LEAD_FIELDS.map((key) => <Tab key={key} value={key} label={t(`lead_fields.${key}`)} />)}
      </Tabs>
      {remove.isError && (
        <Alert severity="error" sx={{ mb: 1.5 }} onClose={() => remove.reset()}>{extractApiError(remove.error, t('common.error'))}</Alert>
      )}
      <TableContainer component={Paper} variant="outlined">
        <Table size="small">
          <TableBody>
            {rows.map((row) => {
              // Общесистемный вариант сервер даст изменить только администратору системы
              const canEdit = !row.is_shared || isSystemAdmin(user);
              return (
                <TableRow key={row.id} hover sx={{ opacity: row.is_active ? 1 : 0.55 }}>
                  <TableCell>
                    <Stack direction="row" spacing={1} alignItems="center">
                      <span>{optionLabel(row, i18n.language)}</span>
                      {row.is_qualified && (
                        <Tooltip title={t('lead_options.is_qualified')}><CheckCircleIcon color="success" fontSize="small" /></Tooltip>
                      )}
                      {!row.is_active && <Chip size="small" label={t('common.inactive')} />}
                    </Stack>
                  </TableCell>
                  <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                    {canEdit ? (
                      <>
                        <Tooltip title={t('common.edit')}>
                          <IconButton size="small" onClick={() => setEditing(row)}><EditIcon fontSize="small" /></IconButton>
                        </Tooltip>
                        <Tooltip title={t('common.delete')}>
                          <IconButton size="small" color="error"
                            onClick={() => { if (confirm(t('lead_options.confirm_delete', { name: row.name }))) remove.mutate(row.id); }}>
                            <DeleteIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      </>
                    ) : <Typography variant="caption" color="text.secondary">{t('lead_options.shared')}</Typography>}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </TableContainer>
      {editing && (
        <OptionDialog key={editing === 'new' ? 'new' : editing.id} field={field} option={editing === 'new' ? null : editing}
          nextOrder={nextOrder} onClose={() => setEditing(null)} />
      )}
    </Box>
  );
}
