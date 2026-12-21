// src/components/dashboard/WidgetCard.tsx
//
// Рамка виджета: заголовок, период, данные и — в режиме настройки —
// ручка перетаскивания и меню (размер, копия, удаление). Каждый виджет
// загружает свои данные сам: медленный виджет не задерживает остальные.

import { useState } from 'react';
import {
  Alert, Box, CircularProgress, Divider, IconButton, ListItemIcon, ListItemText, Menu, MenuItem, Paper, Stack,
  ToggleButton, ToggleButtonGroup, Tooltip, Typography,
} from '@mui/material';
import DragIndicatorIcon from '@mui/icons-material/DragIndicator';
import EditOutlinedIcon from '@mui/icons-material/EditOutlined';
import MoreVertIcon from '@mui/icons-material/MoreVert';
import ContentCopyIcon from '@mui/icons-material/ContentCopy';
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline';
import OpenInNewIcon from '@mui/icons-material/OpenInNew';
import WarningAmberIcon from '@mui/icons-material/WarningAmber';
import PersonOutlineIcon from '@mui/icons-material/PersonOutline';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import {
  getWidgetData, widgetDataKey, type Board, type Catalog, type ListData, type MetricData, type WidgetConfig,
  type WidgetSize,
} from '../../api/dashboards';
import { WIDTHS, cardHeight, effectivePeriod, periodTitle, sectionLink, widgetTitle } from './dashboardUtils';
import { DealsTableView, ListView, MetricView, PlanFactView } from './WidgetViews';

interface WidgetCardProps {
  widget: WidgetConfig;
  board: Board;
  catalog: Catalog | undefined;
  editing?: boolean;
  /** Высота вместо рассчитанной по размеру — для предпросмотра */
  fixedHeight?: number;
  onEdit?: () => void;
  onRemove?: () => void;
  onDuplicate?: () => void;
  onResize?: (size: WidgetSize) => void;
}

export default function WidgetCard({
  widget, board, catalog, editing, fixedHeight, onEdit, onRemove, onDuplicate, onResize,
}: WidgetCardProps) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const navigate = useNavigate();
  const [menu, setMenu] = useState<HTMLElement | null>(null);
  const { data, isLoading, isError, isFetching } = useQuery({
    queryKey: ['dashboard-widget', lang, ...widgetDataKey(widget, board)],
    queryFn: () => getWidgetData(widget, board, lang),
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  });

  const isKpi = widget.type === 'metric' && widget.chart === 'kpi';
  const total = fixedHeight ?? cardHeight(widget.size.h);
  const padding = isKpi ? 12 : 14;
  const header = isKpi ? 20 : 32;
  const contentHeight = Math.max(40, total - header - padding * 2);
  const title = widgetTitle(widget, catalog, lang);
  const own = effectivePeriod(widget, board);
  const listMeta = widget.type === 'list' ? catalog?.lists.find(l => l.key === widget.list) : undefined;
  const dataset = widget.type === 'metric' ? catalog?.datasets.find(d => d.key === widget.dataset) : undefined;
  // Период подписывается, если он свой у виджета или набор зависит от периода доски
  let period = '';
  if (widget.type === 'metric' && dataset && !dataset.snapshot) {
    period = periodTitle(catalog, own.period, own.from, own.to, lang);
  } else if (widget.type === 'list' && listMeta?.has_period) {
    const value = widget.period || (widget.list === 'plan_fact' ? board.period : listMeta.default_period);
    period = periodTitle(catalog, value, widget.from, widget.to, lang);
  }
  const metricData = data && 'totals' in data ? (data as MetricData) : undefined;
  const link = sectionLink(widget, catalog, metricData?.period
    ? { from: metricData.period.from, to: metricData.period.to } : undefined);
  const missing = (data && 'missing_rates' in data ? data.missing_rates : undefined) || [];

  const body = () => {
    if (isLoading) {
      return <Box sx={{ height: contentHeight, display: 'flex', alignItems: 'center', justifyContent: 'center' }}><CircularProgress size={22} /></Box>;
    }
    if (isError || !data) {
      return <Alert severity="error" variant="outlined" sx={{ py: 0 }}>{t('pages.dashboard.builder.load_error')}</Alert>;
    }
    if (data.error === 'no_access') {
      return <Typography variant="body2" color="text.secondary">{t('pages.dashboard.builder.no_access')}</Typography>;
    }
    if (widget.type === 'list') {
      const listData = data as ListData;
      if (listMeta?.chart === 'plan_fact') return <PlanFactView data={listData} height={contentHeight} />;
      if (listMeta?.chart === 'table') return <DealsTableView data={listData} height={contentHeight} />;
      return <ListView data={listData} height={contentHeight} />;
    }
    return (
      <MetricView
        data={data as MetricData}
        chart={widget.chart}
        height={contentHeight}
        stacked={widget.stacked}
        onOpen={!editing && link ? () => navigate(link.to, { state: link.state }) : undefined}
      />
    );
  };

  return (
    <Paper
      variant="outlined"
      sx={{
        height: total, p: `${padding}px`, display: 'flex', flexDirection: 'column', overflow: 'hidden',
        position: 'relative', transition: 'box-shadow .15s',
        ...(editing ? { borderStyle: 'dashed', cursor: 'grab', '&:hover': { boxShadow: 3 } } : {}),
      }}
    >
      <Stack direction="row" alignItems="center" spacing={0.5} sx={{ height: header, minWidth: 0, flexShrink: 0 }}>
        {editing && <DragIndicatorIcon fontSize="small" sx={{ color: 'text.disabled', ml: -0.5 }} />}
        <Tooltip title={period ? `${title} · ${period}` : title} placement="top-start" enterDelay={600}>
          <Typography
            variant={isKpi ? 'caption' : 'subtitle2'}
            color={isKpi ? 'text.secondary' : 'text.primary'}
            fontWeight={isKpi ? 500 : 600}
            noWrap
            sx={{ flex: '0 1 auto', minWidth: 0, mr: 'auto' }}
          >
            {title}
          </Typography>
        </Tooltip>
        {isFetching && !isLoading && <CircularProgress size={12} sx={{ mr: 0.5 }} />}
        {missing.length > 0 && (
          <Tooltip title={t('pages.dashboard.missing_rates', { currencies: missing.join(', ') })}>
            <WarningAmberIcon color="warning" sx={{ fontSize: 16 }} />
          </Tooltip>
        )}
        {widget.mine && (
          <Tooltip title={t('pages.dashboard.builder.only_mine')}>
            <PersonOutlineIcon sx={{ fontSize: 16, color: 'text.secondary' }} />
          </Tooltip>
        )}
        {period && !editing && (
          <Typography variant="caption" color="text.disabled" noWrap sx={{ minWidth: 0, flexShrink: 100, pl: 0.5 }}>{period}</Typography>
        )}
        {!editing && link && !isKpi && (
          <Tooltip title={t('pages.dashboard.builder.open_section')}>
            <IconButton size="small" onClick={() => navigate(link.to, { state: link.state })} sx={{ p: 0.25 }}>
              <OpenInNewIcon sx={{ fontSize: 15 }} />
            </IconButton>
          </Tooltip>
        )}
        {editing && (
          <>
            <Tooltip title={t('pages.dashboard.builder.edit_widget')}>
              <IconButton size="small" onClick={onEdit} sx={{ p: 0.25 }}><EditOutlinedIcon sx={{ fontSize: 17 }} /></IconButton>
            </Tooltip>
            <IconButton size="small" onClick={e => setMenu(e.currentTarget)} sx={{ p: 0.25 }}><MoreVertIcon sx={{ fontSize: 17 }} /></IconButton>
          </>
        )}
      </Stack>
      <Box sx={{ flex: 1, minHeight: 0, pt: isKpi ? 0.25 : 0.75, pointerEvents: editing ? 'none' : 'auto' }}>
        {body()}
      </Box>
      <Menu anchorEl={menu} open={!!menu} onClose={() => setMenu(null)}>
        <Box sx={{ px: 2, pt: 0.5, pb: 1 }}>
          <Typography variant="caption" color="text.secondary">{t('pages.dashboard.builder.width')}</Typography>
          <ToggleButtonGroup
            size="small" exclusive value={widget.size.w} sx={{ display: 'flex', mt: 0.5 }}
            onChange={(_e, w) => w && onResize?.({ ...widget.size, w })}
          >
            {WIDTHS.map(w => <ToggleButton key={w} value={w} sx={{ flex: 1, py: 0.25 }}>{t(`pages.dashboard.builder.width_${w}`)}</ToggleButton>)}
          </ToggleButtonGroup>
          <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 1 }}>{t('pages.dashboard.builder.height')}</Typography>
          <ToggleButtonGroup
            size="small" exclusive value={widget.size.h} sx={{ display: 'flex', mt: 0.5 }}
            onChange={(_e, h) => h && onResize?.({ ...widget.size, h })}
          >
            {[1, 2, 3, 4, 5, 6].map(h => <ToggleButton key={h} value={h} sx={{ flex: 1, py: 0.25 }}>{h}</ToggleButton>)}
          </ToggleButtonGroup>
        </Box>
        <Divider />
        <MenuItem onClick={() => { setMenu(null); onDuplicate?.(); }}>
          <ListItemIcon><ContentCopyIcon fontSize="small" /></ListItemIcon>
          <ListItemText>{t('pages.dashboard.builder.duplicate')}</ListItemText>
        </MenuItem>
        <MenuItem onClick={() => { setMenu(null); onRemove?.(); }} sx={{ color: 'error.main' }}>
          <ListItemIcon><DeleteOutlineIcon fontSize="small" color="error" /></ListItemIcon>
          <ListItemText>{t('pages.dashboard.builder.remove')}</ListItemText>
        </MenuItem>
      </Menu>
    </Paper>
  );
}
