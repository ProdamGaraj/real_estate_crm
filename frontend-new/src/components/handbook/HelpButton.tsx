// «?» в шапке: открывает рядом со страницей главу учебника о ней.

import { IconButton, Tooltip } from '@mui/material';
import HelpOutlineIcon from '@mui/icons-material/HelpOutline';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router-dom';

import { useHandbookStore } from '../../store/handbookStore';
import { chaptersFor } from './chapters';
import { useHandbookChoice, useHandbookIndex } from './useHandbook';

export default function HelpButton() {
  const { t } = useTranslation();
  const { pathname, search } = useLocation();
  const { open, openPanel, closePanel } = useHandbookStore();
  const { tutorial, language } = useHandbookChoice();
  const { data } = useHandbookIndex();

  // В самом учебнике подсказывать нечего. До загрузки оглавления кнопка
  // открыла бы пустую панель: ещё неизвестно, кто вошёл и какой учебник его
  if (!data || pathname.startsWith('/handbook')) return null;
  const show = () => {
    const chapters = data.tutorials.find((row) => row.id === tutorial)?.languages[language] ?? [];
    openPanel(chaptersFor(chapters, pathname, search)[0]?.id ?? null);
  };
  return (
    <Tooltip title={t('handbook.help')}>
      <IconButton color={open ? 'primary' : 'inherit'} aria-label={t('handbook.help')} aria-pressed={open}
        onClick={open ? closePanel : show}>
        <HelpOutlineIcon />
      </IconButton>
    </Tooltip>
  );
}
