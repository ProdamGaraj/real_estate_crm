// real_estate_crm/frontend-new/src/components/settings/OrganizationManager.tsx

/**
 * Организации — юрлица, от которых заключают договоры.
 *
 * По ИНН организации 1С понимает, чей это договор. Отмеченная «для новых
 * договоров» подставляется в новую сделку сама.
 */

import { useEffect, useState } from 'react';
import {
  Alert, Box, Button, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, IconButton,
  Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography,
} from '@mui/material';
import AddIcon from '@mui/icons-material/Add';
import DeleteIcon from '@mui/icons-material/Delete';
import EditIcon from '@mui/icons-material/Edit';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import CompanyChoice from './CompanyChoice';
import { deleteOrganization, getOrganizations, saveOrganization } from '../../api/finances';
import type { Organization } from '../../api/finances';
import { useAuthStore } from '../../store/authStore';
import { extractApiError } from '../../utils/apiError';
import { hasPermission, isSystemAdmin } from '../../utils/permissions';

interface DialogProps {
  open: boolean;
  organization: Organization | null;
  admin: boolean;
  onClose: () => void;
  onSaved: () => void;
}

function OrganizationDialog({ open, organization, admin, onClose, onSaved }: DialogProps) {
  const { t } = useTranslation();
  const [name, setName] = useState('');
  const [inn, setInn] = useState('');
  const [isDefault, setIsDefault] = useState(false);
  const [company, setCompany] = useState<number | null>(null);
  const chooseCompany = admin && !organization;

  const save = useMutation({
    mutationFn: () => saveOrganization({
      id: organization?.id,
      payload: { name: name.trim(), inn: inn.trim(), is_default: isDefault, ...(chooseCompany ? { company } : {}) },
    }),
    onSuccess: () => { onSaved(); onClose(); },
  });
  const { reset } = save;

  useEffect(() => {
    if (open) {
      setName(organization?.name ?? '');
      setInn(organization?.inn ?? '');
      setIsDefault(organization?.is_default ?? false);
      setCompany(null);
      reset();
    }
  }, [open, organization, reset]);

  const ready = name.trim() && /^(\d{9}|\d{14})$/.test(inn.trim()) && (!chooseCompany || company);

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>{t(organization ? 'organizations.edit' : 'organizations.add')}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 1 }}>
          {save.isError && <Alert severity="error">{extractApiError(save.error, t('errors.error_occurred'))}</Alert>}
          <TextField label={t('organizations.name')} fullWidth autoFocus value={name} onChange={(e) => setName(e.target.value)} />
          <TextField label={t('organizations.inn')} fullWidth value={inn} helperText={t('organizations.inn_hint')}
            onChange={(e) => setInn(e.target.value)} />
          <FormControlLabel label={t('organizations.is_default')}
            control={<Checkbox checked={isDefault} onChange={(e) => setIsDefault(e.target.checked)} />} />
          {chooseCompany && <CompanyChoice value={company} onChange={setCompany} required />}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t('common.cancel')}</Button>
        <Button variant="contained" onClick={() => save.mutate()} disabled={!ready || save.isPending}>
          {save.isPending ? t('common.saving') : t('common.save')}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

export default function OrganizationManager() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { user } = useAuthStore();
  const admin = isSystemAdmin(user);
  const canEdit = hasPermission(user, 'EDIT', 'BENEFICIARY_ACCOUNT');
  const canDelete = hasPermission(user, 'DELETE', 'BENEFICIARY_ACCOUNT');
  const { data = [], isLoading, error } = useQuery({ queryKey: ['organizations'], queryFn: getOrganizations });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['organizations'] });
  const [dialog, setDialog] = useState<{ open: boolean; organization: Organization | null }>({ open: false, organization: null });
  const remove = useMutation({
    mutationFn: deleteOrganization,
    onSuccess: refresh,
    onError: (err: unknown) => alert(extractApiError(err, t('errors.error_occurred'))),
  });

  return (
    <Box>
      <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ mb: 1 }}>
        <Typography variant="h6">{t('organizations.title')}</Typography>
        {hasPermission(user, 'ADD', 'BENEFICIARY_ACCOUNT') && (
          <Button variant="contained" startIcon={<AddIcon />} onClick={() => setDialog({ open: true, organization: null })}>
            {t('organizations.add')}
          </Button>
        )}
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t('organizations.hint')}</Typography>
      {error && <Alert severity="error">{extractApiError(error, t('errors.error_occurred'))}</Alert>}
      {!error && !isLoading && data.length === 0 && <Typography color="text.secondary">{t('organizations.empty')}</Typography>}
      {data.length > 0 && (
        <Box sx={{ overflowX: 'auto' }}>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>{t('organizations.name')}</TableCell>
                <TableCell>{t('organizations.inn')}</TableCell>
                {admin && <TableCell>{t('common.company')}</TableCell>}
                <TableCell />
              </TableRow>
            </TableHead>
            <TableBody>
              {data.map((row) => (
                <TableRow key={row.id}>
                  <TableCell>
                    {row.name}{' '}
                    {row.is_default && <Chip size="small" color="primary" label={t('organizations.is_default')} />}
                  </TableCell>
                  <TableCell>{row.inn}</TableCell>
                  {admin && <TableCell>{row.company_name}</TableCell>}
                  <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                    {canEdit && (
                      <IconButton size="small" aria-label={t('common.edit')} onClick={() => setDialog({ open: true, organization: row })}>
                        <EditIcon fontSize="small" />
                      </IconButton>
                    )}
                    {canDelete && (
                      <IconButton size="small" aria-label={t('common.delete')} onClick={() => {
                        if (window.confirm(t('pages.settings.finance_refs.confirm_delete', { name: row.name }))) remove.mutate(row.id);
                      }}>
                        <DeleteIcon fontSize="small" />
                      </IconButton>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Box>
      )}
      <OrganizationDialog open={dialog.open} organization={dialog.organization} admin={admin}
        onClose={() => setDialog({ open: false, organization: null })} onSaved={refresh} />
    </Box>
  );
}
