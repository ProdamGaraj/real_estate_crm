// src/components/common/KanbanBoard.tsx
//
// Доска с колонками и перетаскиванием — общая для заявок и задач, чтобы
// обе выглядели и работали одинаково.
//
// Перетаскивание — на встроенном в браузер Drag and Drop: карточка только
// переезжает между колонками, порядка внутри колонки нет. Что значит
// переезд (смена статуса, запуск задачи, отмена…), решает страница в onMove.

import { useState, type DragEvent, type ReactNode } from 'react';
import { Box, Chip, Paper, Typography } from '@mui/material';
import { alpha, useTheme } from '@mui/material/styles';

const DRAG_TYPE = 'application/x-crm-card';

export interface KanbanColumnDef {
  key: string;
  title: string;
  color: string;
  /** Подсказка под названием колонки: что делать на этом этапе */
  hint?: string;
}

interface KanbanBoardProps<T> {
  columns: KanbanColumnDef[];
  items: T[];
  getId: (item: T) => number;
  /** В какой колонке карточка сейчас (с учётом переезда, ждущего ответа сервера) */
  getColumn: (item: T) => string;
  renderCard: (item: T) => ReactNode;
  onMove: (id: number, toColumn: string) => void;
  /** Можно ли перетаскивать (нет права менять — карточки неподвижны); можно решать по карточке */
  draggable?: boolean | ((item: T) => boolean);
  /** Что-то над карточками колонки: «Быстрое добавление» */
  columnTop?: (key: string) => ReactNode;
  emptyText: string;
}

export default function KanbanBoard<T>({
  columns, items, getId, getColumn, renderCard, onMove, draggable = true, columnTop, emptyText,
}: KanbanBoardProps<T>) {
  const theme = useTheme();
  const [draggingId, setDraggingId] = useState<number | null>(null);
  const [hoverColumn, setHoverColumn] = useState<string | null>(null);

  const byColumn = new Map<string, T[]>(columns.map((column) => [column.key, []]));
  for (const item of items) byColumn.get(getColumn(item))?.push(item);

  const drop = (event: DragEvent, key: string) => {
    event.preventDefault();
    setHoverColumn(null);
    setDraggingId(null);
    const id = Number(event.dataTransfer.getData(DRAG_TYPE) || event.dataTransfer.getData('text/plain'));
    const item = items.find((row) => getId(row) === id);
    if (item && getColumn(item) !== key) onMove(id, key);
  };

  return (
    <Box sx={{ display: 'flex', gap: 1.5, overflowX: 'auto', pt: 1, pb: 1, px: 0.5, minHeight: 360 }}>
      {columns.map((column, index) => {
        const cards = byColumn.get(column.key) || [];
        const isHover = hoverColumn === column.key && draggingId !== null;
        return (
          <Paper
            key={column.key}
            elevation={0}
            onDragOver={(event) => {
              if (draggingId === null) return;
              event.preventDefault();
              event.dataTransfer.dropEffect = 'move';
              if (hoverColumn !== column.key) setHoverColumn(column.key);
            }}
            onDragLeave={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget as Node)) setHoverColumn(null);
            }}
            onDrop={(event) => drop(event, column.key)}
            sx={{
              width: 280, minWidth: 280,
              // Колонка кончается у нижнего края экрана, дальше — прокрутка внутри неё
              maxHeight: 'calc(100vh - 300px)', minHeight: 320,
              display: 'flex', flexDirection: 'column',
              bgcolor: isHover ? alpha(theme.palette.primary.main, 0.08) : 'action.hover',
              border: 2,
              borderStyle: isHover ? 'dashed' : 'solid',
              borderColor: isHover ? 'primary.main' : 'transparent',
              borderRadius: 3,
              transition: 'background-color .15s',
            }}
          >
            <Box sx={{ p: 1.25, pb: 1, borderTop: `3px solid ${column.color}`, borderRadius: '12px 12px 0 0' }}>
              <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 0.75 }}>
                <Typography variant="caption" sx={{ fontStyle: 'italic', color: column.color, fontWeight: 700 }}>
                  {String(index + 1).padStart(2, '0')}
                </Typography>
                <Typography variant="subtitle2" fontWeight={700} noWrap sx={{ flex: 1 }}>{column.title}</Typography>
                <Chip label={cards.length} size="small" sx={{ bgcolor: 'background.paper', minWidth: 28, height: 22 }} />
              </Box>
              {column.hint && (
                <Typography variant="caption" color="text.secondary" component="div" sx={{ lineHeight: 1.3, mt: 0.25 }}>
                  {column.hint}
                </Typography>
              )}
            </Box>
            <Box sx={{ p: 1, overflowY: 'auto', flexGrow: 1 }}>
              {columnTop?.(column.key)}
              {cards.length === 0 ? (
                <Typography variant="body2" color="text.secondary"
                  sx={{ textAlign: 'center', py: 2, border: 1, borderStyle: 'dashed', borderColor: 'divider', borderRadius: 2 }}>
                  {emptyText}
                </Typography>
              ) : cards.map((item) => {
                const id = getId(item);
                const canDrag = typeof draggable === 'function' ? draggable(item) : draggable;
                return (
                  <Box
                    key={id}
                    draggable={canDrag}
                    onDragStart={(event: DragEvent) => {
                      event.dataTransfer.setData(DRAG_TYPE, String(id));
                      event.dataTransfer.setData('text/plain', String(id));
                      event.dataTransfer.effectAllowed = 'move';
                      setDraggingId(id);
                    }}
                    onDragEnd={() => { setDraggingId(null); setHoverColumn(null); }}
                    sx={{ opacity: draggingId === id ? 0.4 : 1, cursor: canDrag ? 'grab' : 'pointer', '&:active': { cursor: canDrag ? 'grabbing' : 'pointer' } }}
                  >
                    {renderCard(item)}
                  </Box>
                );
              })}
            </Box>
          </Paper>
        );
      })}
    </Box>
  );
}
