// Переводчик браузера и React на одной странице.
//
// Google Переводчик ставит перед каждым куском текста <font> с переводом, а
// сам кусок убирает. React держит на него ссылку: удаляя или двигая его, он
// падает с «removeChild: node is not a child», а изменяя — пишет в текст,
// которого на странице уже нет, и сумма остаётся старой.
//
// Поэтому запоминаем, какой <font> что заменил, и возвращаем исходный текст на
// место, как только React за него берётся. Новый текст переводчик видит сам и
// переводит заново. Просто заглушить ошибку нельзя: на экране застряли бы
// прежние значения.

const translated = new WeakMap<Node, Element>();
/** Пока страницу не переводили, проверок нет — обычная работа не замедляется */
let active = false;

function remember(records: MutationRecord[]) {
  for (const { removedNodes, previousSibling } of records) {
    const [text] = removedNodes;
    if (text instanceof Text && !text.parentNode && previousSibling instanceof HTMLElement
        && previousSibling.tagName === 'FONT') {
      translated.set(text, previousSibling);
      active = true;
    }
  }
}

export function installTranslateGuard() {
  const { insertBefore, removeChild, replaceChild, appendChild } = Node.prototype;
  const nodeValue = Object.getOwnPropertyDescriptor(Node.prototype, 'nodeValue')!;
  new MutationObserver(remember).observe(document.documentElement, { childList: true, subtree: true });

  /** `place` — куда, рядом с чем или вместо чего ставят узел */
  const restore = (node: Node | null, place?: Node | null) => {
    if (!active || !node) return;
    const font = translated.get(node);
    if (!font) return;
    translated.delete(node);
    // «Показать оригинал»: переводчик сам кладёт текст в свой <font> и вынимает
    // обратно. React с <font> не работает, поэтому это точно не он
    if (place && font.contains(place)) return;
    if (!node.parentNode && font.parentNode) replaceChild.call(font.parentNode, node, font);
  };

  Node.prototype.removeChild = function <T extends Node>(child: T): T {
    restore(child);
    return removeChild.call(this, child) as T;
  };
  Node.prototype.insertBefore = function <T extends Node>(node: T, before: Node | null): T {
    restore(node, before);
    restore(before);
    return insertBefore.call(this, node, before) as T;
  };
  Node.prototype.appendChild = function <T extends Node>(node: T): T {
    restore(node, this);
    return appendChild.call(this, node) as T;
  };
  Node.prototype.replaceChild = function <T extends Node>(node: Node, child: T): T {
    restore(node, child);
    restore(child);
    return replaceChild.call(this, node, child) as T;
  };
  Object.defineProperty(Node.prototype, 'nodeValue', {
    ...nodeValue,
    set(this: Node, value: string | null) {
      restore(this);
      nodeValue.set!.call(this, value);
    },
  });
}
