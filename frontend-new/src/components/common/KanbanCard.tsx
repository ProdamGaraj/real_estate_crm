// src/components/common/KanbanCard.tsx
//
// Карточка доски: заголовок, подпись, метки, срок и кружок ответственного.
// Одна разметка для заявок и задач.

import { useState, type ReactNode } from 'react';
import { Avatar, Box, Card, CardContent, IconButton, Menu, Tooltip, Typography } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import MoreVertIcon from '@mui/icons-material/MoreVert';
import WarningAmberIcon from '@mui/icons-material/WarningAmber';
import TaskAltIcon from '@mui/icons-material/TaskAlt';
import type { DeadlineLabel } from '../../hooks/useDeadlineLabel';
import { avatarColor, initials } from '../../utils/people';

interface KanbanCardProps {
  title: string;
  subtitle?: ReactNode;
  /** Метки под подписью: источник, клиент, теги */
  chips?: ReactNode;
  label?: DeadlineLabel | null;
  person?: { name: string | null; seed?: number | string | null };
  /** Цветная полоска слева: приоритет задачи */
  accent?: string;
  selected?: boolean;
  onOpen: () => void;
  /** Пункты меню «⋮» — например, смена статуса (на телефоне перетаскивать неудобно) */
  menuItems?: (close: () => void) => ReactNode;
  menuLabel?: string;
}

export default function KanbanCard({
  title, subtitle, chips, label, person, accent, selected, onOpen, menuItems, menuLabel,
}: KanbanCardProps) {
  const theme = useTheme();
  const [anchorEl, setAnchorEl] = useState<null | HTMLElement>(null);
  const toneColor = label?.tone === 'error'
    ? theme.palette.error.main
    : label?.tone === 'warning' ? theme.palette.warning.dark : theme.palette.text.secondary;

  return (
    <Card
      onClick={onOpen}
      sx={{
        mb: 1,
        borderLeft: accent ? `3px solid ${accent}` : undefined,
        outline: selected ? `2px solid ${theme.palette.primary.main}` : 'none',
        transition: 'box-shadow .15s',
        '&:hover': { boxShadow: 3 },
      }}
    >
      <CardContent sx={{ p: 1.25, '&:last-child': { pb: 1.25 } }}>
        <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 0.5 }}>
          <Typography variant="subtitle2" sx={{ flex: 1, fontWeight: 700, lineHeight: 1.3 }} noWrap title={title}>
            {title}
          </Typography>
          {menuItems && (
            <IconButton
              size="small"
              sx={{ p: 0.25, mt: -0.25 }}
              onClick={(event) => { event.stopPropagation(); setAnchorEl(event.currentTarget); }}
              aria-label={menuLabel}
            >
              <MoreVertIcon fontSize="small" />
            </IconButton>
          )}
        </Box>
        {subtitle && <Typography variant="caption" color="text.secondary" component="div" noWrap>{subtitle}</Typography>}
        {chips && <Box sx={{ mt: 0.75, display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>{chips}</Box>}
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mt: 0.75, gap: 1 }}>
          {label ? (
            <Typography variant="caption" sx={{ color: toneColor, fontWeight: 600, display: 'flex', alignItems: 'center', gap: 0.5 }}>
              {label.tone === 'error' ? <WarningAmberIcon sx={{ fontSize: 14 }} /> : <TaskAltIcon sx={{ fontSize: 14 }} />}
              {label.text}
            </Typography>
          ) : <span />}
          {person && (
            <Tooltip title={person.name || ''}>
              <Avatar sx={{ width: 24, height: 24, fontSize: 10, bgcolor: avatarColor(person.seed ?? person.name) }}>
                {initials(person.name)}
              </Avatar>
            </Tooltip>
          )}
        </Box>
      </CardContent>
      {menuItems && (
        <Menu
          anchorEl={anchorEl}
          open={Boolean(anchorEl)}
          onClose={() => setAnchorEl(null)}
          onClick={(event) => event.stopPropagation()}
          anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
          transformOrigin={{ vertical: 'top', horizontal: 'right' }}
        >
          {menuItems(() => setAnchorEl(null))}
        </Menu>
      )}
    </Card>
  );
}
