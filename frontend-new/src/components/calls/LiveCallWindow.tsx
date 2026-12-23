// src/components/calls/LiveCallWindow.tsx
//
// Окно входящего звонка в углу экрана: кто звонит и ссылка на карточку.
// О звонке сообщает АТС, окно спрашивает CRM раз в три секунды — только у
// сотрудников с внутренним номером. Непринятый звонок закрывает окно сам;
// после разговора оно остаётся, пока его не закроют: карточку часто
// открывают, уже положив трубку.

import { useEffect, useState } from 'react';
import { Box, Button, Dialog, DialogContent, DialogTitle, IconButton, Paper, Stack, Typography } from '@mui/material';
import CloseIcon from '@mui/icons-material/Close';
import PhoneInTalkIcon from '@mui/icons-material/PhoneInTalk';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router-dom';

import { getLiveCall } from '../../api/calls';
import type { LiveCall } from '../../api/calls';
import { BOTTOM_NAV_HEIGHT, useIsMobile } from '../../hooks/useMobile';
import { useAuthStore } from '../../store/authStore';
import { hasPermission } from '../../utils/permissions';
import ClientForm from '../clients/ClientForm';

const POLL_MS = 3000;

export default function LiveCallWindow() {
  const { t } = useTranslation();
  const isMobile = useIsMobile();
  const user = useAuthStore((state) => state.user);
  const signedIn = useAuthStore((state) => state.isAuthenticated && !state.isRestoring);
  const [talked, setTalked] = useState<LiveCall | null>(null);
  const [closedId, setClosedId] = useState<string | null>(null);
  const [newClientPhone, setNewClientPhone] = useState<string | null>(null);

  const { data, refetch } = useQuery({
    queryKey: ['calls', 'live'],
    queryFn: getLiveCall,
    enabled: signedIn && hasPermission(user, 'VIEW', 'CALL'),
    refetchInterval: (query) => (query.state.data?.participant ? POLL_MS : false),
    // Сотрудник работает в другой вкладке, а телефон звонит: к его
    // возвращению окно уже должно быть открыто
    refetchIntervalInBackground: true,
  });
  const live = data?.call ?? null;

  useEffect(() => {
    if (live?.state === 'answered') setTalked(live);
    else if (live) setTalked(null);
  }, [live]);

  const call = live ?? talked;
  const visible = call !== null && call.call_id !== closedId;
  const title = !live ? t('calls.live_ended')
    : live.state === 'answered' ? t('calls.live_answered') : t('calls.live_ringing');

  return (
    <>
      {visible && (
        <Paper
          elevation={8}
          role="status"
          sx={{
            position: 'fixed',
            right: 16,
            left: isMobile ? 16 : 'auto',
            bottom: isMobile ? BOTTOM_NAV_HEIGHT + 16 : 24,
            width: isMobile ? 'auto' : 340,
            p: 2,
            borderLeft: 4,
            borderColor: live ? 'success.main' : 'divider',
            // Поверх открытых карточек и окон: звонок важнее
            zIndex: (theme) => theme.zIndex.snackbar,
          }}
        >
          <Stack direction="row" alignItems="center" spacing={1}>
            <PhoneInTalkIcon fontSize="small" color={live ? 'success' : 'disabled'} />
            <Typography variant="body2" color="text.secondary" sx={{ flex: 1 }}>{title}</Typography>
            <IconButton size="small" aria-label={t('common.close')} onClick={() => setClosedId(call.call_id)}>
              <CloseIcon fontSize="small" />
            </IconButton>
          </Stack>
          <Typography variant="h6">{call.client_phone || t('calls.live_hidden_number')}</Typography>
          {call.clients.length > 0 ? (
            <Stack spacing={1} sx={{ mt: 1 }}>
              {call.clients.map((client) => (
                <Button key={client.id} component={RouterLink} to={`/clients/${client.id}`} variant="contained"
                  size="small" sx={{ textTransform: 'none' }}>
                  {client.full_name}
                </Button>
              ))}
            </Stack>
          ) : (
            <Box sx={{ mt: 0.5 }}>
              <Typography variant="body2">{t('calls.live_unknown')}</Typography>
              {call.client_phone && hasPermission(user, 'ADD', 'CLIENT') && (
                <Button size="small" variant="contained" sx={{ mt: 1 }} onClick={() => setNewClientPhone(call.client_phone)}>
                  {t('pages.clients.create_client')}
                </Button>
              )}
            </Box>
          )}
        </Paper>
      )}

      {/* Отдельно от окна: клиент может положить трубку, пока форму заполняют */}
      <Dialog open={newClientPhone !== null} onClose={() => setNewClientPhone(null)} maxWidth="sm" fullWidth fullScreen={isMobile}>
        <DialogTitle>{t('pages.clients.new_client')}</DialogTitle>
        <DialogContent>
          <ClientForm
            initialPhone={newClientPhone ?? ''}
            onSuccess={() => {
              setNewClientPhone(null);
              // Разговор закончился — новой карточки в ответе уже не будет
              if (!live && call) setClosedId(call.call_id);
              refetch();
            }}
          />
        </DialogContent>
      </Dialog>
    </>
  );
}
