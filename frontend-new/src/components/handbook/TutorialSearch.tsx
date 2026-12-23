// Поиск по всем учебникам сразу: вопрос «как вернуть бронь» не знает, в чьём
// учебнике ответ.

import { useMemo } from 'react';
import { Alert, Box, LinearProgress, List, ListItemButton, ListItemText, Typography } from '@mui/material';
import { useQueries } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import type { HandbookLanguage } from '../../api/handbook';
import type { Chapter } from './chapters';
import { tutorialQuery } from './useHandbook';

const LIMIT = 30;
const AROUND = 90;

/** Кавычки в узбекских словах набирают по-разному; длина строки при этом не меняется */
const simplify = (text: string) => text.toLowerCase().replace(/[‘’ʻʼ`´]/g, "'").replace(/ё/g, 'е');

interface Hit {
  tutorial: string;
  chapter: Chapter;
  before: string;
  match: string;
  after: string;
}

interface Props {
  /** Учебники в порядке показа: свой — первым */
  tutorials: string[];
  language: HandbookLanguage;
  text: string;
  onOpen: (tutorial: string, chapter: string) => void;
}

export default function TutorialSearch({ tutorials, language, text, onOpen }: Props) {
  const { t } = useTranslation();
  const { loading, books } = useQueries({
    queries: tutorials.map((id) => tutorialQuery(id, language)),
    combine: (results) => ({ loading: results.some((row) => row.isLoading), books: results.map((row) => row.data) }),
  });

  const hits = useMemo(() => {
    const words = simplify(text).split(/\s+/).filter(Boolean);
    const found: Hit[] = [];
    if (words.length === 0) return found;
    tutorials.forEach((tutorial, index) => {
      books[index]?.forEach((chapter) => {
        const source = `${chapter.title}. ${chapter.text}`;
        const plain = simplify(source);
        if (!words.every((word) => plain.includes(word))) return;
        const phrase = plain.indexOf(words.join(' '));
        const start = phrase >= 0 ? phrase : plain.indexOf(words[0]);
        const end = start + (phrase >= 0 ? words.join(' ') : words[0]).length;
        const from = Math.max(0, start - AROUND);
        found.push({
          tutorial, chapter, before: `${from > 0 ? '…' : ''}${source.slice(from, start)}`,
          match: source.slice(start, end), after: `${source.slice(end, end + AROUND)}…`,
        });
      });
    });
    return found;
  }, [text, tutorials, books]);

  if (loading) return <LinearProgress />;
  if (hits.length === 0) return <Alert severity="info">{t('handbook.nothing_found')}</Alert>;
  return (
    <>
      <Typography variant="body2" color="text.secondary">{t('handbook.found', { count: hits.length })}</Typography>
      <List>
        {hits.slice(0, LIMIT).map((hit) => (
          <ListItemButton key={`${hit.tutorial}:${hit.chapter.id}`} divider onClick={() => onOpen(hit.tutorial, hit.chapter.id)}>
            <ListItemText
              primary={`${t(`handbook.tutorials.${hit.tutorial}.title`)} — ${hit.chapter.title}`}
              secondary={<>{hit.before}<Box component="mark" sx={{ bgcolor: 'warning.light', color: 'warning.contrastText', borderRadius: 0.5 }}>{hit.match}</Box>{hit.after}</>}
            />
          </ListItemButton>
        ))}
      </List>
    </>
  );
}
