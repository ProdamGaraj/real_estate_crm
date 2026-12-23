// Экран на случай сбоя. Без него React Router показывал сотруднику служебную
// страницу для разработчика — без единой кнопки.
//
// Частые причины: браузерный переводчик подменил текст на странице, и React
// не нашёл свои узлы; вкладка открыта до обновления CRM, и файла раздела на
// сервере уже нет. В обоих случаях помогает обновление страницы.

import { useEffect } from 'react';
import { Box, Button, Stack, Typography } from '@mui/material';
import { useTranslation } from 'react-i18next';
import { useRouteError } from 'react-router-dom';

export default function ErrorPage() {
  const { t } = useTranslation();
  const error = useRouteError();
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <Box role="alert" sx={{ maxWidth: 560, mx: 'auto', px: 2, py: { xs: 6, md: 10 } }}>
      <Typography variant="h5" component="h1" gutterBottom>{t('error_page.title')}</Typography>
      <Typography color="text.secondary" sx={{ mb: 3 }}>{t('error_page.text')}</Typography>
      <Stack direction="row" useFlexGap spacing={1.5} sx={{ flexWrap: 'wrap', mb: 3 }}>
        <Button variant="contained" onClick={() => window.location.reload()}>{t('error_page.reload')}</Button>
        <Button onClick={() => window.location.assign('/')}>{t('error_page.home')}</Button>
      </Stack>
      <Typography variant="caption" color="text.secondary" sx={{ overflowWrap: 'anywhere' }}>
        {t('error_page.details')}: {error instanceof Error ? error.message : String(error)}
      </Typography>
    </Box>
  );
}
