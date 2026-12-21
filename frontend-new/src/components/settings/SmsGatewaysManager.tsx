// real_estate_crm/frontend-new/src/components/settings/SmsGatewaysManager.tsx

/**
 * Вкладка «SMS»: подключения к Eskiz и SMS Xabar и журнал отправленных SMS.
 *
 * Провайдеров два, и оба показаны всегда — подключённый или нет: так видно,
 * есть ли запасной на случай, когда основной откажет. Проверка входа и
 * тестовое SMS — прямо в карточке: без них нельзя понять, что ключи верные.
 */

import { useEffect, useState } from 'react';
import {
  Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle,
  FormControl, FormControlLabel, IconButton, InputLabel, MenuItem, Paper, Select, Stack, Switch,
  Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Tooltip, Typography,
} from '@mui/material';
import {
  Delete as DeleteIcon, Edit as EditIcon, Refresh as RefreshIcon,
} from '@mui/icons-material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import {
  checkSmsGateway, createSmsGateway, deleteSmsGateway, getSmsGateways, getSmsMessages,
  makeSmsGatewayPrimary, sendTestSms, smsParts, updateSmsGateway,
  type SmsGateway, type SmsGatewayPayload, type SmsMessage, type SmsProvider, type SmsStatus,
} from '../../api/sms';
import { getCompanies } from '../../api/permissions';
import { useAuthStore } from '../../store/authStore';
import { extractApiError } from '../../utils/apiError';
import { formatDateTime } from '../../utils/dateLocale';
import { hasPermission, isSystemAdmin } from '../../utils/permissions';

const QUERY_KEY = ['smsGateways'];
const MESSAGES_KEY = ['smsMessages'];
const PROVIDERS: { id: SmsProvider; label: string }[] = [
  { id: 'ESKIZ', label: 'Eskiz' },
  { id: 'PLAYMOBILE', label: 'SMS Xabar (Play Mobile)' },
];
// Единственный текст, который отправляет тестовый аккаунт Eskiz
const ESKIZ_TEST_TEXT = 'Bu Eskiz dan test';

type ChipColor = 'default' | 'success' | 'warning' | 'error' | 'info';
const STATUS_COLORS: Record<SmsStatus, ChipColor> = {
  PENDING: 'default', SENT: 'info', DELIVERED: 'success', UNDELIVERED: 'error', FAILED: 'error',
};

interface FormProps {
  provider: SmsProvider;
  gateway: SmsGateway | null;
  company: number | null;
  onClose: () => void;
  onSaved: (gateway: SmsGateway) => void;
}

function GatewayForm({ provider, gateway, company, onClose, onSaved }: FormProps) {
  const { t } = useTranslation();
  const [login, setLogin] = useState(gateway?.login ?? '');
  const [password, setPassword] = useState('');
  const [sender, setSender] = useState(gateway?.sender ?? '');
  const [apiUrl, setApiUrl] = useState(gateway?.api_url ?? '');
  const [isActive, setIsActive] = useState(gateway?.is_active ?? true);
  const isEskiz = provider === 'ESKIZ';

  const mutation = useMutation({
    mutationFn: () => {
      const payload: SmsGatewayPayload = {
        provider, login: login.trim(), password: password.trim(), sender: sender.trim(),
        api_url: isEskiz ? '' : apiUrl.trim(), is_active: isActive,
        ...(gateway ? {} : { company }),
      };
      return gateway ? updateSmsGateway(gateway.id, payload) : createSmsGateway(payload);
    },
    onSuccess: onSaved,
  });

  const complete = login.trim() && (gateway || password.trim()) && (isEskiz || sender.trim());
  const keepHint = gateway ? t('pages.sms.keep_secret') : undefined;

  return (
    <Dialog open onClose={onClose} maxWidth="sm" fullWidth>
      <form onSubmit={(event) => { event.preventDefault(); mutation.mutate(); }}>
        <DialogTitle>
          {gateway ? t('pages.sms.edit') : t('pages.sms.connect')}: {PROVIDERS.find((p) => p.id === provider)?.label}
        </DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {mutation.isError && (
              <Alert severity="error">{extractApiError(mutation.error, t('errors.update_error'))}</Alert>
            )}
            <Alert severity="info">{t(`pages.sms.info_${provider}`)}</Alert>
            <TextField
              label={t(`pages.sms.login_${provider}`)} value={login} onChange={(e) => setLogin(e.target.value)}
              required fullWidth autoComplete="off" type={isEskiz ? 'email' : 'text'}
            />
            <TextField
              label={t('pages.sms.password')} value={password} type="password" autoComplete="new-password"
              onChange={(e) => setPassword(e.target.value)} required={!gateway} fullWidth helperText={keepHint}
            />
            <TextField
              label={t('pages.sms.sender')} value={sender} onChange={(e) => setSender(e.target.value)}
              required={!isEskiz} fullWidth helperText={t(`pages.sms.sender_hint_${provider}`)}
              placeholder={isEskiz ? '4546' : undefined}
            />
            {!isEskiz && (
              <TextField
                label={t('pages.sms.api_url')} value={apiUrl} onChange={(e) => setApiUrl(e.target.value)}
                fullWidth helperText={t('pages.sms.api_url_hint')} placeholder="https://"
              />
            )}
            <FormControlLabel
              control={<Switch checked={isActive} onChange={(e) => setIsActive(e.target.checked)} />}
              label={t('pages.sms.active')}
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

function TestDialog({ gateway, onClose, onSent }: { gateway: SmsGateway; onClose: () => void; onSent: () => void }) {
  const { t } = useTranslation();
  const isEskiz = gateway.provider === 'ESKIZ';
  const [phone, setPhone] = useState('+998 ');
  const [text, setText] = useState(isEskiz ? ESKIZ_TEST_TEXT : '');
  const [result, setResult] = useState<SmsMessage | null>(null);

  const mutation = useMutation({
    mutationFn: () => sendTestSms(gateway.id, phone, text),
    onSuccess: (message) => { setResult(message); onSent(); },
  });

  return (
    <Dialog open onClose={onClose} maxWidth="xs" fullWidth>
      <form onSubmit={(event) => { event.preventDefault(); setResult(null); mutation.mutate(); }}>
        <DialogTitle>{t('pages.sms.test_title')}: {gateway.provider_label}</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {mutation.isError && <Alert severity="error">{extractApiError(mutation.error, t('common.error'))}</Alert>}
            {result && (result.status === 'FAILED'
              ? <Alert severity="error">{result.error || t('pages.sms.status.FAILED')}</Alert>
              : <Alert severity="success">{t('pages.sms.result_sent')}</Alert>)}
            <TextField
              label={t('common.phone')} value={phone} onChange={(e) => setPhone(e.target.value)}
              required fullWidth inputProps={{ inputMode: 'tel' }}
            />
            <TextField
              label={t('pages.sms.text')} value={text} onChange={(e) => setText(e.target.value)}
              required fullWidth multiline minRows={3}
              helperText={[
                t('pages.sms.parts', { count: smsParts(text) }),
                isEskiz ? t('pages.sms.test_hint_ESKIZ') : '',
              ].filter(Boolean).join(' · ')}
            />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>{t('common.close')}</Button>
          <Button type="submit" variant="contained" disabled={!text.trim() || mutation.isPending}>
            {mutation.isPending ? t('common.loading') : t('common.send')}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

function MessageLog({ company }: { company: number | null }) {
  const { t, i18n } = useTranslation();
  const { data, isLoading, isFetching, refetch } = useQuery({
    queryKey: [...MESSAGES_KEY, company],
    queryFn: () => getSmsMessages(company),
  });

  return (
    <Box sx={{ mt: 4 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
        <Typography variant="subtitle1" fontWeight="medium">{t('pages.sms.journal')}</Typography>
        <Tooltip title={t('common.refresh')}>
          <span>
            <IconButton size="small" onClick={() => refetch()} disabled={isFetching}>
              <RefreshIcon fontSize="small" />
            </IconButton>
          </span>
        </Tooltip>
      </Box>
      {isLoading && <CircularProgress size={24} />}
      {!isLoading && !data?.length && (
        <Typography variant="body2" color="text.secondary">{t('pages.sms.no_messages')}</Typography>
      )}
      {!!data?.length && (
        <TableContainer component={Paper} variant="outlined">
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>{t('pages.sms.col_created')}</TableCell>
                <TableCell>{t('pages.sms.col_recipient')}</TableCell>
                <TableCell>{t('pages.sms.text')}</TableCell>
                <TableCell>{t('pages.sms.col_provider')}</TableCell>
                <TableCell>{t('common.status')}</TableCell>
                <TableCell>{t('pages.sms.col_result')}</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {data.map((row) => (
                <TableRow key={row.id}>
                  <TableCell sx={{ whiteSpace: 'nowrap' }}>
                    {formatDateTime(row.created_at, i18n.language)}
                    <Typography variant="caption" color="text.secondary" display="block">
                      {t(`pages.sms.purpose.${row.purpose}`)}{row.created_by_name ? ` · ${row.created_by_name}` : ''}
                    </Typography>
                  </TableCell>
                  <TableCell sx={{ whiteSpace: 'nowrap' }}>{row.phone}</TableCell>
                  <TableCell sx={{ maxWidth: 260 }}>
                    <Typography variant="body2" noWrap title={row.text}>{row.text}</Typography>
                  </TableCell>
                  <TableCell sx={{ whiteSpace: 'nowrap' }}>{row.provider_label || '—'}</TableCell>
                  <TableCell>
                    <Chip size="small" color={STATUS_COLORS[row.status]} label={t(`pages.sms.status.${row.status}`)} />
                  </TableCell>
                  <TableCell sx={{ maxWidth: 320 }}>
                    <Typography variant="body2" color={row.error ? 'error' : 'text.secondary'} sx={{ whiteSpace: 'pre-line' }}>
                      {row.error || row.provider_status || '—'}
                    </Typography>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      )}
    </Box>
  );
}

export default function SmsGatewaysManager() {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const { user } = useAuthStore();
  const systemAdmin = isSystemAdmin(user);
  const canAdd = hasPermission(user, 'ADD', 'SETTINGS');
  const canEdit = hasPermission(user, 'EDIT', 'SETTINGS');
  const canDelete = hasPermission(user, 'DELETE', 'SETTINGS');

  // Системный администратор ведёт SMS любой компании, остальные — своей
  const [company, setCompany] = useState<number | null>(user?.company ?? null);
  const [editing, setEditing] = useState<{ provider: SmsProvider; gateway: SmsGateway | null } | null>(null);
  const [testing, setTesting] = useState<SmsGateway | null>(null);

  const { data: companies } = useQuery({
    queryKey: ['companies'], queryFn: () => getCompanies(), enabled: systemAdmin,
  });
  useEffect(() => {
    if (systemAdmin && company === null && companies?.length) setCompany(companies[0].id);
  }, [systemAdmin, company, companies]);

  const { data: gateways, isLoading, isError } = useQuery({ queryKey: QUERY_KEY, queryFn: getSmsGateways });
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: QUERY_KEY });
    queryClient.invalidateQueries({ queryKey: MESSAGES_KEY });
  };

  // Отказ провайдера сервер запоминает в подключении — после обновления он виден в карточке
  const check = useMutation({ mutationFn: checkSmsGateway, onSettled: refresh });
  const primary = useMutation({ mutationFn: makeSmsGatewayPrimary, onSuccess: refresh });
  const remove = useMutation({ mutationFn: deleteSmsGateway, onSuccess: refresh });

  const own = (gateways ?? []).filter((row) => !systemAdmin || row.company === company);
  const activeSorted = own.filter((row) => row.is_active).sort((a, b) => a.priority - b.priority || a.id - b.id);
  const primaryId = activeSorted[0]?.id;

  const handleSaved = (saved: SmsGateway) => {
    setEditing(null);
    refresh();
    check.mutate(saved.id);
  };

  if (isLoading) {
    return <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}><CircularProgress /></Box>;
  }

  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 2, mb: 2, flexWrap: 'wrap' }}>
        <Typography variant="h6">{t('pages.sms.title')}</Typography>
        {systemAdmin && (
          <FormControl size="small" sx={{ minWidth: 220 }}>
            <InputLabel>{t('common.company')}</InputLabel>
            <Select label={t('common.company')} value={company ?? ''} onChange={(e) => setCompany(Number(e.target.value))}>
              {companies?.map((row) => <MenuItem key={row.id} value={row.id}>{row.name}</MenuItem>)}
            </Select>
          </FormControl>
        )}
      </Box>
      <Alert severity="info" sx={{ mb: 2 }}>{t('pages.sms.subtitle')}</Alert>
      {isError && <Alert severity="error" sx={{ mb: 2 }}>{t('common.error')}</Alert>}
      {(remove.isError || primary.isError) && (
        <Alert severity="error" sx={{ mb: 2 }}>{extractApiError(remove.error || primary.error, t('common.error'))}</Alert>
      )}

      <Stack spacing={2}>
        {PROVIDERS.map(({ id, label }) => {
          const gateway = own.find((row) => row.provider === id) ?? null;
          if (!gateway) {
            return (
              <Paper key={id} variant="outlined" sx={{ p: 2, display: 'flex', alignItems: 'center', gap: 2, flexWrap: 'wrap' }}>
                <Typography variant="subtitle1" fontWeight="medium">{label}</Typography>
                <Chip size="small" label={t('pages.sms.not_connected')} />
                <Box sx={{ flexGrow: 1 }} />
                {canAdd && (
                  <Button size="small" variant="contained" disabled={systemAdmin && !company}
                    onClick={() => setEditing({ provider: id, gateway: null })}>
                    {t('pages.sms.connect')}
                  </Button>
                )}
              </Paper>
            );
          }
          const checking = check.isPending && check.variables === gateway.id;
          const isPrimary = gateway.id === primaryId;
          return (
            <Paper key={id} variant="outlined" sx={{ p: 2 }}>
              <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
                <Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                    <Typography variant="subtitle1" fontWeight="medium">{label}</Typography>
                    {!gateway.is_active
                      ? <Chip size="small" label={t('pages.sms.disabled')} />
                      : <Chip size="small" color={isPrimary ? 'primary' : 'default'} variant={isPrimary ? 'filled' : 'outlined'}
                          label={isPrimary ? t('pages.sms.primary') : t('pages.sms.backup')} />}
                  </Box>
                  <Typography variant="body2" color="text.secondary">
                    {[gateway.login, gateway.sender || (gateway.provider === 'ESKIZ' ? '4546' : '')].filter(Boolean).join(' · ')}
                  </Typography>
                  <Typography variant="body2" color="text.secondary">
                    {t('pages.sms.last_check')}: {gateway.last_check_at
                      ? `${formatDateTime(gateway.last_check_at, i18n.language)}${gateway.last_check_info ? ` — ${gateway.last_check_info}` : ''}`
                      : '—'}
                    {' · '}
                    {t('pages.sms.last_sent')}: {formatDateTime(gateway.last_sent_at, i18n.language) || '—'}
                  </Typography>
                </Box>
                <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1, flexWrap: 'wrap' }}>
                  {canEdit && (
                    <Button size="small" variant="outlined" disabled={checking} onClick={() => check.mutate(gateway.id)}>
                      {checking ? t('common.loading') : t('pages.sms.check')}
                    </Button>
                  )}
                  {canEdit && (
                    <Button size="small" variant="outlined" onClick={() => setTesting(gateway)}>
                      {t('pages.sms.test_send')}
                    </Button>
                  )}
                  {canEdit && gateway.is_active && !isPrimary && (
                    <Button size="small" disabled={primary.isPending} onClick={() => primary.mutate(gateway.id)}>
                      {t('pages.sms.make_primary')}
                    </Button>
                  )}
                  {canEdit && (
                    <Tooltip title={t('common.edit')}>
                      <IconButton size="small" onClick={() => setEditing({ provider: id, gateway })}>
                        <EditIcon fontSize="small" />
                      </IconButton>
                    </Tooltip>
                  )}
                  {canDelete && (
                    <Tooltip title={t('common.delete')}>
                      <IconButton
                        size="small" color="error"
                        onClick={() => { if (confirm(t('pages.sms.confirm_delete'))) remove.mutate(gateway.id); }}
                      >
                        <DeleteIcon fontSize="small" />
                      </IconButton>
                    </Tooltip>
                  )}
                </Box>
              </Box>
              {gateway.last_error && <Alert severity="error" sx={{ mt: 2 }}>{gateway.last_error}</Alert>}
              {gateway.provider === 'PLAYMOBILE' && gateway.callback_url && (
                <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 1.5 }}>
                  {t('pages.sms.delivery_hint_PLAYMOBILE')}{' '}
                  <Box component="span" sx={{ fontFamily: 'monospace', wordBreak: 'break-all' }}>{gateway.callback_url}</Box>
                </Typography>
              )}
            </Paper>
          );
        })}
      </Stack>

      <MessageLog company={systemAdmin ? company : null} />

      {editing && (
        <GatewayForm
          provider={editing.provider} gateway={editing.gateway} company={company}
          onClose={() => setEditing(null)} onSaved={handleSaved}
        />
      )}
      {testing && (
        <TestDialog gateway={testing} onClose={() => setTesting(null)} onSent={refresh} />
      )}
    </Box>
  );
}
