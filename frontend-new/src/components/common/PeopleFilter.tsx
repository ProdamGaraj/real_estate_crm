// src/components/common/PeopleFilter.tsx
//
// Отбор по сотрудникам в строке фильтров раздела (после «Фильтры»): кнопка
// «Менеджеры: Все ▾», в меню — поиск и сотрудники с числом записей; можно
// отметить нескольких.
//
// Чтобы выбор «не слетал» (как в фильтре Excel, где поиск заменяет прежнюю
// отметку):
//  * поиск только сужает список неотмеченных — отмеченные закреплены сверху
//    блоком «Выбраны» и видны при любом запросе;
//  * Enter в поиске отмечает первого найденного и очищает строку — так людей
//    набирают с клавиатуры одного за другим;
//  * варианты не зависят от прочих фильтров раздела (сервер считает их без
//    фильтров страницы), а «Сбросить все» строки фильтров выбор не трогает;
//  * выбор помнится в пределах сеанса браузера (`storageKey`): переход в
//    другой раздел и обновление страницы его не сбрасывают, а новый сеанс
//    начинается без отбора — чтобы ссылка с дашборда не открывала список,
//    тихо суженный до вчерашнего менеджера.
//
// Отбор уходит на сервер одним параметром со списком id через запятую
// (`?assignee=3,7`) и действует на все виды раздела, постраничную выдачу и
// выгрузку. Варианты сервер отдаёт сам (`?people=options`, см.
// backend/apps/people_filter.py): сотрудники видимых записей, самые активные
// первыми; у менеджера «только свои» вариант один — тогда кнопки нет.

import { useEffect, useRef, useState } from 'react';
import {
  Avatar, Box, Button, Checkbox, Divider, InputAdornment, ListItemIcon, ListItemText, ListSubheader, Menu, MenuItem,
  TextField, Typography,
} from '@mui/material';
import ArrowDropDownIcon from '@mui/icons-material/ArrowDropDown';
import SearchIcon from '@mui/icons-material/Search';
import { useTranslation } from 'react-i18next';
import type { PersonOption } from '../../hooks/usePeopleOptions';
import { avatarColor, initials } from '../../utils/people';

interface PeopleFilterProps {
  label: string;
  options: PersonOption[];
  value: string[];
  onChange: (value: string[]) => void;
  /** Ключ для запоминания выбора в сеансе браузера, например 'deals' */
  storageKey?: string;
}

const STORAGE_PREFIX = 'crm.people.';

/** «Масуд Йигиталиев» → «Масуд Й.» — для кнопки, где мало места */
const shortName = (name: string) => {
  const [first, second] = name.trim().split(/\s+/);
  return second ? `${first} ${second[0]}.` : first;
};

// Имена сотрудников бывают и латиницей («Xojimurod»), и кириллицей («Масуд»):
// поиск сравнивает «скелеты» строк — кириллица переводится в латиницу
// (по узбекской записи), «x» и «h» считаются одной буквой, апострофы
// убираются. «хо» находит и «Xojimurod», и «Ходжаева»
const CYRILLIC: Record<string, string> = {
  а: 'a', б: 'b', в: 'v', г: 'g', ғ: 'g', д: 'd', е: 'e', ё: 'yo', ж: 'j', з: 'z', и: 'i', й: 'y', к: 'k',
  қ: 'q', л: 'l', м: 'm', н: 'n', о: 'o', ў: 'o', п: 'p', р: 'r', с: 's', т: 't', у: 'u', ф: 'f', х: 'h',
  ҳ: 'h', ц: 'ts', ч: 'ch', ш: 'sh', щ: 'sh', ъ: '', ы: 'i', ь: '', э: 'e', ю: 'yu', я: 'ya',
};
const skeleton = (text: string) => [...text.toLowerCase()]
  .map((char) => CYRILLIC[char] ?? char)
  .join('')
  .replace(/x/g, 'h')
  .replace(/['`ʻʼ’‘]/g, '');

const readSaved = (storageKey?: string): string[] => {
  if (!storageKey) return [];
  try {
    const raw = sessionStorage.getItem(STORAGE_PREFIX + storageKey);
    return raw ? (JSON.parse(raw) as string[]) : [];
  } catch {
    return [];
  }
};

export default function PeopleFilter({ label, options, value, onChange, storageKey }: PeopleFilterProps) {
  const { t } = useTranslation();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const [query, setQuery] = useState('');
  const restored = useRef(false);

  // Выбор из прошлого посещения раздела в этом сеансе — когда придут варианты.
  // Сотрудников, которых в списке больше нет, молча пропускаем
  useEffect(() => {
    if (restored.current || !options.length) return;
    restored.current = true;
    if (value.length) return;
    const known = new Set(options.map((person) => person.key));
    const saved = readSaved(storageKey).filter((key) => known.has(key));
    if (saved.length) onChange(saved);
  }, [options, value.length, storageKey, onChange]);

  // Запоминаем после восстановления, иначе пустой первый рендер затёр бы сохранённое
  useEffect(() => {
    if (!storageKey || !restored.current) return;
    try {
      if (value.length) sessionStorage.setItem(STORAGE_PREFIX + storageKey, JSON.stringify(value));
      else sessionStorage.removeItem(STORAGE_PREFIX + storageKey);
    } catch { /* приватный режим браузера — просто не запоминаем */ }
  }, [value, storageKey]);

  if (options.length < 2) return null;

  const selected = options.filter((person) => value.includes(person.key));
  const summary = !selected.length
    ? t('common.all')
    : selected.length <= 2
      ? selected.map((person) => shortName(person.name)).join(', ')
      : `${shortName(selected[0].name)} +${selected.length - 1}`;
  const toggle = (key: string) => onChange(value.includes(key) ? value.filter((item) => item !== key) : [...value, key]);
  const needle = skeleton(query.trim());
  const rest = options.filter((person) => !value.includes(person.key)
    && (!needle || skeleton(person.name).includes(needle)));
  const close = () => { setAnchor(null); setQuery(''); };

  const row = (person: PersonOption) => (
    <MenuItem key={person.key} dense onClick={() => toggle(person.key)}>
      <ListItemIcon sx={{ minWidth: 34 }}>
        <Checkbox size="small" edge="start" checked={value.includes(person.key)} sx={{ p: 0 }} />
      </ListItemIcon>
      <Avatar sx={{ width: 26, height: 26, fontSize: 11, mr: 1.25, bgcolor: avatarColor(person.seed ?? person.name) }}>
        {initials(person.name)}
      </Avatar>
      <ListItemText primary={person.name} />
      {person.count !== undefined && (
        <Box component="span" sx={{ color: 'text.secondary', fontSize: 12, ml: 2 }}>{person.count}</Box>
      )}
    </MenuItem>
  );

  return (
    <>
      <Button
        variant="outlined"
        color={selected.length ? 'primary' : 'inherit'}
        endIcon={<ArrowDropDownIcon />}
        onClick={(event) => setAnchor(event.currentTarget)}
        sx={{
          textTransform: 'none', whiteSpace: 'nowrap', maxWidth: '100%',
          borderColor: selected.length ? undefined : 'divider',
          bgcolor: selected.length ? 'action.selected' : undefined,
        }}
      >
        <Box component="span" sx={{ color: 'text.secondary', mr: 0.75 }}>{label}:</Box>
        <Box component="span" sx={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>{summary}</Box>
      </Button>

      <Menu anchorEl={anchor} open={Boolean(anchor)} onClose={close} autoFocus={false}
        slotProps={{ paper: { sx: { maxHeight: 480, width: 340 } } }}>
        {/* Поиск: клавиши не уходят в меню (иначе буквы прыгали бы по пунктам) */}
        <Box sx={{ px: 1.5, pb: 1 }} onKeyDown={(event) => event.stopPropagation()}>
          <TextField autoFocus size="small" fullWidth placeholder={t('people.search')} value={query}
            helperText={t('people.enter_hint')}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && rest.length) {
                event.preventDefault();
                toggle(rest[0].key);
                setQuery('');
              }
              if (event.key === 'Escape') close();
            }}
            slotProps={{ input: { startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment> } }} />
        </Box>
        <MenuItem dense selected={!selected.length} onClick={() => onChange([])}>
          <ListItemText primary={t('common.all')}
            secondary={selected.length ? t('people.clear', { count: selected.length }) : undefined} />
        </MenuItem>
        {selected.length > 0 && <ListSubheader sx={{ lineHeight: '30px' }}>{t('people.selected', { count: selected.length })}</ListSubheader>}
        {selected.map(row)}
        <Divider />
        {rest.map(row)}
        {!rest.length && (
          <Typography variant="body2" color="text.secondary" sx={{ px: 2, py: 1 }}>
            {needle ? t('people.not_found') : t('people.all_selected')}
          </Typography>
        )}
      </Menu>
    </>
  );
}
