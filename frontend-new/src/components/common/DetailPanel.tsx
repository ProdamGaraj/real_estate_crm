// src/components/common/DetailPanel.tsx
//
// Карточка поверх списка — панелью справа.
//
// Раньше каждая карточка была отдельной страницей: открыли заявку — потеряли
// список, его фильтры и место прокрутки. Теперь карточка — дочерний маршрут
// раздела (/applications/:id внутри /applications): раздел со списком
// остаётся на месте, а карточка выезжает справа на большую часть экрана.
//
// * Адрес у карточки свой, поэтому ссылки из уведомлений и от коллег
//   открывают ту же панель поверх нужного списка, а кнопка «Назад»
//   браузера её закрывает.
// * Панель не модальная: список слева остаётся живым, щелчок по другой
//   строке открывает другую карточку в той же панели.
// * Закрыть — крестик или Esc; «Развернуть» — на весь экран.

import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Box, Drawer, IconButton, Tooltip } from '@mui/material';
import CloseIcon from '@mui/icons-material/Close';
import OpenInFullIcon from '@mui/icons-material/OpenInFull';
import CloseFullscreenIcon from '@mui/icons-material/CloseFullscreen';
import { useTranslation } from 'react-i18next';
import { useIsMobile } from '../../hooks/useMobile';
import { PanelContext } from '../../hooks/usePanel';

interface DetailPanelProps {
  open: boolean;
  onClose: () => void;
  /** Ширина панели: обычная (~64 %) или широкая — для сделки */
  size?: 'default' | 'wide';
  children: ReactNode;
}

const WIDTH = { default: '64vw', wide: '86vw' } as const;
// Высота шапки приложения: панель начинается под ней, шапка остаётся видна
const TOP_OFFSET = { xs: 56, sm: 64 };

export default function DetailPanel({ open, onClose, size = 'default', children }: DetailPanelProps) {
  const { t } = useTranslation();
  const isMobile = useIsMobile();
  const [expanded, setExpanded] = useState(false);

  const close = useCallback(() => {
    setExpanded(false);
    onClose();
  }, [onClose]);

  // Esc закрывает панель. Если поверх открыто окно (диалог, меню), Esc
  // достаётся ему: MUI закрывает его сам и останавливает событие
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      if (document.querySelector('.MuiModal-root:not(.MuiDrawer-root)')) return;
      close();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, close]);

  const width = isMobile || expanded ? '100vw' : WIDTH[size];

  return (
    <Drawer
      anchor="right"
      variant="persistent"
      open={open}
      sx={{
        '& .MuiDrawer-paper': {
          top: TOP_OFFSET,
          height: { xs: 'calc(100% - 56px)', sm: 'calc(100% - 64px)' },
          width,
          maxWidth: '100vw',
          boxShadow: (theme) => theme.shadows[16],
          borderLeft: 1,
          borderColor: 'divider',
          bgcolor: 'background.default',
          transition: (theme) => theme.transitions.create('width'),
          // Над нижним меню на телефоне
          zIndex: (theme) => theme.zIndex.drawer + 2,
        },
      }}
    >
      {/* Крестик и «Развернуть» — в левом верхнем углу, у края, от которого
          панель выезжает: рука не тянется через весь экран */}
      <Box
        sx={{
          position: 'sticky', top: 0, zIndex: 2,
          display: 'flex', justifyContent: 'flex-start', alignItems: 'center', gap: 0.5,
          px: 1, py: 0.5, bgcolor: 'background.paper', borderBottom: 1, borderColor: 'divider',
        }}
      >
        <Tooltip title={t('panel.close')}>
          <IconButton size="small" onClick={close} aria-label={t('panel.close')}>
            <CloseIcon fontSize="small" />
          </IconButton>
        </Tooltip>
        {!isMobile && (
          <Tooltip title={expanded ? t('panel.collapse') : t('panel.expand')}>
            <IconButton size="small" onClick={() => setExpanded((value) => !value)} aria-label={t('panel.expand')}>
              {expanded ? <CloseFullscreenIcon fontSize="small" /> : <OpenInFullIcon fontSize="small" />}
            </IconButton>
          </Tooltip>
        )}
      </Box>
      <Box sx={{ flex: 1, overflow: 'auto', p: { xs: 1.5, sm: 2.5 } }}>
        <PanelContext.Provider value={{ inPanel: true, expanded, close }}>
          {open && children}
        </PanelContext.Provider>
      </Box>
    </Drawer>
  );
}
