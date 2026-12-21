import { useEffect, useRef } from 'react';
import { useInfiniteQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Alert, Box, Button, CircularProgress, Stack, Typography } from '@mui/material';
import { getPropertyLogs } from '../../api/properties';
import { extractApiError } from '../../utils/apiError';
import { formatDateTime } from '../../utils/dateLocale';

interface PropertyHistoryProps {
  projectId: number;
  buildingId: number;
  propertyId: number;
}

/**
 * История объекта: от новых событий к старым, следующая порция — при прокрутке.
 *
 * Отдельный компонент, а не часть окна объекта: содержимое окна появляется в
 * портале позже самого окна, и наблюдатель за прокруткой, заведённый в окне,
 * не находил ленту, если её данные уже лежали в кэше.
 */
export default function PropertyHistory({ projectId, buildingId, propertyId }: PropertyHistoryProps) {
  const { t, i18n } = useTranslation();
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const sentinelRef = useRef<HTMLDivElement | null>(null);

  const {
    data, error, isPending, hasNextPage, isFetchingNextPage, isFetchNextPageError, fetchNextPage,
  } = useInfiniteQuery({
    queryKey: ['propertyLogs', projectId, buildingId, propertyId],
    queryFn: ({ pageParam }) => getPropertyLogs({ projectId, buildingId, propertyId, cursor: pageParam }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.nextCursor,
    // Бронь, сделка и резерв пишут в историю с других экранов — при каждом
    // открытии карточки спрашиваем сервер, а не ждём общие полминуты
    staleTime: 0,
  });
  const entries = data?.pages.flatMap((page) => page.results) ?? [];

  // После неудачной загрузки сами не повторяем: конец ленты остаётся на виду,
  // и запросы пошли бы по кругу. Повтор — кнопкой
  const canAutoLoad = hasNextPage && !isFetchingNextPage && !isFetchNextPageError;
  useEffect(() => {
    const sentinel = sentinelRef.current;
    if (!sentinel || !canAutoLoad) return;
    const observer = new IntersectionObserver((records) => {
      if (records.some((record) => record.isIntersecting)) fetchNextPage();
    }, { root: scrollRef.current, rootMargin: '80px' });
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [canAutoLoad, fetchNextPage, entries.length]);

  if (isPending) return <CircularProgress size={20} />;
  if (!data) return <Alert severity="error">{extractApiError(error, t('errors.load_error'))}</Alert>;
  if (entries.length === 0) {
    return <Typography variant="body2" color="text.secondary">{t('pages.properties.events_empty')}</Typography>;
  }

  return (
    <Stack ref={scrollRef} spacing={1} sx={{ maxHeight: 320, overflowY: 'auto' }}>
      {entries.map((entry) => (
        <Box key={entry.id}>
          <Typography variant="caption" color="text.secondary">
            {formatDateTime(entry.created_at, i18n.language)} · {entry.user || t('common.system')}
          </Typography>
          <Typography variant="body2" sx={{ overflowWrap: 'anywhere' }}>{entry.action}</Typography>
        </Box>
      ))}
      {hasNextPage && (
        <Box ref={sentinelRef} sx={{ py: 1, textAlign: 'center' }}>
          {isFetchingNextPage
            ? <CircularProgress size={20} />
            : <Button size="small" onClick={() => fetchNextPage()}>{t('pages.properties.events_more')}</Button>}
        </Box>
      )}
    </Stack>
  );
}
