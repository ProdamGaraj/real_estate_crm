// src/components/tasks/TaskLinkChips.tsx
//
// К чему привязана задача — метками-ссылками: «Сделка A-77», «Клиент Каримов
// Азиз». Щелчок открывает карточку и не задевает щелчок по строке списка.

import { Chip, Stack, Tooltip } from '@mui/material';
import { Link as RouterLink } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import type { TaskLink } from '../../api/tasks';

interface TaskLinkChipsProps {
  links?: TaskLink[];
  /** Сколько меток показать; остальные — «+N» */
  max?: number;
  /** Не показывать метку этого вида (например, клиента в карточке клиента) */
  hide?: TaskLink['kind'][];
  /** Одной строкой (в списке): метки не переносятся, длинные обрезаются */
  nowrap?: boolean;
}

export default function TaskLinkChips({ links = [], max, hide = [], nowrap = false }: TaskLinkChipsProps) {
  const { t } = useTranslation();
  const shown = links.filter((link) => !hide.includes(link.kind));
  if (!shown.length) return null;
  const visible = max ? shown.slice(0, max) : shown;
  const rest = shown.length - visible.length;
  return (
    <Stack direction="row" spacing={0.5} useFlexGap
      sx={{ flexWrap: nowrap ? 'nowrap' : 'wrap', alignItems: 'center', minWidth: 0, overflow: nowrap ? 'hidden' : undefined }}>
      {visible.map((link) => (
        <Chip
          key={`${link.kind}-${link.id}`}
          size="small"
          variant="outlined"
          clickable
          component={RouterLink}
          to={link.url}
          onClick={(event: React.MouseEvent) => event.stopPropagation()}
          label={`${t(`task_link.${link.kind}`)} ${link.label}`}
          sx={{ maxWidth: nowrap ? 190 : 240, flexShrink: nowrap ? 1 : 0, minWidth: 0 }}
        />
      ))}
      {/* Остальные связи — подсказкой: в строке списка помещается одна метка целиком */}
      {rest > 0 && (
        <Tooltip title={shown.slice(visible.length).map((link) => `${t(`task_link.${link.kind}`)} ${link.label}`).join(' · ')}>
          <Chip size="small" label={`+${rest}`} />
        </Tooltip>
      )}
    </Stack>
  );
}
