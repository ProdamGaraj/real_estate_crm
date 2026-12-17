import { useEffect, useState } from 'react';
import {
  Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions,
  DialogContent, DialogTitle, Divider, FormControl, Grid, InputLabel,
  Link as MuiLink, MenuItem, Select, Stack, TextField, Typography,
} from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router-dom';
import {
  getCall, getCallResults, updateCall, formatDuration,
  type CallResult,
} from '../../api/calls';
import CallRecordingPlayer from './CallRecordingPlayer';

interface Props {
  callId: number | null;
  onClose: () => void;
}

/**
 * Карточка звонка.
 *
 * Правятся только итог и комментарий. Номер, время и длительность пришли
 * от оператора связи и показаны как есть: раздел нужен как доказательство
 * в спорной ситуации, а переписанное задним числом ничего не доказывает.
 * Бэкенд эти поля тоже не принимает — здесь они просто не редактируются,
 * чтобы не предлагать того, что всё равно не сохранится.
 */
export default function CallDetailModal({ callId, onClose }: Props) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [result, setResult] = useState<number | ''>('');
  const [comment, setComment] = useState('');
  const [saveError, setSaveError] = useState<string | null>(null);

  const { data: call, isLoading } = useQuery({
    queryKey: ['call', callId],
    queryFn: () => getCall(callId as number),
    enabled: callId != null,
  });

  const { data: results } = useQuery<CallResult[]>({
    queryKey: ['call-results'],
    queryFn: getCallResults,
    // Справочник меняется редко: перезапрашивать его на каждое открытие
    // карточки незачем
    staleTime: 5 * 60 * 1000,
  });

  useEffect(() => {
    if (call) {
      setResult(call.result ?? '');
      setComment(call.comment ?? '');
      setSaveError(null);
    }
  }, [call]);

  const mutation = useMutation({
    mutationFn: updateCall,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['calls'] });
      queryClient.invalidateQueries({ queryKey: ['call', callId] });
      queryClient.invalidateQueries({ queryKey: ['call-stats'] });
      onClose();
    },
    onError: () => setSaveError(t('calls.save_error')),
  });

  const save = () => {
    if (callId == null) return;
    mutation.mutate({
      id: callId,
      payload: { result: result === '' ? null : result, comment },
    });
  };

  const dirty = call ? (result !== (call.result ?? '') || comment !== (call.comment ?? '')) : false;

  return (
    <Dialog open={callId != null} onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle>{t('calls.card_title')}</DialogTitle>
      <DialogContent dividers>
        {isLoading || !call ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
            <CircularProgress />
          </Box>
        ) : (
          <Stack spacing={2}>
            <Grid container spacing={2}>
              <Grid size={{ xs: 12, sm: 6 }}>
                <Typography variant="caption" color="text.secondary">
                  {t('calls.field_client_phone')}
                </Typography>
                <Typography>{call.client_phone}</Typography>
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <Typography variant="caption" color="text.secondary">
                  {t('calls.field_started_at')}
                </Typography>
                <Typography>{new Date(call.started_at).toLocaleString()}</Typography>
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <Typography variant="caption" color="text.secondary">
                  {t('calls.field_user')}
                </Typography>
                <Typography>{call.user_name || '—'}</Typography>
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <Typography variant="caption" color="text.secondary">
                  {t('calls.field_talk')}
                </Typography>
                <Typography>{formatDuration(call.talk_sec)}</Typography>
              </Grid>
              <Grid size={{ xs: 12 }}>
                <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
                  <Chip size="small" label={call.direction_display} />
                  <Chip
                    size="small"
                    label={call.status_display}
                    color={call.status === 'answered' ? 'success' : 'default'}
                  />
                  {/* Ручной звонок помечаем явно: он не подтверждён
                      оператором связи, и доверие к нему другое */}
                  {call.source === 'manual' && (
                    <Chip size="small" color="warning" label={t('calls.source_manual')} />
                  )}
                </Stack>
              </Grid>
              {call.client && (
                <Grid size={{ xs: 12 }}>
                  <MuiLink component={RouterLink} to={`/clients/${call.client}`}>
                    {call.client_name || t('calls.open_client')}
                  </MuiLink>
                </Grid>
              )}
            </Grid>

            <Divider />

            <Box>
              <Typography variant="subtitle2" gutterBottom>
                {t('calls.recording')}
              </Typography>
              <CallRecordingPlayer callId={call.id} recording={call.recording} />
            </Box>

            <Divider />

            <FormControl fullWidth size="small">
              <InputLabel>{t('calls.field_result')}</InputLabel>
              <Select
                value={result}
                label={t('calls.field_result')}
                onChange={(e) => {
                  const value = e.target.value as number | '';
                  setResult(value === '' ? '' : Number(value));
                }}
              >
                <MenuItem value="">
                  <em>{t('calls.result_empty')}</em>
                </MenuItem>
                {(results || []).map((item) => (
                  <MenuItem key={item.id} value={item.id}>{item.name}</MenuItem>
                ))}
              </Select>
            </FormControl>

            <TextField
              label={t('calls.field_comment')}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              multiline
              minRows={3}
              fullWidth
              size="small"
            />

            {saveError && <Alert severity="error">{saveError}</Alert>}
          </Stack>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t('common.close')}</Button>
        <Button
          variant="contained"
          onClick={save}
          disabled={!dirty || mutation.isPending}
        >
          {t('common.save')}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
