// Разбор учебника на главы.
//
// Учебник приходит тем же HTML, из которого собирается инструкция для печати:
// <section class="ch"> — глава, .path — раздел меню, .ui — подпись на экране,
// ol.steps — порядок действий. Здесь к разметке добавляются только места, на
// которые можно нажать; тексты не меняются.

import type { ChapterInfo } from '../../api/handbook';

export interface Chapter {
  id: string;
  number: string;
  title: string;
  html: string;
  /** Текст без разметки — для поиска */
  text: string;
  /** Обозначения шагов главы, по ним ставятся отметки */
  steps: string[];
}

const asButton = (element: Element) => {
  element.setAttribute('role', 'button');
  element.setAttribute('tabindex', '0');
};

export function parseTutorial(html: string): Chapter[] {
  const page = new DOMParser().parseFromString(html, 'text/html');
  return [...page.querySelectorAll('section.ch')].map((section) => {
    const heading = section.querySelector('h3');
    const number = heading?.querySelector('em')?.textContent?.trim() ?? '';
    heading?.querySelector('em')?.remove();
    const title = heading?.textContent?.trim() ?? '';
    heading?.remove();

    const text = (section.textContent ?? '').replace(/\s+/g, ' ').trim();
    const steps: string[] = [];
    section.querySelectorAll('ol.steps').forEach((list, listIndex) => {
      [...list.children].forEach((item, index) => {
        const step = `${section.id}.${listIndex}.${index}`;
        steps.push(step);
        const tick = page.createElement('span');
        tick.className = 'tick';
        tick.setAttribute('data-step', step);
        asButton(tick);
        tick.textContent = String(index + 1);
        item.prepend(tick);
      });
    });
    section.querySelectorAll('.path, .ui').forEach(asButton);

    return { id: section.id, number, title, html: section.innerHTML, text, steps };
  });
}

/** Заголовки в оглавлении приходят с HTML-сущностями (&lsquo; в узбекских) */
export function plainTitle(title: string): string {
  if (!title.includes('&')) return title;
  return new DOMParser().parseFromString(title, 'text/html').body.textContent ?? title;
}

/** Насколько глава подходит открытой странице: 0 — не о ней */
function routeScore(route: string, pathname: string, tab: string | null): number {
  const [path, query] = route.split('?tab=');
  if (path.endsWith('/*')) return pathname.startsWith(path.slice(0, -1)) ? 3 : 0;
  if (query) return pathname === path && tab === query ? 4 : 0;
  if (pathname === path) return 2;
  return pathname.startsWith(`${path}/`) ? 1 : 0;
}

/** Главы об открытой странице, самая подходящая — первой */
export function chaptersFor(chapters: ChapterInfo[], pathname: string, search: string): ChapterInfo[] {
  const tab = new URLSearchParams(search).get('tab');
  return chapters
    .map((chapter) => ({ chapter, score: Math.max(0, ...chapter.routes.map((route) => routeScore(route, pathname, tab))) }))
    .filter((row) => row.score > 0)
    .sort((a, b) => b.score - a.score)
    .map((row) => row.chapter);
}
