import { useState } from 'react';
import { Alert, Box, Button, CircularProgress, Stack, Typography } from '@mui/material';
import PlayArrowIcon from '@mui/icons-material/PlayArrow';
import DownloadIcon from '@mui/icons-material/Download';
import { useTranslation } from 'react-i18next';
import { getRecordingLink, type CallRecordingInfo, formatDuration } from '../../api/calls';

interface Props {
  callId: number;
  recording: CallRecordingInfo | null;
}

/**
 * Прослушивание записи разговора.
 *
 * Ссылка запрашивается по нажатию, а не вместе с карточкой. Она подписана
 * и живёт ограниченное время: полученная заранее, она успела бы протухнуть,
 * пока менеджер читает карточку.
 *
 * Отказ показывается по-разному, потому что это три разные ситуации и
 * действия у них разные:
 *
 * * 403 — права слушать нет. Идти к администратору.
 * * 404 — записи не было вовсе. Звонок мог не состояться.
 * * 410 — запись была, но удалена у поставщика. Облако хранит файлы
 *   ограниченное время, и это уже не исправить — честнее сказать прямо,
 *   чем показывать пустой плеер, в котором человек будет искать ошибку
 *   у себя.
 */
export default function CallRecordingPlayer({ callId, recording }: Props) {
  const { t } = useTranslation();
  const [url, setUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!recording) {
    return (
      <Typography variant="body2" color="text.secondary">
        {t('calls.recording_absent')}
      </Typography>
    );
  }

  if (recording.status === 'expired') {
    return <Alert severity="warning">{t('calls.recording_expired')}</Alert>;
  }

  if (recording.status === 'pending') {
    return <Alert severity="info">{t('calls.recording_pending')}</Alert>;
  }

  if (recording.status === 'failed') {
    return <Alert severity="error">{t('calls.recording_failed')}</Alert>;
  }

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const link = await getRecordingLink(callId);
      setUrl(link.url);
    } catch (e: unknown) {
      const status = (e as { response?: { status?: number } })?.response?.status;
      if (status === 403) setError(t('calls.recording_forbidden'));
      else if (status === 404) setError(t('calls.recording_absent'));
      else if (status === 410) setError(t('calls.recording_expired'));
      else setError(t('calls.recording_error'));
    } finally {
      setLoading(false);
    }
  };

  if (error) {
    return <Alert severity="warning">{error}</Alert>;
  }

  if (!url) {
    return (
      <Stack direction="row" spacing={1} alignItems="center">
        <Button
          variant="outlined"
          size="small"
          startIcon={loading ? <CircularProgress size={16} /> : <PlayArrowIcon />}
          onClick={load}
          disabled={loading}
        >
          {t('calls.listen')}
        </Button>
        {recording.duration_sec > 0 && (
          <Typography variant="body2" color="text.secondary">
            {formatDuration(recording.duration_sec)}
          </Typography>
        )}
      </Stack>
    );
  }

  return (
    <Box>
      {/* autoPlay намеренно: кнопку «Слушать» уже нажали, второй клик лишний */}
      <audio controls autoPlay src={url} style={{ width: '100%' }}>
        <track kind="captions" />
      </audio>
      <Button
        size="small"
        startIcon={<DownloadIcon />}
        href={url}
        download
        sx={{ mt: 1 }}
      >
        {t('calls.download')}
      </Button>
    </Box>
  );
}
