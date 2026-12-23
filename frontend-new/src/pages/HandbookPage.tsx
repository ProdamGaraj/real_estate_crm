// real_estate_crm/frontend-new/src/pages/HandbookPage.tsx
//
// «Учебник»: учебники по ролям — всем, документы (ГОСТ, техническая
// документация) — по праву «Документация». Что открыто, хранится в адресе:
// на главу можно дать ссылку.

import { useMemo, useState } from 'react';
import {
  Alert, Box, Button, Card, CardActionArea, CardContent, Chip, CircularProgress, InputAdornment, LinearProgress, List,
  ListItemButton, ListItemText, MenuItem, Paper, Stack, Tab, Tabs, TextField, ToggleButton, ToggleButtonGroup, Typography,
} from '@mui/material';
import CheckCircleIcon from '@mui/icons-material/CheckCircle';
import DownloadIcon from '@mui/icons-material/Download';
import SearchIcon from '@mui/icons-material/Search';
import VerticalSplitIcon from '@mui/icons-material/VerticalSplit';
import { useTranslation } from 'react-i18next';
import { useNavigate, useSearchParams } from 'react-router-dom';

import { downloadTutorial } from '../api/handbook';
import type { HandbookLanguage, TutorialInfo } from '../api/handbook';
import ChapterView from '../components/handbook/ChapterView';
import DocumentsView from '../components/handbook/DocumentsView';
import { routeTarget } from '../components/handbook/locate';
import TutorialSearch from '../components/handbook/TutorialSearch';
import { useHandbookChoice, useHandbookIndex, useTutorial } from '../components/handbook/useHandbook';
import { useDebouncedValue } from '../hooks/useDebounce';
import { useIsMobile, useIsTablet } from '../hooks/useMobile';
import { useHandbookStore } from '../store/handbookStore';

function useTutorialProgress() {
  const done = useHandbookStore((state) => state.done);
  return (tutorial: TutorialInfo, language: HandbookLanguage) => {
    const chapters = tutorial.languages[language] ?? [];
    return { read: chapters.filter((row) => done[`${tutorial.id}:${row.id}`]).length, total: chapters.length };
  };
}

function TutorialReader({ info, language, chapterId, onChapter }: {
  info: TutorialInfo; language: HandbookLanguage; chapterId: string | null; onChapter: (id: string) => void;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const isTablet = useIsTablet();
  const { user } = useHandbookChoice();
  const { done, openPanel, setMessage } = useHandbookStore();
  const { data: chapters, isError, refetch } = useTutorial(info.id, language);

  if (isError) {
    return (
      <Alert severity="error" action={<Button size="small" onClick={() => refetch()}>{t('handbook.retry')}</Button>}>
        {t('handbook.load_error')}
      </Alert>
    );
  }
  if (!chapters) return <CircularProgress />;
  if (chapters.length === 0) return <Alert severity="info">{t('handbook.nothing_found')}</Alert>;
  const current = chapters.find((row) => row.id === chapterId) ?? chapters[0];
  const target = routeTarget(info.languages[language]?.find((row) => row.id === current.id)?.routes ?? [], user);
  const isDone = (id: string) => Boolean(done[`${info.id}:${id}`]);

  return (
    <Box sx={{ display: 'flex', flexDirection: { xs: 'column', md: 'row' }, gap: 2, alignItems: { md: 'flex-start' } }}>
      {isTablet ? (
        <TextField select size="small" fullWidth label={t('handbook.contents')} value={current.id}
          onChange={(event) => onChapter(event.target.value)}>
          {chapters.map((row) => (
            <MenuItem key={row.id} value={row.id}>{`${row.number}. ${row.title}${isDone(row.id) ? ' ✓' : ''}`}</MenuItem>
          ))}
        </TextField>
      ) : (
        <Paper variant="outlined" sx={{ width: 280, flexShrink: 0, position: 'sticky', top: 0 }}>
          <List dense>
            {chapters.map((row) => (
              <ListItemButton key={row.id} selected={row.id === current.id} onClick={() => onChapter(row.id)}>
                <ListItemText primary={`${row.number}. ${row.title}`} />
                {isDone(row.id) && <CheckCircleIcon color="success" fontSize="small" />}
              </ListItemButton>
            ))}
          </List>
        </Paper>
      )}
      <Paper variant="outlined" sx={{ p: { xs: 2, md: 3 }, flex: 1, minWidth: 0 }}>
        <Stack direction="row" useFlexGap spacing={1} sx={{ flexWrap: 'wrap', mb: 2 }}>
          {target && (
            <Button size="small" variant="contained" startIcon={<VerticalSplitIcon />}
              onClick={() => { openPanel(current.id); navigate(target); }}>
              {t('handbook.beside')}
            </Button>
          )}
          <Button size="small" startIcon={<DownloadIcon />}
            onClick={() => downloadTutorial(info.id, language, t(`handbook.tutorials.${info.id}.title`))
              .catch(() => setMessage(t('handbook.load_error')))}>
            {t('handbook.download_tutorial')}
          </Button>
        </Stack>
        <ChapterView key={`${info.id}:${language}:${current.id}`} tutorial={info.id} language={language} chapters={chapters}
          chapterId={current.id} onChapter={onChapter} />
      </Paper>
    </Box>
  );
}

export default function HandbookPage() {
  const { t, i18n } = useTranslation();
  const isMobile = useIsMobile();
  const [params, setParams] = useSearchParams();
  const { data, isError, refetch } = useHandbookIndex();
  const { suggested, language } = useHandbookChoice();
  const { setTutorial, setLanguage } = useHandbookStore();
  const progress = useTutorialProgress();
  const [query, setQuery] = useState('');
  const text = useDebouncedValue(query, 300).trim();

  const tutorials = useMemo(() => [...(data?.tutorials ?? [])]
    .sort((a, b) => Number(b.id === suggested) - Number(a.id === suggested)), [data, suggested]);
  const order = useMemo(() => tutorials.map((row) => row.id), [tutorials]);
  const documentsOpen = params.get('tab') === 'documents' && Boolean(data?.can_view_documents);
  const opened = tutorials.find((row) => row.id === params.get('tutorial'));

  const open = (tutorial: string, chapter = 'c1') => {
    setQuery('');
    setTutorial(tutorial);
    setParams({ tutorial, chapter });
    // Новая глава читается сначала: прокручивается не окно, а область страницы
    document.querySelector('main')?.scrollTo({ top: 0 });
  };

  if (isError) {
    return (
      <Alert severity="error" action={<Button size="small" onClick={() => refetch()}>{t('handbook.retry')}</Button>}>
        {t('handbook.load_error')}
      </Alert>
    );
  }
  return (
    <Box>
      <Typography variant={isMobile ? 'h5' : 'h4'} sx={{ mb: 1 }}>{t('nav.handbook')}</Typography>
      {data?.can_view_documents && (
        <Tabs value={documentsOpen ? 'documents' : 'tutorials'} sx={{ mb: 2, borderBottom: 1, borderColor: 'divider' }}
          onChange={(_event, value) => setParams(value === 'documents' ? { tab: 'documents' } : {})}>
          <Tab value="tutorials" label={t('handbook.tab_tutorials')} />
          <Tab value="documents" label={t('handbook.tab_documents')} />
        </Tabs>
      )}
      {!data && <CircularProgress />}
      {data && documentsOpen && (
        <DocumentsView documents={data.documents} selected={params.get('document')}
          onSelect={(document) => setParams({ tab: 'documents', document })} />
      )}
      {data && !documentsOpen && (
        <>
          <Stack direction="row" useFlexGap spacing={1.5} sx={{ flexWrap: 'wrap', alignItems: 'center', mb: 2 }}>
            <TextField size="small" type="search" value={query} onChange={(event) => setQuery(event.target.value)}
              placeholder={t('handbook.search')} sx={{ flex: '1 1 260px', maxWidth: 480 }}
              slotProps={{
                htmlInput: { 'aria-label': t('handbook.search') },
                input: { startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment> },
              }} />
            <ToggleButtonGroup exclusive size="small" value={language} aria-label={t('handbook.language')}
              onChange={(_event, value: HandbookLanguage | null) => { if (value) setLanguage(value); }}>
              <ToggleButton value="ru">Русский</ToggleButton>
              <ToggleButton value="uz">O&apos;zbekcha</ToggleButton>
            </ToggleButtonGroup>
            {opened && !text && <Button size="small" onClick={() => setParams({})}>{t('handbook.all_tutorials')}</Button>}
          </Stack>
          {i18n.language === 'en' && <Alert severity="info" sx={{ mb: 2 }}>{t('handbook.languages_note')}</Alert>}
          {text ? (
            <TutorialSearch tutorials={order} language={language} text={text} onOpen={open} />
          ) : opened ? (
            <TutorialReader info={opened} language={language} chapterId={params.get('chapter')}
              onChapter={(chapter) => open(opened.id, chapter)} />
          ) : (
            <>
              <Typography color="text.secondary" sx={{ mb: 2, maxWidth: '80ch' }}>{t('handbook.intro')}</Typography>
              <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(270px, 1fr))', gap: 2 }}>
                {tutorials.map((row) => {
                  const { read, total } = progress(row, language);
                  return (
                    <Card key={row.id} variant="outlined" sx={row.id === suggested ? { borderColor: 'primary.main' } : undefined}>
                      <CardActionArea sx={{ height: '100%' }} onClick={() => open(row.id)}>
                        <CardContent sx={{ display: 'flex', flexDirection: 'column', height: '100%', gap: 1 }}>
                          <Stack direction="row" spacing={1} sx={{ alignItems: 'center', justifyContent: 'space-between' }}>
                            <Typography variant="h6">{t(`handbook.tutorials.${row.id}.title`)}</Typography>
                            {row.id === suggested && <Chip size="small" color="primary" label={t('handbook.for_you')} />}
                          </Stack>
                          <Typography variant="body2" color="text.secondary">{t(`handbook.tutorials.${row.id}.about`)}</Typography>
                          <Box sx={{ mt: 'auto', pt: 1 }}>
                            <Typography variant="caption" color="text.secondary">
                              {t('handbook.chapters_progress', { done: read, total })}
                            </Typography>
                            <LinearProgress variant="determinate" color="success" value={total ? (read / total) * 100 : 0} />
                          </Box>
                        </CardContent>
                      </CardActionArea>
                    </Card>
                  );
                })}
              </Box>
            </>
          )}
        </>
      )}
    </Box>
  );
}
