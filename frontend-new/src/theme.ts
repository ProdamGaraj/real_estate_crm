// frontend-new/src/theme.ts

import { createTheme, type PaletteMode } from '@mui/material/styles';
// Ключи MuiPickers* и MuiDataGrid в components темы (MUI X)
import type {} from '@mui/x-date-pickers/themeAugmentation';
import type {} from '@mui/x-data-grid/themeAugmentation';
import { ruRU as pickersRu } from '@mui/x-date-pickers/locales';
import i18n from './i18n';

// Тексты полей дат на языке интерфейса: подписи теперь всегда на рамке, и в
// пустом поле виден образец даты — «ДД.ММ.ГГГГ», а не английский «DD.MM.YYYY».
// Узбекского перевода у MUI X нет — образец и кнопки заданы здесь
const getPickerLocaleText = () => {
  const lang = i18n.language.slice(0, 2);
  if (lang === 'ru') return pickersRu.components.MuiLocalizationProvider.defaultProps.localeText;
  if (lang === 'uz') {
    return {
      fieldDayPlaceholder: () => 'KK',
      fieldMonthPlaceholder: () => 'OO',
      fieldYearPlaceholder: (params: { digitAmount: number }) => 'Y'.repeat(params.digitAmount),
      cancelButtonLabel: 'Bekor qilish',
      clearButtonLabel: 'Tozalash',
      okButtonLabel: 'OK',
      todayButtonLabel: 'Bugun',
    };
  }
  return {};
};

// Function to get pagination labels based on current language
const getPaginationLabels = () => {
  const lang = i18n.language;
  
  if (lang === 'ru') {
    return {
      labelRowsPerPage: 'Строк на странице:',
      labelDisplayedRows: ({ from, to, count }: { from: number; to: number; count: number }) =>
        `${from}–${to} из ${count !== -1 ? count : `более ${to}`}`,
    };
  }
  
  if (lang === 'uz') {
    return {
      labelRowsPerPage: 'Sahifadagi qatorlar:',
      labelDisplayedRows: ({ from, to, count }: { from: number; to: number; count: number }) =>
        `${from}–${to} / ${count !== -1 ? count : `${to} dan ko'p`}`,
    };
  }
  
  return {
    labelRowsPerPage: 'Rows per page:',
    labelDisplayedRows: ({ from, to, count }: { from: number; to: number; count: number }) =>
      `${from}–${to} of ${count !== -1 ? count : `more than ${to}`}`,
  };
};

// Палитра для светлой темы
const lightPalette = {
  primary: {
    main: '#D4A017', // Элегантный золотой/янтарный
    light: '#E5B840',
    dark: '#B38810',
    contrastText: '#ffffff',
  },
  secondary: {
    main: '#2c3e50', // Глубокий серо-синий
    light: '#3d5166',
    dark: '#1a252f',
    contrastText: '#ffffff',
  },
  background: {
    default: '#f5f5f5',
    paper: '#ffffff',
  },
  text: {
    primary: '#212121',
    secondary: '#757575',
  },
  divider: 'rgba(0, 0, 0, 0.12)',
};

// Палитра для тёмной темы
const darkPalette = {
  primary: {
    main: '#E5B840', // Чуть светлее золотой для тёмной темы
    light: '#F0CA60',
    dark: '#D4A017',
    contrastText: '#000000',
  },
  secondary: {
    main: '#5d7d9a', // Светлее серо-синий для тёмной темы
    light: '#7a98b3',
    dark: '#3d5166',
    contrastText: '#ffffff',
  },
  background: {
    default: '#121212',
    paper: '#1b1b1b',
  },
  text: {
    primary: 'rgba(255, 255, 255, 0.95)',
    secondary: 'rgba(255, 255, 255, 0.7)',
  },
  divider: 'rgba(255, 255, 255, 0.12)',
};

// Создаем кастомную тему с поддержкой светлого/темного режима
export const createAppTheme = (mode: PaletteMode = 'light') => {
  const paginationLabels = getPaginationLabels();
  const isDark = mode === 'dark';
  const palette = isDark ? darkPalette : lightPalette;
  
  return createTheme({
    palette: {
      mode,
      ...palette,
      // Дополнительные цвета состояний
      success: {
        main: '#4caf50',
        light: isDark ? '#6fbf73' : '#81c784',
        dark: '#388e3c',
      },
      error: {
        main: '#f44336',
        light: isDark ? '#f6685e' : '#e57373',
        dark: '#d32f2f',
      },
      warning: {
        main: '#ff9800',
        light: isDark ? '#ffac33' : '#ffb74d',
        dark: '#f57c00',
      },
      info: {
        main: '#2196f3',
        light: isDark ? '#4dabf5' : '#64b5f6',
        dark: '#1976d2',
      },
    },
    // Скругления крупнее, кнопки компактнее, заголовки плотнее —
    // «освежённый» вид 19.12.2026
    shape: { borderRadius: 10 },
    typography: {
      fontFamily: '"Inter", sans-serif',
      h4: {
        fontWeight: 700,
        fontSize: '1.6rem',
        letterSpacing: '-0.02em',
      },
      h5: {
        fontWeight: 700,
        letterSpacing: '-0.01em',
      },
      h6: {
        fontWeight: 600,
      },
      overline: {
        fontWeight: 700,
        letterSpacing: '0.12em',
      },
    },
    components: {
      // Глобальные стили для CssBaseline
      MuiCssBaseline: {
        styleOverrides: {
          body: {
            scrollbarColor: isDark ? '#6b6b6b #2b2b2b' : '#c1c1c1 #f5f5f5',
            '&::-webkit-scrollbar, & *::-webkit-scrollbar': {
              width: 8,
              height: 8,
            },
            '&::-webkit-scrollbar-thumb, & *::-webkit-scrollbar-thumb': {
              borderRadius: 8,
              backgroundColor: isDark ? '#6b6b6b' : '#c1c1c1',
              border: '2px solid transparent',
            },
            '&::-webkit-scrollbar-track, & *::-webkit-scrollbar-track': {
              borderRadius: 8,
              backgroundColor: isDark ? '#2b2b2b' : '#f5f5f5',
            },
          },
        },
      },
      // Стилизуем все карточки и панели в приложении
      MuiPaper: {
        styleOverrides: {
          root: {
            borderRadius: 14,
            backgroundImage: 'none', // Убираем градиент в тёмной теме
          },
          // Карточки — тонкая рамка и лёгкая тень вместо тяжёлой тени
          elevation1: {
            boxShadow: isDark ? 'none' : '0 1px 3px rgba(0, 0, 0, 0.06)',
            border: `1px solid ${isDark ? 'rgba(255, 255, 255, 0.08)' : 'rgba(0, 0, 0, 0.08)'}`,
          },
          outlined: {
            borderColor: isDark ? 'rgba(255, 255, 255, 0.1)' : 'rgba(0, 0, 0, 0.1)',
          },
        },
      },
      MuiCard: {
        styleOverrides: {
          root: {
            borderRadius: 12,
            boxShadow: isDark ? 'none' : '0 1px 3px rgba(0, 0, 0, 0.08)',
            border: `1px solid ${isDark ? 'rgba(255, 255, 255, 0.08)' : 'rgba(0, 0, 0, 0.08)'}`,
            backgroundImage: 'none',
          },
        },
      },
      // Кнопки компактные и округлые: крупные кнопки занимали полэкрана
      // в карточках и в панели справа
      MuiButton: {
        defaultProps: {
          size: 'small',
          disableElevation: true,
        },
        styleOverrides: {
          root: {
            borderRadius: 999,
            textTransform: 'none',
            fontWeight: 600,
            whiteSpace: 'nowrap',
          },
          sizeSmall: {
            padding: '4px 14px',
          },
          sizeMedium: {
            padding: '6px 18px',
          },
        },
      },
      MuiToggleButton: {
        styleOverrides: {
          root: {
            textTransform: 'none',
            fontWeight: 600,
          },
        },
      },
      // Вкладки ниже и прокручиваются, если не помещаются (панель справа уже страницы)
      MuiTabs: {
        defaultProps: {
          variant: 'scrollable',
          scrollButtons: 'auto',
          allowScrollButtonsMobile: true,
        },
        styleOverrides: {
          root: {
            minHeight: 42,
          },
        },
      },
      // Стили для AppBar
      MuiAppBar: {
        styleOverrides: {
          root: {
            backgroundImage: 'none',
          },
        },
      },
      // Стили для Drawer (Sidebar)
      MuiDrawer: {
        styleOverrides: {
          paper: {
            backgroundColor: isDark ? '#1a1a1a' : '#ffffff',
            backgroundImage: 'none',
            borderRight: isDark ? '1px solid rgba(255, 255, 255, 0.12)' : '1px solid rgba(0, 0, 0, 0.12)',
          },
        },
      },
      // Стили для ListItem в Drawer
      MuiListItemButton: {
        styleOverrides: {
          root: {
            '&:hover': {
              backgroundColor: isDark ? 'rgba(255, 255, 255, 0.08)' : 'rgba(0, 0, 0, 0.04)',
            },
            '&.Mui-selected': {
              backgroundColor: isDark ? 'rgba(229, 184, 64, 0.16)' : 'rgba(212, 160, 23, 0.12)',
              '&:hover': {
                backgroundColor: isDark ? 'rgba(229, 184, 64, 0.24)' : 'rgba(212, 160, 23, 0.18)',
              },
            },
          },
        },
      },
      MuiListItemIcon: {
        styleOverrides: {
          root: {
            color: isDark ? 'rgba(255, 255, 255, 0.7)' : 'rgba(0, 0, 0, 0.54)',
            minWidth: 40,
          },
        },
      },
      MuiListItemText: {
        styleOverrides: {
          primary: {
            color: isDark ? 'rgba(255, 255, 255, 0.87)' : 'rgba(0, 0, 0, 0.87)',
          },
        },
      },
      // Стили для TextField
      MuiTextField: {
        styleOverrides: {
          root: {
            '& .MuiOutlinedInput-root': {
              borderRadius: 8,
            },
          },
        },
      },
      // Подпись поля — всегда мелко на верхней рамке, а не внутри поля.
      // Внутри поля подпись делит место с иконкой календаря или стрелкой
      // списка и в узком поле обрезалась («Окончание брони п…», «С…» вместо
      // «Статус»); на рамке она в полтора раза мельче и помещается. Рамка
      // при этом всегда с вырезом под подпись (notched)
      MuiInputLabel: {
        defaultProps: {
          shrink: true,
        },
      },
      MuiOutlinedInput: {
        defaultProps: {
          notched: true,
        },
        styleOverrides: {
          root: {
            borderRadius: 8,
          },
        },
      },
      // То же для полей дат (MUI X): у них своя рамка
      MuiPickersOutlinedInput: {
        defaultProps: {
          notched: true,
        },
      },
      MuiLocalizationProvider: {
        defaultProps: {
          localeText: getPickerLocaleText(),
        },
      },
      // Стили для Select. displayEmpty: пустой список показывает свой пункт
      // с пустым значением («Все», «Не важно»), а не пустую рамку — подпись
      // теперь на рамке, и без этого поле выглядело незаполненным
      MuiSelect: {
        defaultProps: {
          displayEmpty: true,
        },
        styleOverrides: {
          root: {
            borderRadius: 8,
          },
        },
      },
      // Стили для MUI X DataGrid
      MuiDataGrid: {
        styleOverrides: {
          root: {
            borderColor: isDark ? 'rgba(255, 255, 255, 0.12)' : 'rgba(224, 224, 224, 1)',
            backgroundColor: isDark ? '#1e1e1e' : '#ffffff',
          },
          columnHeaders: {
            backgroundColor: isDark ? '#252525' : '#fafafa',
            borderBottomColor: isDark ? 'rgba(255, 255, 255, 0.12)' : 'rgba(224, 224, 224, 1)',
          },
          columnHeader: {
            '&:focus, &:focus-within': {
              outline: 'none',
            },
          },
          columnHeaderTitle: {
            fontWeight: 600,
          },
          cell: {
            borderBottomColor: isDark ? 'rgba(255, 255, 255, 0.12)' : 'rgba(224, 224, 224, 1)',
            '&:focus, &:focus-within': {
              outline: 'none',
            },
          },
          row: {
            '&:hover': {
              backgroundColor: isDark ? 'rgba(255, 255, 255, 0.04)' : 'rgba(0, 0, 0, 0.04)',
            },
            '&.Mui-selected': {
              backgroundColor: isDark ? 'rgba(229, 184, 64, 0.16)' : 'rgba(212, 160, 23, 0.08)',
              '&:hover': {
                backgroundColor: isDark ? 'rgba(229, 184, 64, 0.24)' : 'rgba(212, 160, 23, 0.12)',
              },
            },
          },
          footerContainer: {
            borderTopColor: isDark ? 'rgba(255, 255, 255, 0.12)' : 'rgba(224, 224, 224, 1)',
          },
          overlay: {
            backgroundColor: isDark ? 'rgba(18, 18, 18, 0.7)' : 'rgba(255, 255, 255, 0.7)',
          },
        },
      },
      // Стили для таблиц
      MuiTableCell: {
        styleOverrides: {
          root: {
            borderBottomColor: isDark ? 'rgba(255, 255, 255, 0.12)' : 'rgba(224, 224, 224, 1)',
          },
          head: {
            fontWeight: 600,
            backgroundColor: isDark ? '#252525' : '#fafafa',
          },
        },
      },
      MuiTableRow: {
        styleOverrides: {
          root: {
            '&:hover': {
              backgroundColor: isDark ? 'rgba(255, 255, 255, 0.04)' : 'rgba(0, 0, 0, 0.04)',
            },
          },
        },
      },
      // Стили для диалогов
      MuiDialog: {
        styleOverrides: {
          paper: {
            borderRadius: 16,
            backgroundImage: 'none',
          },
        },
      },
      // Стили для меню
      MuiMenu: {
        styleOverrides: {
          paper: {
            borderRadius: 8,
            backgroundImage: 'none',
          },
        },
      },
      // Стили для Chip
      MuiChip: {
        styleOverrides: {
          root: {
            borderRadius: 999,
            fontWeight: 600,
          },
        },
      },
      // Стили для Tab
      MuiTab: {
        styleOverrides: {
          root: {
            textTransform: 'none',
            fontWeight: 600,
            minHeight: 42,
            padding: '8px 14px',
            fontSize: '0.875rem',
          },
        },
      },
      // Стили для Tooltip
      MuiTooltip: {
        styleOverrides: {
          tooltip: {
            backgroundColor: isDark ? '#424242' : '#616161',
            borderRadius: 4,
          },
        },
      },
      // Локализация пагинации таблиц
      MuiTablePagination: {
        defaultProps: {
          labelRowsPerPage: paginationLabels.labelRowsPerPage,
          labelDisplayedRows: paginationLabels.labelDisplayedRows,
        },
      },
      // Стили для Accordion
      MuiAccordion: {
        styleOverrides: {
          root: {
            borderRadius: 8,
            '&:before': {
              display: 'none',
            },
            backgroundImage: 'none',
          },
        },
      },
      // Стили для Alert
      MuiAlert: {
        styleOverrides: {
          root: {
            borderRadius: 8,
          },
        },
      },
    },
  });
};

// Экспортируем тему для обратной совместимости (светлая по умолчанию)
export const theme = createAppTheme('light');