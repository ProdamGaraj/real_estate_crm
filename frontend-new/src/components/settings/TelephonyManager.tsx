// src/components/settings/TelephonyManager.tsx

/**
 * Вкладка «Телефония»: подключение АТС и чей внутренний номер.
 *
 * Номера АТС присылает сама, поэтому вписывать их не нужно — остаётся
 * выбрать сотрудника. Выбор сохраняется сразу: строк мало, и кнопка
 * «Сохранить» внизу списка только давала бы повод забыть о ней.
 */

import { useEffect, useState } from 'react';
import {
  Alert, Autocomplete, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle,
  FormControl, InputLabel, MenuItem, Paper, Select, Stack, Table, TableBody, TableCell, TableContainer, TableHead,
  TableRow, TextField, Typography,
} from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { assignExtension, getPbxOverview } from '../../api/calls';
import type { PbxConnection } from '../../api/calls';
import { createPartnerAPIKey } from '../../api/partnerApiKeys';
import { getCompanies } from '../../api/permissions';
import { useAuthStore } from '../../store/authStore';
import { extractApiError } from '../../utils/apiError';
import { formatDateTime } from '../../utils/dateLocale';
import { hasPermission, isSystemAdmin } from '../../utils/permissions';

// Пока АТС подключают, состояние меняется на глазах
const REFRESH_MS = 10_000;
// Очередь звонит сразу всем, и событий выходит много: обычных 60 не хватает
const KEY_LIMITS = { requests_per_minute: 300, requests_per_day: 50_000 };

function ConnectionCard({ connection }: { connection: PbxConnection }) {
  const { t, i18n } = useTranslation();
  const [label, color] = !connection.is_active ? [t('telephony.key_off'), 'default' as const]
    : !connection.last_seen ? [t('telephony.waiting'), 'warning' as const]
      : connection.online ? [t('telephony.online'), 'success' as const] : [t('telephony.offline'), 'error' as const];
  return (
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
        <Typography variant="subtitle1" fontWeight="medium">{connection.name}</Typography>
        <Chip size="small" color={color} label={label} />
        {connection.lines.map((line) => (
          <Chip key={line.line} size="small" variant="outlined" color={line.connected ? 'success' : 'error'}
            label={`${line.line}: ${line.connected ? t('telephony.line_on') : t('telephony.line_off')}`} />
        ))}
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
        {t('telephony.last_seen')}: {connection.last_seen ? formatDateTime(connection.last_seen, i18n.language) : '—'}
        {connection.queued > 0 && ` · ${t('telephony.queued')}: ${connection.queued}`}
      </Typography>
      {connection.error && <Alert severity="error" sx={{ mt: 1.5 }}>{connection.error}</Alert>}
    </Paper>
  );
}

export default function TelephonyManager() {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const { user } = useAuthStore();
  const systemAdmin = isSystemAdmin(user);
  const canEdit = hasPermission(user, 'EDIT', 'SETTINGS');
  const canConnect = hasPermission(user, 'ADD', 'PARTNER_API_KEY');

  const [company, setCompany] = useState<number | null>(user?.company ?? null);
  const [extension, setExtension] = useState('');
  const [issuedKey, setIssuedKey] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const { data: companies } = useQuery({ queryKey: ['companies'], queryFn: () => getCompanies(), enabled: systemAdmin });
  useEffect(() => {
    if (systemAdmin && company === null && companies?.length) setCompany(companies[0].id);
  }, [systemAdmin, company, companies]);

  const queryKey = ['calls', 'pbx', company];
  const { data, isLoading, isError } = useQuery({
    queryKey,
    queryFn: () => getPbxOverview(systemAdmin ? company : null),
    enabled: company !== null,
    refetchInterval: REFRESH_MS,
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey });

  const assign = useMutation({
    mutationFn: (row: { extension: string; user: number | null }) =>
      assignExtension({ ...row, company: systemAdmin ? company : null }),
    onSuccess: () => setExtension(''),
    onSettled: refresh,
  });
  const connect = useMutation({
    mutationFn: () => createPartnerAPIKey({
      name: t('telephony.key_name'), companies: company ? [company] : [], allowed_scopes: ['UPLOAD_CALLS'], ...KEY_LIMITS,
    }),
    onSuccess: (created) => { setCopied(false); setIssuedKey(created.key ?? ''); refresh(); },
  });

  const copyKey = async () => {
    try {
      await navigator.clipboard.writeText(issuedKey ?? '');
      setCopied(true);
    } catch {
      // Буфер обмена закрыт браузером: ключ на экране, его выделят и скопируют
      setCopied(false);
    }
  };

  const free = (data?.extensions ?? []).filter((row) => row.on_pbx && !row.user).length;

  return (
    <Box>
      <Stack direction="row" spacing={2} alignItems="center" flexWrap="wrap" useFlexGap sx={{ mb: 2 }}>
        <Typography variant="h6" sx={{ flex: 1 }}>{t('telephony.title')}</Typography>
        {systemAdmin && (
          <FormControl size="small" sx={{ minWidth: 220 }}>
            <InputLabel>{t('common.company')}</InputLabel>
            <Select label={t('common.company')} value={company ?? ''} onChange={(e) => setCompany(Number(e.target.value))}>
              {companies?.map((row) => <MenuItem key={row.id} value={row.id}>{row.name}</MenuItem>)}
            </Select>
          </FormControl>
        )}
        {canConnect && (
          <Button variant={data?.connections.length ? 'outlined' : 'contained'} disabled={!company || connect.isPending}
            onClick={() => connect.mutate()}>
            {t('telephony.connect')}
          </Button>
        )}
      </Stack>

      {isLoading && <CircularProgress size={24} />}
      {isError && <Alert severity="error" sx={{ mb: 2 }}>{t('common.error')}</Alert>}
      {(connect.isError || assign.isError) && (
        <Alert severity="error" sx={{ mb: 2 }}>{extractApiError(connect.error || assign.error, t('common.error'))}</Alert>
      )}

      {data && (
        <>
          {data.connections.length === 0 && <Alert severity="info">{t('telephony.not_connected')}</Alert>}
          <Stack spacing={2}>{data.connections.map((row) => <ConnectionCard key={row.id} connection={row} />)}</Stack>

          <Typography variant="h6" sx={{ mt: 4, mb: 1 }}>{t('telephony.extensions')}</Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t('telephony.extensions_hint')}</Typography>
          {free > 0 && <Alert severity="warning" sx={{ mb: 2 }}>{t('telephony.free')}: {free}</Alert>}
          {data.extensions.length > 0 && (
            <TableContainer component={Paper} variant="outlined">
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>{t('telephony.col_extension')}</TableCell>
                    <TableCell>{t('telephony.col_pbx_name')}</TableCell>
                    <TableCell sx={{ minWidth: 260 }}>{t('telephony.col_user')}</TableCell>
                    <TableCell>{t('telephony.col_last_call')}</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {data.extensions.map((row) => (
                    <TableRow key={row.extension}>
                      <TableCell><b>{row.extension}</b></TableCell>
                      <TableCell>
                        {row.on_pbx ? row.name || '—'
                          : <Chip size="small" color="warning" variant="outlined" label={t('telephony.not_on_pbx')} />}
                      </TableCell>
                      <TableCell>
                        <Autocomplete
                          size="small"
                          options={data.employees}
                          getOptionLabel={(option) => option.name}
                          getOptionKey={(option) => option.id}
                          isOptionEqualToValue={(option, value) => option.id === value.id}
                          value={data.employees.find((item) => item.id === row.user) ?? null}
                          disabled={!canEdit || assign.isPending}
                          onChange={(_, value) => assign.mutate({ extension: row.extension, user: value?.id ?? null })}
                          renderInput={(params) => <TextField {...params} placeholder={t('telephony.choose_user')} />}
                        />
                      </TableCell>
                      <TableCell>{row.last_call ? formatDateTime(row.last_call, i18n.language) : '—'}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
          {canEdit && (
            <Stack direction="row" spacing={1} sx={{ mt: 2 }} component="form"
              onSubmit={(event) => { event.preventDefault(); assign.mutate({ extension: extension.trim(), user: null }); }}>
              <TextField size="small" label={t('telephony.add_extension')} value={extension}
                onChange={(e) => setExtension(e.target.value)} slotProps={{ htmlInput: { inputMode: 'numeric' } }} />
              <Button type="submit" disabled={!/^\d{2,10}$/.test(extension.trim()) || assign.isPending}>{t('common.add')}</Button>
            </Stack>
          )}
        </>
      )}

      <Dialog open={issuedKey !== null} onClose={() => setIssuedKey(null)} maxWidth="sm" fullWidth>
        <DialogTitle>{t('telephony.key_title')}</DialogTitle>
        <DialogContent>
          <Alert severity="warning" sx={{ mb: 2 }}>{t('pages.api_keys.copy_key_warning')}</Alert>
          <Typography sx={{ fontFamily: 'monospace', wordBreak: 'break-all', userSelect: 'all' }}>{issuedKey}</Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setIssuedKey(null)}>{t('common.close')}</Button>
          <Button variant="contained" onClick={copyKey}>{copied ? t('common.copied') : t('common.copy')}</Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
}
