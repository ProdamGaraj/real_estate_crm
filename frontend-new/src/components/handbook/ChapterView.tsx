// Текст главы, с которым можно работать: номер шага отмечается пройденным,
// раздел меню открывается, подпись кнопки показывается на странице.

import { useEffect, useMemo, useRef } from 'react';
import { Box, Button, Stack, Typography } from '@mui/material';
import CheckCircleIcon from '@mui/icons-material/CheckCircle';
import CheckCircleOutlineIcon from '@mui/icons-material/CheckCircleOutline';
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft';
import ChevronRightIcon from '@mui/icons-material/ChevronRight';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';

import type { HandbookLanguage } from '../../api/handbook';
import { useAuthStore } from '../../store/authStore';
import { useHandbookStore } from '../../store/handbookStore';
import type { Chapter } from './chapters';
import { contentStyles } from './contentStyles';
import { resolvePath, showLabel } from './locate';

interface Props {
  tutorial: string;
  language: HandbookLanguage;
  chapters: Chapter[];
  chapterId: string;
  onChapter: (id: string) => void;
  /** Рядом со страницей: кнопки из текста показываются на ней. В разделе «Учебник» показывать негде */
  beside?: boolean;
  /** Панель закрывает страницу (телефон, планшет) — перед показом её надо убрать */
  onLeave?: () => void;
}

export default function ChapterView({ tutorial, language, chapters, chapterId, onChapter, beside, onLeave }: Props) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const { done, setDone, setMessage, openPanel } = useHandbookStore();
  const content = useRef<HTMLDivElement>(null);

  const index = Math.max(0, chapters.findIndex((row) => row.id === chapterId));
  const chapter = chapters[index];
  const chapterKey = `${tutorial}:${chapter.id}`;
  const html = useMemo(() => ({
    __html: beside ? chapter.html : chapter.html.replaceAll('class="ui" role="button" tabindex="0"', 'class="ui"'),
  }), [chapter, beside]);

  // Отметки шагов ставятся поверх готовой разметки: сам текст не перерисовывается
  useEffect(() => {
    content.current?.querySelectorAll<HTMLElement>('.tick').forEach((tick) => {
      const on = Boolean(done[`${tutorial}:${tick.dataset.step}`]);
      tick.classList.toggle('on', on);
      tick.setAttribute('aria-pressed', String(on));
      tick.setAttribute('aria-label', t('handbook.step_done', { step: tick.textContent }));
    });
  }, [done, tutorial, html, t]);

  const toggleStep = (step: string) => {
    const value = !done[`${tutorial}:${step}`];
    setDone(`${tutorial}:${step}`, value);
    // Последний отмеченный шаг закрывает главу
    if (value && chapter.steps.every((row) => row === step || done[`${tutorial}:${row}`])) setDone(chapterKey, true);
  };

  const openPath = (path: string) => {
    const destination = resolvePath(path, language, user);
    if (!destination) return;
    if (!destination.allowed) {
      setMessage(t('handbook.closed_section', { section: path }));
      return;
    }
    if (!beside) openPanel(chapter.id);
    onLeave?.();
    navigate(destination.to);
  };

  const point = (label: string) => {
    const run = () => {
      if (!showLabel(label, language, i18n.language)) setMessage(t('handbook.not_here', { label }));
    };
    if (!onLeave) {
      run();
      return;
    }
    onLeave();
    window.setTimeout(run, 350);
  };

  const act = (target: Element): boolean => {
    const button = target.closest('.tick, .path, .ui[role=button], a[href^="#c"]');
    if (!button) return false;
    if (button.matches('.tick')) toggleStep(button.getAttribute('data-step') ?? '');
    else if (button.matches('.path')) openPath(button.textContent ?? '');
    else if (button.matches('.ui')) point(button.textContent ?? '');
    else onChapter((button.getAttribute('href') ?? '').slice(1));
    return true;
  };

  const complete = Boolean(done[chapterKey]);
  const ticked = chapter.steps.filter((step) => done[`${tutorial}:${step}`]).length;

  return (
    <Box>
      <Typography variant={beside ? 'h6' : 'h5'} component="h2" sx={{ fontWeight: 700 }}>
        <Box component="span" sx={{ color: 'primary.main', mr: 1 }}>{chapter.number}</Box>{chapter.title}
      </Typography>
      {chapter.steps.length > 0 && (
        <Typography variant="caption" color="text.secondary">
          {t('handbook.steps_progress', { done: ticked, total: chapter.steps.length })}
        </Typography>
      )}
      <Box
        ref={content}
        sx={(theme) => ({ mt: 1, ...contentStyles(theme) })}
        onClick={(event) => {
          if (act(event.target as Element)) event.preventDefault();
        }}
        onKeyDown={(event) => {
          if ((event.key === 'Enter' || event.key === ' ') && act(event.target as Element)) event.preventDefault();
        }}
        dangerouslySetInnerHTML={html}
      />
      <Stack direction="row" useFlexGap spacing={1} sx={{ mt: 4, pt: 2, borderTop: 1, borderColor: 'divider', flexWrap: 'wrap', alignItems: 'center' }}>
        <Button size="small" startIcon={<ChevronLeftIcon />} disabled={index === 0} onClick={() => onChapter(chapters[index - 1].id)}>
          {t('handbook.previous')}
        </Button>
        <Button
          size="small"
          variant={complete ? 'text' : 'outlined'}
          color="success"
          startIcon={complete ? <CheckCircleIcon /> : <CheckCircleOutlineIcon />}
          onClick={() => setDone(chapterKey, !complete)}
        >
          {complete ? t('handbook.chapter_done') : t('handbook.mark_done')}
        </Button>
        <Button size="small" endIcon={<ChevronRightIcon />} disabled={index === chapters.length - 1}
          onClick={() => onChapter(chapters[index + 1].id)} sx={{ ml: 'auto' }}>
          {t('handbook.next')}
        </Button>
      </Stack>
    </Box>
  );
}
