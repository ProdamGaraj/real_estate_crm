// Связь учебника со страницей: куда ведёт «Настройки › Роли» и где на экране
// кнопка, о которой говорит учебник.
//
// Учебник есть на русском и узбекском, а интерфейс может быть на третьем
// языке. Поэтому подпись сначала ищется среди переводов и уже по ключу
// превращается в то, что написано на экране.

import { navItems, canOpenNavItem } from '../../layouts/navItems';
import { resources } from '../../i18n';
import type { HandbookLanguage } from '../../api/handbook';
import { getVisibleSettingsTabs, SETTINGS_TABS } from '../../utils/settingsTabs';
import type { UserWithRoles } from '../../utils/permissions';

type Language = keyof typeof resources;

/** Без регистра, кавычек, звёздочки обязательного поля и счётчика в скобках */
function normalize(text: string): string {
  return text
    .replace(/[‘’ʻʼ`´]/g, "'")
    .replace(/[«»“”]/g, '"')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/\s*\([^)]*\)$/, '')
    .replace(/[\s*:…]+$|\.{3}$/g, '')
    .toLowerCase();
}

function flatten(node: unknown, prefix: string, visit: (key: string, value: string) => void) {
  if (typeof node === 'string') visit(prefix, node);
  else if (node && typeof node === 'object') {
    Object.entries(node).forEach(([key, value]) => flatten(value, prefix ? `${prefix}.${key}` : key, visit));
  }
}

const valueCache = new Map<Language, Map<string, string>>();
function valuesOf(language: Language): Map<string, string> {
  let values = valueCache.get(language);
  if (!values) {
    values = new Map<string, string>();
    flatten(resources[language].translation, '', (key, value) => values!.set(key, value));
    valueCache.set(language, values);
  }
  return values;
}

/** Как подпись из учебника выглядит на экране */
function screenLabels(label: string, from: HandbookLanguage, to: Language): Set<string> {
  const wanted = normalize(label);
  // Подпись на своём языке тоже годится: часть названий вводит сама компания
  const labels = new Set([wanted]);
  if (from !== to) {
    const target = valuesOf(to);
    valuesOf(from).forEach((value, key) => {
      const translated = target.get(key);
      if (translated && normalize(value) === wanted) labels.add(normalize(translated));
    });
  }
  return labels;
}

export interface Destination {
  to: string;
  allowed: boolean;
}

/** «Настройки › Роли» → адрес раздела; null — такого раздела в меню нет */
export function resolvePath(path: string, language: HandbookLanguage, user: UserWithRoles | null): Destination | null {
  const values = valuesOf(language);
  const [section, tab] = path.split('›').map(normalize);
  const item = navItems.find((nav) => normalize(values.get(nav.textKey) ?? '') === section);
  if (!item) return null;
  if (tab && item.path === '/settings') {
    const config = SETTINGS_TABS.find((row) => normalize(values.get(row.labelKey) ?? '') === tab);
    if (config) {
      return {
        to: `/settings?tab=${config.id}`,
        allowed: getVisibleSettingsTabs(user).some((row) => row.id === config.id),
      };
    }
  }
  return { to: item.path, allowed: canOpenNavItem(user, item) };
}

/** Раздел, с которого стоит начать читать главу рядом со страницей */
export function routeTarget(routes: string[], user: UserWithRoles | null): string | null {
  for (const route of routes) {
    const path = route.replace(/\/\*$/, '');
    const [section, tab] = path.split('?tab=');
    const item = navItems.find((nav) => nav.path === section);
    if (!item || !canOpenNavItem(user, item)) continue;
    if (section === '/settings' && tab && !getVisibleSettingsTabs(user).some((row) => row.id === tab)) continue;
    return path;
  }
  return null;
}

const ACTIVE = 'button, a, label, [role="button"], [role="tab"], [role="menuitem"], [role="columnheader"], [role="combobox"]';

function isVisible(element: Element): boolean {
  const box = element.getBoundingClientRect();
  return box.width > 0 && box.height > 0 && getComputedStyle(element).visibility !== 'hidden';
}

/** То, что обвести: поле целиком, а не одна его подпись */
function frameOf(element: Element): Element {
  return element.closest('.MuiFormControl-root') ?? element.closest(ACTIVE) ?? element;
}

function findIn(root: Element, labels: Set<string>): Element | null {
  let fallback: Element | null = null;
  const consider = (element: Element): Element | null => {
    if (!isVisible(element)) return null;
    if (element.closest(`${ACTIVE}, .MuiFormControl-root`)) return element;
    fallback ??= element;
    return null;
  };

  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const parent = node.parentElement;
    if (!parent || !labels.has(normalize(node.nodeValue ?? ''))) continue;
    const found = consider(parent);
    if (found) return found;
  }
  // Кнопки-значки подписаны подсказкой, поля поиска — серым текстом внутри
  for (const element of root.querySelectorAll('[aria-label], [title], [placeholder]')) {
    const names = ['aria-label', 'title', 'placeholder'].map((name) => element.getAttribute(name));
    if (!names.some((name) => name && labels.has(normalize(name)))) continue;
    const found = consider(element);
    if (found) return found;
  }
  // Подпись, собранная из нескольких частей: «Добавить (3)», «Фильтры 2»
  for (const element of root.querySelectorAll(ACTIVE)) {
    if (labels.has(normalize(element.textContent ?? '')) && isVisible(element)) return element;
  }
  return fallback;
}

/** Обводит элемент рамкой на пару секунд. Рамка лежит поверх, сам элемент не трогает */
export function pointAt(element: Element) {
  document.querySelectorAll('[data-handbook-pointer]').forEach((old) => old.remove());
  const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  element.scrollIntoView({ block: 'center', inline: 'nearest', behavior: calm ? 'auto' : 'smooth' });

  const frame = document.createElement('div');
  frame.setAttribute('data-handbook-pointer', '');
  Object.assign(frame.style, {
    position: 'fixed', zIndex: '1600', pointerEvents: 'none', borderRadius: '8px',
    border: '3px solid #f59e0b', boxShadow: '0 0 0 6px rgba(245, 158, 11, 0.3)',
  });
  document.body.appendChild(frame);
  if (!calm) {
    frame.animate([{ opacity: 1 }, { opacity: 0.35 }, { opacity: 1 }], { duration: 800, iterations: Infinity });
  }

  // Страница ещё прокручивается — рамка едет вместе с элементом
  const until = performance.now() + 3500;
  const follow = () => {
    if (!frame.isConnected) return;
    if (performance.now() > until || !element.isConnected) {
      frame.remove();
      return;
    }
    const box = element.getBoundingClientRect();
    Object.assign(frame.style, {
      left: `${box.left - 5}px`, top: `${box.top - 5}px`, width: `${box.width + 10}px`, height: `${box.height + 10}px`,
    });
    requestAnimationFrame(follow);
  };
  follow();
}

/** Показывает на странице кнопку или поле с такой подписью. false — сейчас их не видно */
export function showLabel(label: string, language: HandbookLanguage, uiLanguage: string): boolean {
  const labels = screenLabels(label, language, (uiLanguage in resources ? uiLanguage : 'ru') as Language);
  // Открытое окно важнее страницы под ним; последнее открытое — сверху
  const windows = [...document.querySelectorAll('.MuiDialog-root, .MuiPopover-root, .MuiDrawer-modal')]
    .filter((element) => !element.querySelector('[data-handbook-panel]')).reverse();
  const roots = [...windows, ...document.querySelectorAll('main'),
    ...document.querySelectorAll('header, .MuiDrawer-docked, .MuiBottomNavigation-root')];
  for (const root of roots) {
    if (!isVisible(root) && !windows.includes(root)) continue;
    const found = findIn(root, labels);
    if (found) {
      pointAt(frameOf(found));
      return true;
    }
  }
  return false;
}
