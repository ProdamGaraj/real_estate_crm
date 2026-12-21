// src/hooks/useDetailOutlet.ts
//
// Карточка раздела как дочерний маршрут: /applications/:id внутри
// /applications. Раздел со списком остаётся смонтированным (фильтры,
// страница и прокрутка на месте), а карточка рисуется в DetailPanel.

import { useCallback } from 'react';
import { useNavigate, useOutlet } from 'react-router-dom';

export function useDetailOutlet(basePath: string) {
  const outlet = useOutlet();
  const navigate = useNavigate();
  const close = useCallback(() => navigate(basePath), [navigate, basePath]);
  return { outlet, open: outlet !== null, close };
}
