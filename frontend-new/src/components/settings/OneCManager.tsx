// src/components/settings/OneCManager.tsx
//
// Вкладка «1С»: адрес и доступ к API 1С. Договоры с графиками уходят в 1С,
// оплаты приходят оттуда. Два переключателя намеренно раздельны: сначала
// включают обмен и сверяют историю, и только потом запрещают отмечать
// оплаты в CRM.

import { useState } from 'react';
import {
  Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle,
  FormControl, FormControlLabel, FormHelperText, InputLabel, MenuItem, Paper, Select, Stack, Switch,
  TextField, Typography,
} from '@mui/material';
import AddIcon from '@mui/icons-material/Add';
import EditIcon from '@mui/icons-material/Edit';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import {
  checkOneCConnection, getOneCConnections, saveOneCConnection, type OneCConnection,
} from '../../api/onec';
import { getCompanies } from '../../api/permissions';
import { useAuthStore } from '../../store/authStore';
import { extractApiError } from '../../utils/apiError';
import { formatDateTime } from '../../utils/dateLocale';
import { hasPermission, isSystemAdmin } from '../../utils/permissions';

const QUERY_KEY = ['onecConnections'];

function ConnectionForm({ connection, onClose }: { connection: OneCConnection | null; onClose: () => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { user } = useAuthStore();
  const choosesCompany = isSystemAdmin(user) && !connection;

  const [company, setCompany] = useState<number | ''>('');
  const [baseUrl, setBaseUrl] = useState(connection?.base_url ?? '');
  const [login, setLogin] = useState(connection?.login ?? '');
  const [password, setPassword] = useState('');
  const [isActive, setIsActive] = useState(connection?.is_active ?? false);
  const [isMaster, setIsMaster] = useState(connection?.payments_master ?? false);
  const [sendTerminated, setSendTerminated] = useState(connection?.send_terminated ?? false);

  const { data: companies } = useQuery({
    queryKey: ['companies'], queryFn: () => getCompanies(), enabled: choosesCompany,
  });
  const mutation = useMutation({
    mutationFn: () => saveOneCConnection({
      id: connection?.id,
      payload: {
        base_url: baseUrl.trim(), login: login.trim(), password, is_active: isActive, payments_master: isMaster,
        send_terminated: sendTerminated,
        ...(choosesCompany && company ? { company } : {}),
      },
    }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEY });
      queryClient.invalidateQueries({ queryKey: ['onecReconciliation'] });
      onClose();
    },
  });
  const complete = baseUrl.trim() && login.trim() && (connection || password) && (!choosesCompany || company);

  return (
    <Dialog open onClose={onClose} maxWidth="sm" fullWidth>
      <form onSubmit={(event) => { event.preventDefault(); mutation.mutate(); }}>
        <DialogTitle>{t('onec.connection')}</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {mutation.isError && (
              <Alert severity="error">{extractApiError(mutation.error, t('errors.update_error'))}</Alert>
            )}
            {choosesCompany && (
              <FormControl fullWidth required>
                <InputLabel>{t('common.company')}</InputLabel>
                <Select label={t('common.company')} value={company} onChange={(e) => setCompany(Number(e.target.value))}>
                  {companies?.map((row) => <MenuItem key={row.id} value={row.id}>{row.name}</MenuItem>)}
                </Select>
              </FormControl>
            )}
            <TextField label={t('onec.base_url')} value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="https://" required fullWidth />
            <TextField label={t('onec.login')} value={login} onChange={(e) => setLogin(e.target.value)}
              autoComplete="off" required fullWidth />
            <TextField label={t('onec.password')} value={password} onChange={(e) => setPassword(e.target.value)}
              type="password" autoComplete="new-password" required={!connection} fullWidth
              helperText={connection ? t('pages.meta_leads.keep_secret') : ''} />
            <Box>
              <FormControlLabel label={t('onec.is_active')}
                control={<Switch checked={isActive} onChange={(e) => setIsActive(e.target.checked)} />} />
              <FormHelperText>{t('onec.is_active_hint')}</FormHelperText>
            </Box>
            <Box>
              <FormControlLabel label={t('onec.send_terminated')}
                control={<Switch checked={sendTerminated} onChange={(e) => setSendTerminated(e.target.checked)} />} />
              <FormHelperText>{t('onec.send_terminated_hint')}</FormHelperText>
            </Box>
            <Box>
              <FormControlLabel label={t('onec.payments_master')}
                control={<Switch checked={isMaster} onChange={(e) => setIsMaster(e.target.checked)} />} />
              <FormHelperText>{t('onec.payments_master_hint')}</FormHelperText>
            </Box>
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

export default function OneCManager() {
  const { t, i18n } = useTranslation();
  const { user } = useAuthStore();
  const canAdd = hasPermission(user, 'ADD', 'PARTNER_API_KEY');
  const canEdit = hasPermission(user, 'EDIT', 'PARTNER_API_KEY');
  const [editing, setEditing] = useState<OneCConnection | 'new' | null>(null);
  const { data: connections, isLoading, isError } = useQuery({ queryKey: QUERY_KEY, queryFn: getOneCConnections });
  const check = useMutation({ mutationFn: checkOneCConnection });

  if (isLoading) {
    return <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}><CircularProgress /></Box>;
  }

  const showAdd = canAdd && (isSystemAdmin(user) || connections?.length === 0);

  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 2, mb: 2 }}>
        <Typography variant="h6">{t('onec.title')}</Typography>
        {showAdd && (
          <Button variant="contained" startIcon={<AddIcon />} onClick={() => setEditing('new')}>{t('onec.add')}</Button>
        )}
      </Box>
      <Alert severity="info" sx={{ mb: 2 }}>{t('onec.subtitle')}</Alert>
      {isError && <Alert severity="error" sx={{ mb: 2 }}>{t('common.error')}</Alert>}
      <Stack spacing={2}>
        {connections?.map((row) => (
          <Paper key={row.id} variant="outlined" sx={{ p: 2 }}>
            <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
              <Typography variant="subtitle1" fontWeight="medium">{row.company_name}</Typography>
              <Chip size="small" color={!row.is_active ? 'default' : row.last_error ? 'error' : 'success'}
                label={t(!row.is_active ? 'onec.state_off' : row.last_error ? 'onec.state_error' : 'onec.state_on')} />
              {row.payments_master && <Chip size="small" variant="outlined" label={t('onec.payments_master')} />}
              <Box sx={{ flex: 1 }} />
              {canEdit && (
                <>
                  <Button size="small" variant="outlined" disabled={check.isPending} onClick={() => check.mutate(row.id)}>
                    {t('onec.check')}
                  </Button>
                  <Button size="small" startIcon={<EditIcon />} onClick={() => setEditing(row)}>{t('common.edit')}</Button>
                </>
              )}
            </Stack>
            <Typography variant="body2" color="text.secondary" sx={{ wordBreak: 'break-all' }}>{row.base_url}</Typography>
            <Typography variant="body2" color="text.secondary">
              {t('onec.last_sync')}: {formatDateTime(row.last_sync_at, i18n.language) || '—'}
            </Typography>
            {row.last_error && (
              <Alert severity="error" sx={{ mt: 1, whiteSpace: 'pre-line' }}>{row.last_error}</Alert>
            )}
            {check.variables === row.id && check.isSuccess && (
              <Alert severity="success" sx={{ mt: 1 }}>{t('onec.check_ok')}</Alert>
            )}
            {check.variables === row.id && check.isError && (
              <Alert severity="error" sx={{ mt: 1 }}>{extractApiError(check.error, t('common.error'))}</Alert>
            )}
          </Paper>
        ))}
      </Stack>
      {editing && <ConnectionForm connection={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />}
    </Box>
  );
}
