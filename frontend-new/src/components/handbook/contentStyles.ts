// Оформление текста учебника внутри CRM. Разметка та же, что у инструкций для
// печати (docs/_src/head.html), а цвета и шрифт — из темы приложения.

import { alpha } from '@mui/material/styles';
import type { Theme } from '@mui/material/styles';
import type { SystemStyleObject } from '@mui/system';

export function contentStyles(theme: Theme): SystemStyleObject<Theme> {
  const { palette } = theme;
  const soft = palette.action.hover;
  const tint = (color: string) => alpha(color, palette.mode === 'dark' ? 0.18 : 0.1);
  const callout = (color: string) => ({ borderColor: color, backgroundColor: tint(color), '& > b:first-of-type': { color } });
  const chip = (color: string) => ({ color, backgroundColor: tint(color) });
  const cell = (color: string) => ({ backgroundColor: tint(color), boxShadow: `inset 0 0 0 1px ${color}` });
  const purple = palette.mode === 'dark' ? '#a88fd8' : '#65499b';
  const amber = palette.warning.main;

  return {
    fontSize: '0.95rem', lineHeight: 1.6, overflowWrap: 'break-word',
    '& p': { margin: '0 0 12px', maxWidth: '72ch' },
    '& .lede': { color: 'text.secondary', marginBottom: '20px' },
    '& h1': { fontSize: '1.5rem', lineHeight: 1.3, margin: '0 0 12px' },
    '& h2': { fontSize: '1.25rem', lineHeight: 1.3, margin: '32px 0 10px' },
    '& h3': { fontSize: '1.1rem', lineHeight: 1.35, margin: '26px 0 8px' },
    '& h4': { fontSize: '1.02rem', lineHeight: 1.35, margin: '26px 0 8px' },
    '& h5, & h6': { fontSize: '0.9rem', margin: '18px 0 6px' },
    '& ul, & ol': { maxWidth: '72ch' },
    '& li': { margin: '4px 0' },
    '& a': { color: 'primary.main' },
    '& code': { fontFamily: 'monospace', fontSize: '0.88em', backgroundColor: soft, borderRadius: '4px', padding: '1px 5px' },
    '& pre': { backgroundColor: soft, borderRadius: '8px', padding: '12px 14px', overflowX: 'auto', fontSize: '0.85rem' },
    '& pre code': { backgroundColor: 'transparent', padding: 0 },

    '& .ui': {
      fontWeight: 500, fontSize: '0.88em', backgroundColor: soft, border: '1px solid', borderColor: 'divider',
      borderRadius: '5px', padding: '1px 6px',
    },
    '& .ui[role=button]': { cursor: 'help', '&:hover, &:focus-visible': { borderColor: amber, backgroundColor: tint(amber) } },
    '& .path': {
      fontWeight: 600, fontSize: '0.92em', color: 'primary.main', cursor: 'pointer',
      textDecoration: 'underline', textUnderlineOffset: '3px', textDecorationThickness: '1px',
      '&:hover': { textDecorationThickness: '2px' },
      '& i': { fontStyle: 'normal', opacity: 0.5, padding: '0 3px' },
    },
    '& [role=button]:focus-visible': { outline: '2px solid', outlineColor: 'primary.main', outlineOffset: '2px' },

    '& ol.steps': { listStyle: 'none', margin: '14px 0 20px', padding: 0, display: 'flex', flexDirection: 'column', gap: '10px' },
    '& ol.steps > li': { position: 'relative', margin: 0, paddingLeft: '40px', minHeight: '28px' },
    '& ol.steps > li > p': { margin: '0 0 6px' },
    '& ol.steps ul': { margin: '6px 0 0', paddingLeft: '18px' },
    '& .tick': {
      position: 'absolute', left: 0, top: 0, width: 26, height: 26, borderRadius: '50%', boxSizing: 'border-box',
      display: 'grid', placeItems: 'center', cursor: 'pointer', userSelect: 'none',
      fontSize: '0.78rem', fontWeight: 700, border: '2px solid', borderColor: 'primary.main', color: 'primary.main',
      '&:hover': { backgroundColor: tint(palette.primary.main) },
    },
    '& .tick.on': { borderColor: 'success.main', backgroundColor: 'success.main', color: 'success.contrastText', fontSize: 0,
      '&::after': { content: '"✓"', fontSize: '0.9rem' } },
    '& li:has(> .tick.on)': { color: 'text.secondary' },

    '& .note, & .warn, & .tip': {
      borderLeft: '3px solid', padding: '10px 14px', margin: '16px 0', borderRadius: '0 6px 6px 0', fontSize: '0.92rem',
      '& > :last-child': { marginBottom: 0 },
    },
    '& .note': callout(palette.info.main),
    '& .warn': callout(palette.error.main),
    '& .tip': callout(palette.success.main),

    '& .scroll': { overflowX: 'auto', margin: '14px 0 20px', border: '1px solid', borderColor: 'divider', borderRadius: '8px' },
    '& table': { borderCollapse: 'collapse', width: '100%', fontSize: '0.88rem' },
    '& th, & td': { textAlign: 'left', padding: '8px 12px', borderBottom: '1px solid', borderColor: 'divider', verticalAlign: 'top' },
    '& thead th': { fontWeight: 600, color: 'text.secondary', backgroundColor: soft },
    '& tbody tr:last-child td': { borderBottom: 0 },

    '& .chip': {
      display: 'inline-flex', alignItems: 'center', gap: '6px', fontWeight: 500, fontSize: '0.8rem', lineHeight: 1.2,
      padding: '4px 9px', borderRadius: '20px', whiteSpace: 'nowrap',
      '&::before': { content: '""', width: 8, height: 8, borderRadius: '50%', backgroundColor: 'currentColor' },
    },
    '& .chip.g': chip(palette.success.main), '& .chip.b': chip(palette.info.main), '& .chip.y': chip(amber),
    '& .chip.p': chip(purple), '& .chip.r': chip(palette.error.main),
    '& .chip.n': { color: 'text.secondary', backgroundColor: soft },

    '& .flow': {
      display: 'flex', flexWrap: 'wrap', alignItems: 'stretch', gap: '8px', margin: '16px 0 20px', padding: '12px',
      backgroundColor: soft, borderRadius: '8px',
    },
    '& .flow .st': {
      flex: '1 1 118px', minWidth: 0, backgroundColor: 'background.paper', border: '1px solid', borderColor: 'divider',
      borderRadius: '6px', padding: '8px 10px',
    },
    '& .flow .st b': { display: 'block', fontSize: '0.9rem' },
    '& .flow .st span': { display: 'block', fontSize: '0.8rem', color: 'text.secondary', marginTop: '2px' },
    '& .flow .ar': { alignSelf: 'center', color: 'text.secondary' },

    '& .board': { display: 'inline-grid', gridTemplateColumns: 'repeat(6, 28px)', gap: '3px', margin: '8px 0 4px' },
    '& .board i': { height: 28, borderRadius: '4px', display: 'grid', placeItems: 'center', fontSize: '0.65rem', fontStyle: 'normal' },
    '& .board i.g': cell(palette.success.main), '& .board i.b': cell(palette.info.main), '& .board i.y': cell(amber),
    '& .board i.p': cell(purple), '& .board i.r': cell(palette.error.main),

    '& .cols': { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: '12px', margin: '14px 0 20px' },
    '& .cols > div': { border: '1px solid', borderColor: 'divider', borderRadius: '8px', padding: '12px 14px' },
    '& .cols h6': { margin: '0 0 6px' },
    '& .cols p': { fontSize: '0.88rem', margin: 0, color: 'text.secondary' },
    '& dl.qa dt': { fontWeight: 600, marginTop: '18px' },
    '& dl.qa dd': { margin: '4px 0 0', color: 'text.secondary', maxWidth: '72ch' },
  };
}
