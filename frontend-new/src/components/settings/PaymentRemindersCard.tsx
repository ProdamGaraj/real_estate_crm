// real_estate_crm/frontend-new/src/components/settings/PaymentRemindersCard.tsx

/**
 * Напоминания о платежах: когда, кому и какими словами.
 *
 * SMS уходят живым людям и стоят денег, поэтому включение идёт через окно
 * «что уйдёт сегодня»: при первом запуске это вся накопленная просрочка.
 * Тексты проходят модерацию у Eskiz — отдать их туда можно отсюда же.
 */

import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import {
  Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, FormControl,
  FormControlLabel, Grid, InputLabel, MenuItem, Paper, Select, Stack, Switch, TextField, Typography,
} from '@mui/material';

import {
  getReminderSettings, getSmsTemplates, previewReminders, saveReminderSettings, submitSmsTemplate,
  type ReminderPreviewRow, type ReminderRules, type ReminderSettings, type SmsGateway,
} from '../../api/sms';
import { extractApiError } from '../../utils/apiError';

const TOKENS = ['contract', 'amount', 'date', 'days', 'name', 'project', 'company'] as const;
type TextName = 'text_before' | 'text_overdue';

/**
 * Образцы — это тексты для клиентов, а не подписи интерфейса, поэтому живут
 * здесь, а не в переводах. Узбекский латиницей: в одно SMS входит 160 знаков
 * против 70 у кириллицы.
 */
const SAMPLES: Record<TextName, { uz: string; ru: string }> = {
  text_before: {
    uz: "Hurmatli mijoz! {contract}-shartnoma bo'yicha {amount} to'lov muddati {date}. {company}",
    ru: 'Уважаемый клиент! {date} срок платежа {amount} по договору {contract}. {company}',
  },
  text_overdue: {
    uz: "Hurmatli mijoz! {contract}-shartnoma bo'yicha {amount} to'lov {days} kunga kechikdi. Iltimos, to'lovni amalga oshiring. {company}",
    ru: 'Уважаемый клиент! Платёж {amount} по договору {contract} просрочен, дней: {days}. Просим оплатить. {company}',
  },
};

const TEMPLATE_COLORS: Record<string, 'success' | 'error' | 'warning'> = {
  service: 'success', reklama: 'warning', rejected: 'error',
};

/** Форма хранит числа строками: иначе поле нельзя очистить, чтобы ввести новое */
interface Draft {
  is_enabled: boolean;
  days_before: string;
  overdue_every_days: string;
  overdue_limit_days: string;
  send_from: number;
  send_until: number;
  text_before: string;
  text_overdue: string;
}

const toDraft = (data: ReminderSettings): Draft => ({
  is_enabled: data.is_enabled,
  days_before: data.days_before.join(', '),
  overdue_every_days: String(data.overdue_every_days),
  overdue_limit_days: data.overdue_limit_days ? String(data.overdue_limit_days) : '',
  send_from: data.send_from,
  send_until: data.send_until,
  text_before: data.text_before,
  text_overdue: data.text_overdue,
});

const toRules = (draft: Draft): ReminderRules => ({
  is_enabled: draft.is_enabled,
  days_before: (draft.days_before.match(/\d+/g) ?? []).map(Number),
  overdue_every_days: Number(draft.overdue_every_days) || 0,
  overdue_limit_days: Number(draft.overdue_limit_days) || null,
  send_from: draft.send_from,
  send_until: draft.send_until,
  text_before: draft.text_before,
  text_overdue: draft.text_overdue,
});

const hourLabel = (hour: number) => `${String(hour).padStart(2, '0')}:00`;

function PreviewRow({ row }: { row: ReminderPreviewRow }) {
  const { t } = useTranslation();
  return (
    <Box sx={{ py: 1, borderBottom: 1, borderColor: 'divider' }}>
      <Typography variant="body2">
        <b>{row.client}</b>{row.contract_number && ` · ${row.contract_number}`}{row.phone && ` · ${row.phone}`}
      </Typography>
      <Typography variant="body2" color={row.skip ? 'warning.main' : 'text.secondary'}>
        {row.skip ? t(`pages.sms.reminders.skip_${row.skip}`) : row.text}
      </Typography>
    </Box>
  );
}

function PreviewDialog({ rules, company, enabling, saving, onConfirm, onClose }: {
  rules: ReminderRules; company: number | null; enabling: boolean; saving: boolean; onConfirm: () => void; onClose: () => void;
}) {
  const { t } = useTranslation();
  const { data, isFetching, error } = useQuery({
    queryKey: ['smsReminders', 'preview', company, rules],
    queryFn: () => previewReminders(rules, company),
    gcTime: 0,
    retry: false,
  });
  return (
    <Dialog open onClose={onClose} maxWidth="md" fullWidth>
      <DialogTitle>{enabling ? t('pages.sms.reminders.enable_title') : t('pages.sms.reminders.preview_title')}</DialogTitle>
      <DialogContent dividers>
        {isFetching && !data && <CircularProgress size={24} />}
        {error && <Alert severity="error">{extractApiError(error, t('common.error'))}</Alert>}
        {data && (
          <Stack spacing={2}>
            <Alert severity={enabling && data.before + data.overdue > 0 ? 'warning' : 'info'}>
              {t('pages.sms.reminders.preview_total', {
                total: data.before + data.overdue, before: data.before, overdue: data.overdue, parts: data.parts,
              })}
              {data.parts > data.before + data.overdue && ` ${t('pages.sms.reminders.parts_hint')}`}
            </Alert>
            {data.rows.length > 0 && (
              <Box>
                {data.rows.map((row) => <PreviewRow key={`${row.deal}-${row.kind}-${row.days}`} row={row} />)}
                {data.before + data.overdue > data.rows.length && (
                  <Typography variant="caption" color="text.secondary">
                    {t('pages.sms.reminders.preview_more', { count: data.before + data.overdue - data.rows.length })}
                  </Typography>
                )}
              </Box>
            )}
            {data.skipped_count > 0 && (
              <Box>
                <Typography variant="subtitle2">{t('pages.sms.reminders.skipped', { count: data.skipped_count })}</Typography>
                {data.skipped.map((row) => <PreviewRow key={`${row.deal}-${row.kind}-${row.days}`} row={row} />)}
              </Box>
            )}
          </Stack>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{enabling ? t('common.cancel') : t('common.close')}</Button>
        {enabling && (
          <Button variant="contained" disabled={!data || saving} onClick={onConfirm}>
            {saving ? t('common.saving') : t('pages.sms.reminders.enable')}
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
}

/** Тексты в кабинете Eskiz; с `submit` — сначала отдать новый на модерацию */
function TemplatesDialog({ gateway, submit, onClose }: { gateway: SmsGateway; submit: string | null; onClose: () => void }) {
  const { t } = useTranslation();
  const [sent, setSent] = useState(false);
  const { data, isFetching, error, refetch } = useQuery({
    queryKey: ['smsTemplates', gateway.id], queryFn: () => getSmsTemplates(gateway.id), retry: false,
  });
  const queryClient = useQueryClient();
  const send = useMutation({
    mutationFn: () => submitSmsTemplate(gateway.id, submit ?? ''),
    onSuccess: (rows) => { setSent(true); queryClient.setQueryData(['smsTemplates', gateway.id], rows); },
  });
  return (
    <Dialog open onClose={onClose} maxWidth="md" fullWidth>
      <DialogTitle>{t('pages.sms.reminders.templates_title')}</DialogTitle>
      <DialogContent dividers>
        <Stack spacing={2}>
          {submit && !sent && (
            <Paper variant="outlined" sx={{ p: 2 }}>
              <Typography variant="body2" sx={{ mb: 1 }}>{submit}</Typography>
              <Typography variant="caption" color="text.secondary" component="div" sx={{ mb: 1 }}>
                {t('pages.sms.reminders.submit_hint')}
              </Typography>
              <Button variant="contained" size="small" disabled={send.isPending} onClick={() => send.mutate()}>
                {send.isPending ? t('common.loading') : t('pages.sms.reminders.submit')}
              </Button>
            </Paper>
          )}
          {sent && <Alert severity="success">{t('pages.sms.reminders.submitted')}</Alert>}
          {send.isError && <Alert severity="error">{extractApiError(send.error, t('common.error'))}</Alert>}
          {error && <Alert severity="error">{extractApiError(error, t('common.error'))}</Alert>}
          {isFetching && !data && <CircularProgress size={24} />}
          {data?.length === 0 && <Typography color="text.secondary">{t('pages.sms.reminders.no_templates')}</Typography>}
          {data?.map((row) => (
            <Box key={row.id} sx={{ display: 'flex', gap: 2, justifyContent: 'space-between', alignItems: 'flex-start' }}>
              <Typography variant="body2">{row.text}</Typography>
              <Chip size="small" color={TEMPLATE_COLORS[row.status] ?? 'default'}
                label={t(`pages.sms.reminders.template_${row.status}`, { defaultValue: row.status })} />
            </Box>
          ))}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={() => refetch()} disabled={isFetching}>{t('common.refresh')}</Button>
        <Button onClick={onClose}>{t('common.close')}</Button>
      </DialogActions>
    </Dialog>
  );
}

interface CardProps {
  company: number | null;
  canEdit: boolean;
  /** Подключение Eskiz, если есть: тексты на модерацию уходят туда */
  eskiz: SmsGateway | null;
}

export default function PaymentRemindersCard({ company, canEdit, eskiz }: CardProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const key = ['smsReminders', 'settings', company];
  const { data, isError } = useQuery({ queryKey: key, queryFn: () => getReminderSettings(company) });
  const [draft, setDraft] = useState<Draft | null>(null);
  const [preview, setPreview] = useState<'look' | 'enable' | null>(null);
  const [templates, setTemplates] = useState<{ submit: string | null } | null>(null);
  const inputs = useRef<Partial<Record<TextName, HTMLTextAreaElement | null>>>({});

  useEffect(() => { if (data) setDraft(toDraft(data)); }, [data]);

  const save = useMutation({
    mutationFn: (rules: ReminderRules) => saveReminderSettings(rules, company),
    onSuccess: (saved) => queryClient.setQueryData(key, saved),
    onSettled: () => setPreview(null),
  });

  if (isError) return <Alert severity="error" sx={{ mt: 4 }}>{t('common.error')}</Alert>;
  if (!data || !draft) return <CircularProgress size={24} sx={{ mt: 4 }} />;

  const set = <K extends keyof Draft>(name: K, value: Draft[K]) => {
    save.reset();
    setDraft({ ...draft, [name]: value });
  };
  const dirty = JSON.stringify(toDraft(data)) !== JSON.stringify(draft);
  const rules = toRules(draft);
  const submit = () => (draft.is_enabled && !data.is_enabled ? setPreview('enable') : save.mutate(rules));

  /** Подстановка встаёт туда, где стоит курсор */
  const insert = (name: TextName, token: string) => {
    const input = inputs.current[name];
    const from = input?.selectionStart ?? draft[name].length;
    const to = input?.selectionEnd ?? from;
    const piece = `{${token}}`;
    set(name, draft[name].slice(0, from) + piece + draft[name].slice(to));
    requestAnimationFrame(() => {
      input?.focus();
      input?.setSelectionRange(from + piece.length, from + piece.length);
    });
  };

  const textBlock = (name: TextName) => (
    <Box>
      <TextField
        fullWidth multiline minRows={2} label={t(`pages.sms.reminders.${name}`)} value={draft[name]} disabled={!canEdit}
        onChange={(event) => set(name, event.target.value)} inputRef={(node) => { inputs.current[name] = node; }}
        slotProps={{ htmlInput: { maxLength: 600 } }}
      />
      {canEdit && (
        <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap" alignItems="center" sx={{ mt: 1 }}>
          {TOKENS.map((token) => (
            <Chip key={token} size="small" variant="outlined" label={t(`pages.sms.reminders.token_${token}`)}
              onClick={() => insert(name, token)} />
          ))}
          <Box sx={{ flexGrow: 1 }} />
          <Button size="small" onClick={() => set(name, SAMPLES[name].uz)}>{t('pages.sms.reminders.sample_uz')}</Button>
          <Button size="small" onClick={() => set(name, SAMPLES[name].ru)}>{t('pages.sms.reminders.sample_ru')}</Button>
          {eskiz && (
            <Button size="small" disabled={!draft[name].trim()} onClick={() => setTemplates({ submit: draft[name].trim() })}>
              {t('pages.sms.reminders.to_moderation')}
            </Button>
          )}
        </Stack>
      )}
    </Box>
  );

  return (
    <Paper variant="outlined" sx={{ p: 2, mt: 4 }}>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 2, flexWrap: 'wrap', mb: 1 }}>
        <Typography variant="subtitle1" fontWeight="medium">{t('pages.sms.reminders.title')}</Typography>
        <FormControlLabel
          control={<Switch checked={draft.is_enabled} disabled={!canEdit} onChange={(event) => set('is_enabled', event.target.checked)} />}
          label={t('pages.sms.reminders.enabled')}
        />
      </Box>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t('pages.sms.reminders.hint')}</Typography>
      <Stack spacing={2.5}>
        {draft.is_enabled && !data.has_gateway && <Alert severity="warning">{t('pages.sms.reminders.no_gateway')}</Alert>}
        <Grid container spacing={2}>
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <TextField fullWidth size="small" label={t('pages.sms.reminders.days_before')} value={draft.days_before} disabled={!canEdit}
              onChange={(event) => set('days_before', event.target.value)} placeholder="10, 1"
              helperText={t('pages.sms.reminders.days_before_hint')} />
          </Grid>
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <TextField fullWidth size="small" type="number" label={t('pages.sms.reminders.overdue_every')} disabled={!canEdit}
              value={draft.overdue_every_days} onChange={(event) => set('overdue_every_days', event.target.value)}
              helperText={t('pages.sms.reminders.overdue_every_hint')} slotProps={{ htmlInput: { min: 0, max: 90 } }} />
          </Grid>
          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
            <TextField fullWidth size="small" type="number" label={t('pages.sms.reminders.overdue_limit')} disabled={!canEdit}
              value={draft.overdue_limit_days} onChange={(event) => set('overdue_limit_days', event.target.value)}
              helperText={t('pages.sms.reminders.overdue_limit_hint')} slotProps={{ htmlInput: { min: 1 } }} />
          </Grid>
          {(['send_from', 'send_until'] as const).map((name) => (
            <Grid key={name} size={{ xs: 6, md: 4 }}>
              <FormControl fullWidth size="small" disabled={!canEdit}>
                <InputLabel>{t(`pages.sms.reminders.${name}`)}</InputLabel>
                <Select value={draft[name]} label={t(`pages.sms.reminders.${name}`)} onChange={(event) => set(name, Number(event.target.value))}>
                  {Array.from({ length: 24 }, (_, index) => (name === 'send_from' ? index : index + 1)).map((hour) => (
                    <MenuItem key={hour} value={hour}>{hourLabel(hour)}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>
          ))}
        </Grid>
        {textBlock('text_before')}
        {textBlock('text_overdue')}
        {save.isError && <Alert severity="error">{extractApiError(save.error, t('errors.update_error'))}</Alert>}
        <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
          {canEdit && (
            <Button variant="contained" disabled={!dirty || save.isPending} onClick={submit}>
              {save.isPending ? t('common.saving') : t('common.save')}
            </Button>
          )}
          <Button variant="outlined" onClick={() => setPreview('look')}>{t('pages.sms.reminders.preview')}</Button>
          {eskiz && canEdit && <Button onClick={() => setTemplates({ submit: null })}>{t('pages.sms.reminders.templates')}</Button>}
          {save.isSuccess && !dirty && (
            <Typography variant="body2" color="success.main">{t('pages.sms.reminders.saved')}</Typography>
          )}
        </Stack>
      </Stack>
      {preview && (
        <PreviewDialog rules={rules} company={company} enabling={preview === 'enable'} saving={save.isPending}
          onConfirm={() => save.mutate(rules)} onClose={() => setPreview(null)} />
      )}
      {templates && eskiz && <TemplatesDialog gateway={eskiz} submit={templates.submit} onClose={() => setTemplates(null)} />}
    </Paper>
  );
}
