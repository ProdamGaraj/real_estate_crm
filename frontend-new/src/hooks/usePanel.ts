// src/hooks/usePanel.ts
//
// Открыта ли карточка панелью справа (DetailPanel), и как её закрыть.

import { createContext, useContext } from 'react';

export interface PanelContextValue {
  /** Карточка открыта панелью, а не отдельной страницей */
  inPanel: true;
  expanded: boolean;
  close: () => void;
}

export const PanelContext = createContext<PanelContextValue | null>(null);

/** null — карточка открыта не в панели */
export const usePanel = () => useContext(PanelContext);
