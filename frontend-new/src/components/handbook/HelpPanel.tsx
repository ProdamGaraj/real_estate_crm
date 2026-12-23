// Учебник рядом со страницей. На широком экране панель стоит сбоку и остаётся
// открытой, пока человек ходит по разделам и заполняет окна; на узком —
// выезжает поверх и убирается, когда нужно что-то показать.

import { useRef } from 'react';
import {
  Alert, Box, Button, Chip, Drawer, GlobalStyles, IconButton, LinearProgress, List, ListItemButton, ListItemText,
  MenuItem, Snackbar, Stack, TextField, Toolbar, Tooltip, Typography,
} from '@mui/material';
import CheckCircleIcon from '@mui/icons-material/CheckCircle';
import CloseIcon from '@mui/icons-material/Close';
import ListIcon from '@mui/icons-material/FormatListBulleted';
import OpenInFullIcon from '@mui/icons-material/OpenInFull';
import { useTranslation } from 'react-i18next';
import { useLocation, useNavigate } from 'react-router-dom';

import { useIsDesktop } from '../../hooks/useMobile';
import { useHandbookStore } from '../../store/handbookStore';
import ChapterView from './ChapterView';
import { chaptersFor, plainTitle } from './chapters';
import { useHandbookChoice, useHandbookIndex, useTutorial } from './useHandbook';

const PANEL_WIDTH = 400;

function PanelContent({ onLeave }: { onLeave?: () => void }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { pathname, search } = useLocation();
  const { chapter, setChapter, setTutorial, closePanel, done } = useHandbookStore();
  const { tutorial, language } = useHandbookChoice();
  const { data } = useHandbookIndex();
  const { data: chapters, isLoading, isError, refetch } = useTutorial(tutorial, language);
  const scroller = useRef<HTMLDivElement>(null);

  const read = (id: string | null) => {
    setChapter(id);
    scroller.current?.scrollTo({ top: 0 });
  };
  const infos = data?.tutorials.find((row) => row.id === tutorial)?.languages[language] ?? [];
  const here = chaptersFor(infos, pathname, search);
  const current = chapters?.find((row) => row.id === chapter);
  // О разделе может рассказывать только соседний учебник: «Роли» — администратора
  const elsewhere = here.length > 0 ? [] : (data?.tutorials ?? [])
    .filter((row) => row.id !== tutorial)
    .flatMap((row) => chaptersFor(row.languages[language] ?? [], pathname, search).slice(0, 1).map((info) => ({ row, info })));

  return (
    <Box data-handbook-panel sx={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
      <Stack direction="row" spacing={0.5} sx={{ alignItems: 'center', p: 1, pl: 2, borderBottom: 1, borderColor: 'divider' }}>
        <TextField
          select size="small" variant="standard" value={tutorial} sx={{ flex: 1, minWidth: 0 }}
          onChange={(event) => { setTutorial(event.target.value); read(null); }}
          slotProps={{ select: { MenuProps: { sx: { zIndex: 1400 } } }, htmlInput: { 'aria-label': t('handbook.tutorial') } }}
        >
          {(data?.tutorials ?? [{ id: tutorial }]).map((row) => (
            <MenuItem key={row.id} value={row.id}>{t(`handbook.tutorials.${row.id}.title`)}</MenuItem>
          ))}
        </TextField>
        <Tooltip title={t('handbook.contents')}>
          <span>
            <IconButton size="small" aria-label={t('handbook.contents')} disabled={!current} onClick={() => read(null)}>
              <ListIcon fontSize="small" />
            </IconButton>
          </span>
        </Tooltip>
        <Tooltip title={t('handbook.open_full')}>
          <IconButton size="small" aria-label={t('handbook.open_full')} onClick={() => {
            onLeave?.();
            navigate(`/handbook?tutorial=${tutorial}&chapter=${current?.id ?? 'c1'}`);
          }}>
            <OpenInFullIcon fontSize="small" />
          </IconButton>
        </Tooltip>
        <IconButton size="small" aria-label={t('common.close')} onClick={closePanel}><CloseIcon fontSize="small" /></IconButton>
      </Stack>
      {isLoading && <LinearProgress />}
      <Box ref={scroller} sx={{ flex: 1, minHeight: 0, overflow: 'auto', p: 2 }}>
        {isError && (
          <Alert severity="error" action={<Button size="small" onClick={() => refetch()}>{t('handbook.retry')}</Button>}>
            {t('handbook.load_error')}
          </Alert>
        )}
        {/* Главы об открытом разделе: страница сменилась, а читают прежнюю главу */}
        {here.some((row) => row.id !== current?.id) && (
          <Box sx={{ mb: 2 }}>
            <Typography variant="caption" color="text.secondary">{t('handbook.about_page')}</Typography>
            <Stack direction="row" useFlexGap spacing={0.75} sx={{ flexWrap: 'wrap', mt: 0.5 }}>
              {here.map((row) => (
                <Chip key={row.id} size="small" label={plainTitle(row.title)} onClick={() => read(row.id)}
                  color={row.id === current?.id ? 'primary' : 'default'} variant={row.id === current?.id ? 'filled' : 'outlined'} />
              ))}
            </Stack>
          </Box>
        )}
        {!current && elsewhere.length > 0 && (
          <Box sx={{ mb: 2 }}>
            <Typography variant="caption" color="text.secondary">{t('handbook.about_page_elsewhere')}</Typography>
            <Stack direction="row" useFlexGap spacing={0.75} sx={{ flexWrap: 'wrap', mt: 0.5 }}>
              {elsewhere.map(({ row, info }) => (
                <Chip key={row.id} size="small" variant="outlined"
                  label={`${t(`handbook.tutorials.${row.id}.title`)}: ${plainTitle(info.title)}`}
                  onClick={() => { setTutorial(row.id); read(info.id); }} />
              ))}
            </Stack>
          </Box>
        )}
        {chapters && current && (
          <>
            <Alert severity="info" icon={false} sx={{ mb: 2, py: 0, fontSize: '0.8rem' }}>{t('handbook.panel_hint')}</Alert>
            <ChapterView key={`${tutorial}:${language}:${current.id}`} beside onLeave={onLeave} tutorial={tutorial}
              language={language} chapters={chapters} chapterId={current.id} onChapter={read} />
          </>
        )}
        {chapters && !current && (
          <List dense disablePadding>
            {chapters.map((row) => (
              <ListItemButton key={row.id} onClick={() => read(row.id)} sx={{ borderRadius: 1 }}>
                <ListItemText primary={`${row.number}. ${row.title}`} />
                {done[`${tutorial}:${row.id}`] && <CheckCircleIcon color="success" fontSize="small" />}
              </ListItemButton>
            ))}
          </List>
        )}
      </Box>
    </Box>
  );
}

export default function HelpPanel() {
  const { pathname } = useLocation();
  const isDesktop = useIsDesktop();
  const { open, closePanel, message, setMessage } = useHandbookStore();
  const visible = open && !pathname.startsWith('/handbook');

  return (
    <>
      {isDesktop && visible && (
        <>
          {/* Окна и боковые карточки открываются рядом с панелью, а не под ней */}
          <GlobalStyles styles={{
            '.MuiDialog-root': { right: `${PANEL_WIDTH}px !important` },
            '.MuiDrawer-modal .MuiDrawer-paperAnchorRight': { right: `${PANEL_WIDTH}px` },
          }} />
          <Box component="aside" sx={{ width: PANEL_WIDTH, flexShrink: 0, height: '100vh', display: 'flex', flexDirection: 'column' }}>
            <Toolbar />
            <Box sx={{ flex: 1, minHeight: 0, position: 'relative', zIndex: 1350, bgcolor: 'background.paper', borderLeft: 1, borderColor: 'divider' }}>
              <PanelContent />
            </Box>
          </Box>
        </>
      )}
      {!isDesktop && (
        <Drawer anchor="right" open={visible} onClose={closePanel} sx={{ zIndex: 1350 }}
          slotProps={{ paper: { sx: { width: { xs: '100%', sm: PANEL_WIDTH } } } }}>
          <PanelContent onLeave={closePanel} />
        </Drawer>
      )}
      <Snackbar
        open={message !== null} autoHideDuration={6000} message={message}
        onClose={(_event, reason) => { if (reason !== 'clickaway') setMessage(null); }}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      />
    </>
  );
}
