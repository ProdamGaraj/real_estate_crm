// src/components/distribution/ShiftButton.tsx
//
// «На смене» в шапке: включил — получаешь новые заявки из очереди, выключил
// — не получаешь. Кнопку видят только участники групп распределения. Смена
// закрывается сама в полночь: утром её включают заново.

import { Button, Tooltip } from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { getMyShift, setMyShift } from '../../api/distribution';
import { useIsMobile } from '../../hooks/useMobile';
import { useAuthStore } from '../../store/authStore';

const QUERY_KEY = ['distribution', 'me'];

export default function ShiftButton() {
  const { t } = useTranslation();
  const isMobile = useIsMobile();
  const queryClient = useQueryClient();
  // Шапка рисуется раньше, чем восстановлен вход: до него запрос ушёл бы без токена
  const signedIn = useAuthStore((state) => state.isAuthenticated && !state.isRestoring);
  // Участникам — раз в пять минут: после полуночи кнопка сама покажет «Не на смене»
  const { data } = useQuery({
    queryKey: QUERY_KEY, queryFn: getMyShift, enabled: signedIn,
    refetchInterval: (query) => (query.state.data?.participant ? 5 * 60 * 1000 : false),
  });
  const toggle = useMutation({
    mutationFn: (on: boolean) => setMyShift(on),
    onSuccess: (state) => {
      queryClient.setQueryData(QUERY_KEY, state);
      // Выход на смену сразу раздаёт ждавшие заявки — списки и задачи устарели
      queryClient.invalidateQueries({ queryKey: ['applications'] });
      queryClient.invalidateQueries({ queryKey: ['tasks'] });
    },
  });

  if (!data?.participant) return null;
  const on = data.on_shift;
  return (
    <Tooltip title={on ? t('distribution.shift_tooltip_on') : t('distribution.shift_tooltip_off')}>
      <Button
        size="small"
        variant={on ? 'contained' : 'outlined'}
        color={on ? 'success' : 'inherit'}
        disabled={toggle.isPending}
        onClick={() => toggle.mutate(!on)}
        sx={{ mr: 1, whiteSpace: 'nowrap', minWidth: 0, px: isMobile ? 1 : 1.5 }}
      >
        {on ? t('distribution.shift_on') : t('distribution.shift_off')}
      </Button>
    </Tooltip>
  );
}
