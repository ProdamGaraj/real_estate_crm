// src/components/deals/DealOrganizationCard.tsx
//
// Организация, от которой заключён договор. Если договор перевели с другой,
// здесь же прежняя организация, номер и дата: по ним 1С находит старый договор.

import { useState } from 'react';
import {
  Alert, Button, Checkbox, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, MenuItem, Paper, Stack,
  TextField, Typography,
} from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { updateDealTerms } from '../../api/deals';
import type { Deal } from '../../api/deals';
import { getOrganizations } from '../../api/finances';
import type { Organization } from '../../api/finances';
import { useAuthStore } from '../../store/authStore';
import { extractApiError } from '../../utils/apiError';
import { getDateLocale } from '../../utils/dateLocale';
import { hasPermission } from '../../utils/permissions';

function OrganizationDialog({ deal, organizations, onClose }: {
  deal: Deal; organizations: Organization[]; onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [current, setCurrent] = useState<number | ''>(deal.organization ?? '');
  const [moved, setMoved] = useState(deal.previous_organization !== null);
  const [previous, setPrevious] = useState<number | ''>(deal.previous_organization ?? '');
  const [number, setNumber] = useState(deal.previous_contract_number || deal.contract_number || '');
  const [date, setDate] = useState(deal.organization_changed_on ?? '');

  const save = useMutation({
    mutationFn: () => updateDealTerms({
      id: deal.id,
      terms: {
        organization: current || null,
        previous_organization: moved ? previous || null : null,
        previous_contract_number: moved ? number.trim() : '',
        organization_changed_on: moved ? date || null : null,
      },
    }),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['deal'] }); onClose(); },
  });
  const ready = current && (!moved || (previous && number.trim() && date));
  const options = (skip?: number | '') => organizations.filter((item) => item.id !== skip).map((item) => (
    <MenuItem key={item.id} value={item.id}>{item.name} · {item.inn}</MenuItem>
  ));

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>{t('organizations.deal_title')}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 1 }}>
          {save.isError && <Alert severity="error">{extractApiError(save.error, t('errors.error_occurred'))}</Alert>}
          <TextField select fullWidth label={t('organizations.current')} value={current}
            onChange={(e) => {
              const value = Number(e.target.value);
              setCurrent(value);
              if (value === previous) setPrevious('');
            }}>
            {options()}
          </TextField>
          <FormControlLabel label={t('organizations.moved')}
            control={<Checkbox checked={moved} onChange={(e) => setMoved(e.target.checked)} />} />
          {moved && (
            <>
              <TextField select fullWidth label={t('organizations.previous')} value={previous}
                onChange={(e) => setPrevious(Number(e.target.value))}>
                {options(current)}
              </TextField>
              <TextField fullWidth label={t('organizations.previous_number')} value={number}
                helperText={t('organizations.previous_number_hint')} onChange={(e) => setNumber(e.target.value)} />
              <TextField fullWidth type="date" label={t('organizations.changed_on')} value={date}
                slotProps={{ inputLabel: { shrink: true } }} onChange={(e) => setDate(e.target.value)} />
            </>
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t('common.cancel')}</Button>
        <Button variant="contained" disabled={!ready || save.isPending} onClick={() => save.mutate()}>
          {save.isPending ? t('common.saving') : t('common.save')}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

export default function DealOrganizationCard({ deal }: { deal: Deal }) {
  const { t, i18n } = useTranslation();
  const { user } = useAuthStore();
  const [open, setOpen] = useState(false);
  const canList = hasPermission(user, 'VIEW', 'BENEFICIARY_ACCOUNT');
  const { data } = useQuery({ queryKey: ['organizations'], queryFn: getOrganizations, enabled: canList });
  // Системный администратор видит организации всех компаний
  const organizations = (data ?? []).filter((item) => item.company === deal.company);

  // Пока организаций не завели, блок только занимал бы место
  if (!deal.organization && organizations.length === 0) return null;

  return (
    <Paper variant="outlined" sx={{ p: 1.5 }}>
      <Typography variant="overline" color="text.secondary">{t('organizations.deal_title')}</Typography>
      <Typography sx={{ fontWeight: 700 }} color={deal.organization ? undefined : 'warning.main'}>
        {deal.organization_name || t('organizations.not_set')}
      </Typography>
      {deal.previous_organization && deal.organization_changed_on && (
        <Typography variant="body2" color="text.secondary">
          {t('organizations.moved_from', {
            name: deal.previous_organization_name,
            number: deal.previous_contract_number,
            date: new Date(deal.organization_changed_on).toLocaleDateString(getDateLocale(i18n.language)),
          })}
        </Typography>
      )}
      {deal.can_edit !== false && organizations.length > 0 && (
        <Button size="small" sx={{ mt: 0.5 }} onClick={() => setOpen(true)}>{t('common.edit')}</Button>
      )}
      {open && <OrganizationDialog deal={deal} organizations={organizations} onClose={() => setOpen(false)} />}
    </Paper>
  );
}
