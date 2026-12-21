// src/components/dashboard/WidgetEditor.tsx
//
// Окно настройки виджета: источник → показатели → разрез → вид графика,
// период, отборы и размер. Справа — живой предпросмотр на настоящих
// данных, поэтому сотрудник видит результат, пока настраивает.
// Список источников и показателей приходит с сервера уже с учётом прав.

import { useMemo, useState } from 'react';
import {
  Autocomplete, Box, Button, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle, FormControl,
  FormControlLabel, InputLabel, ListItemText, ListSubheader, MenuItem, Select, Stack, Switch, TextField,
  ToggleButton, ToggleButtonGroup, Tooltip, Typography,
} from '@mui/material';
import NumbersIcon from '@mui/icons-material/Numbers';
import SpeedIcon from '@mui/icons-material/Speed';
import BarChartIcon from '@mui/icons-material/BarChart';
import AlignHorizontalLeftIcon from '@mui/icons-material/AlignHorizontalLeft';
import ShowChartIcon from '@mui/icons-material/ShowChart';
import AreaChartIcon from '@mui/icons-material/AreaChart';
import PieChartIcon from '@mui/icons-material/PieChart';
import DonutLargeIcon from '@mui/icons-material/DonutLarge';
import LinearScaleIcon from '@mui/icons-material/LinearScale';
import GridViewIcon from '@mui/icons-material/GridView';
import TableChartIcon from '@mui/icons-material/TableChart';
import { useTranslation } from 'react-i18next';
import type {
  Board, Catalog, FilterValue, ListWidgetConfig, MetricChart, MetricWidget, WidgetConfig,
} from '../../api/dashboards';
import { useIsMobile } from '../../hooks/useMobile';
import WidgetCard from './WidgetCard';
import { WIDTHS, allowedCharts, cardHeight, localized, newMetricWidget, widgetTitle } from './dashboardUtils';

const CHART_ICONS: Record<MetricChart, React.ReactElement> = {
  kpi: <NumbersIcon />, gauge: <SpeedIcon />, bar: <BarChartIcon />, hbar: <AlignHorizontalLeftIcon />,
  line: <ShowChartIcon />, area: <AreaChartIcon />, pie: <PieChartIcon />, donut: <DonutLargeIcon />,
  progress: <LinearScaleIcon />, tiles: <GridViewIcon />, table: <TableChartIcon />,
};
const PLAN_PERIODS = ['month', 'prev_month', 'quarter', 'year'];

function defaultSize(chart: string): WidgetConfig['size'] {
  return chart === 'kpi' ? { w: 3, h: 1 } : { w: 6, h: 3 };
}

interface WidgetEditorProps {
  open: boolean;
  initial: WidgetConfig | null;
  board: Board;
  catalog: Catalog;
  onClose: () => void;
  onSave: (widget: WidgetConfig) => void;
}

export default function WidgetEditor(props: WidgetEditorProps) {
  // Окно монтируется заново при каждом открытии — черновик начинается с исходного виджета
  if (!props.open) return null;
  return <EditorBody {...props} />;
}

function EditorBody({ initial, board, catalog, onClose, onSave }: WidgetEditorProps) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const isMobile = useIsMobile();
  const [draft, setDraft] = useState<WidgetConfig>(() => initial ?? newMetricWidget(catalog.datasets[0]));
  const dataset = draft.type === 'metric' ? catalog.datasets.find(d => d.key === draft.dataset) : undefined;
  const listMeta = draft.type === 'list' ? catalog.lists.find(l => l.key === draft.list) : undefined;
  const sections = useMemo(() => catalog.sections.filter(s =>
    catalog.datasets.some(d => d.section === s.key) || catalog.lists.some(l => l.section === s.key)), [catalog]);

  const setMetric = (patch: Partial<MetricWidget>) => {
    setDraft(prev => {
      if (prev.type !== 'metric') return prev;
      const next = { ...prev, ...patch };
      const ds = catalog.datasets.find(d => d.key === next.dataset);
      if (next.split && next.measures.length > 1) next.measures = next.measures.slice(0, 1);
      if (!next.group_by) next.split = null;
      const charts = allowedCharts(ds, next.measures, next.group_by, next.split);
      if (!charts.includes(next.chart)) {
        const chart = charts[0];
        if ((chart === 'kpi') !== (next.chart === 'kpi')) next.size = defaultSize(chart);
        next.chart = chart;
      }
      return next;
    });
  };

  const chooseSource = (value: string) => {
    const [type, key] = value.split(':');
    if (type === 'list') {
      const meta = catalog.lists.find(l => l.key === key)!;
      const options: Record<string, FilterValue> = {};
      Object.entries(meta.options).forEach(([name, choices]) => { options[name] = choices[0]?.value ?? null; });
      const widget: ListWidgetConfig = {
        id: draft.id, type: 'list', list: key, title: '', mine: meta.mine_default, limit: 8, period: '',
        options, size: meta.chart === 'table' ? { w: 12, h: 4 } : { w: 6, h: 3 },
      };
      setDraft(widget);
      return;
    }
    const ds = catalog.datasets.find(d => d.key === key)!;
    setDraft({ ...newMetricWidget(ds), id: draft.id });
  };

  const setChart = (chart: MetricChart) => {
    if (draft.type !== 'metric') return;
    const resize = (chart === 'kpi') !== (draft.chart === 'kpi');
    setDraft({ ...draft, chart, size: resize ? defaultSize(chart) : draft.size });
  };

  const sourceValue = draft.type === 'list' ? `list:${draft.list}` : `metric:${draft.dataset}`;
  const sourceDescription = draft.type === 'list' ? listMeta?.description : dataset?.description;
  const charts = draft.type === 'metric' ? allowedCharts(dataset, draft.measures, draft.group_by, draft.split) : [];
  const groupDimension = draft.type === 'metric' ? dataset?.dimensions.find(d => d.key === draft.group_by) : undefined;
  const previewHeight = Math.min(cardHeight(draft.size.h), 480);

  const periodSelect = (value: string, allowed: string[] | null, onChange: (v: string) => void, boardLabel = true) => (
    <FormControl size="small" fullWidth>
      <InputLabel shrink>{t('pages.dashboard.builder.period')}</InputLabel>
      <Select label={t('pages.dashboard.builder.period')} value={value} displayEmpty notched
        onChange={e => onChange(String(e.target.value))}>
        {boardLabel && <MenuItem value="">{t('pages.dashboard.builder.board_period')}</MenuItem>}
        {catalog.periods.filter(p => !allowed || allowed.includes(p.key)).map(p => (
          <MenuItem key={p.key} value={p.key}>{p.title}</MenuItem>
        ))}
      </Select>
    </FormControl>
  );

  const customDates = (from: string | null | undefined, to: string | null | undefined, onChange: (f: string, t: string) => void) => (
    <Stack direction="row" spacing={1}>
      <TextField size="small" type="date" fullWidth label={t('pages.dashboard.builder.from')} InputLabelProps={{ shrink: true }}
        value={from || ''} onChange={e => onChange(e.target.value, to || '')} />
      <TextField size="small" type="date" fullWidth label={t('pages.dashboard.builder.to')} InputLabelProps={{ shrink: true }}
        value={to || ''} onChange={e => onChange(from || '', e.target.value)} />
    </Stack>
  );

  const sizeControls = (
    <Box>
      <Typography variant="caption" color="text.secondary">{t('pages.dashboard.builder.size')}</Typography>
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} sx={{ mt: 0.5 }}>
        <ToggleButtonGroup size="small" exclusive value={draft.size.w}
          onChange={(_e, w) => w && setDraft({ ...draft, size: { ...draft.size, w } })}>
          {WIDTHS.map(w => <ToggleButton key={w} value={w} sx={{ px: 1 }}>{t(`pages.dashboard.builder.width_${w}`)}</ToggleButton>)}
        </ToggleButtonGroup>
        <ToggleButtonGroup size="small" exclusive value={draft.size.h}
          onChange={(_e, h) => h && setDraft({ ...draft, size: { ...draft.size, h } })}>
          {[1, 2, 3, 4, 5, 6].map(h => <ToggleButton key={h} value={h} sx={{ px: 1.25 }}>{h}</ToggleButton>)}
        </ToggleButtonGroup>
      </Stack>
    </Box>
  );

  return (
    <Dialog open onClose={onClose} maxWidth="lg" fullWidth fullScreen={isMobile}>
      <DialogTitle sx={{ pb: 1 }}>{initial ? t('pages.dashboard.builder.edit_widget') : t('pages.dashboard.builder.add_widget')}</DialogTitle>
      <DialogContent dividers sx={{ display: 'flex', gap: 3, flexDirection: { xs: 'column', md: 'row' }, p: 2 }}>
        <Stack spacing={2} sx={{ width: { xs: '100%', md: 400 }, flexShrink: 0 }}>
          <FormControl size="small" fullWidth>
            <InputLabel>{t('pages.dashboard.builder.source')}</InputLabel>
            <Select label={t('pages.dashboard.builder.source')} value={sourceValue} onChange={e => chooseSource(String(e.target.value))}>
              {sections.flatMap(section => [
                <ListSubheader key={`h-${section.key}`}>{section.title}</ListSubheader>,
                ...catalog.datasets.filter(d => d.section === section.key).map(d => (
                  <MenuItem key={`metric:${d.key}`} value={`metric:${d.key}`}>{d.title}</MenuItem>
                )),
                ...catalog.lists.filter(l => l.section === section.key).map(l => (
                  <MenuItem key={`list:${l.key}`} value={`list:${l.key}`}>
                    <ListItemText primary={l.title} secondary={t('pages.dashboard.builder.ready_list')} sx={{ my: 0 }} />
                  </MenuItem>
                )),
              ])}
            </Select>
          </FormControl>
          {sourceDescription && (
            <Typography variant="caption" color="text.secondary" sx={{ mt: '-8px !important' }}>{sourceDescription}</Typography>
          )}

          {draft.type === 'metric' && dataset && (
            <>
              <FormControl size="small" fullWidth>
                <InputLabel>{t('pages.dashboard.builder.measures')}</InputLabel>
                <Select
                  multiple={!draft.split}
                  label={t('pages.dashboard.builder.measures')}
                  value={draft.split ? draft.measures[0] : draft.measures}
                  onChange={e => {
                    const value = e.target.value;
                    const list = Array.isArray(value) ? value : [value];
                    if (list.length) setMetric({ measures: list.slice(-4) as string[] });
                  }}
                  renderValue={selected => (
                    <Stack direction="row" spacing={0.5} sx={{ flexWrap: 'wrap', gap: 0.5 }}>
                      {(Array.isArray(selected) ? selected : [selected]).map(key => (
                        <Chip key={key} size="small" label={dataset.measures.find(m => m.key === key)?.title} />
                      ))}
                    </Stack>
                  )}
                >
                  {dataset.measures.map(m => (
                    <MenuItem key={m.key} value={m.key}>
                      {!draft.split && <Checkbox size="small" checked={draft.measures.includes(m.key)} sx={{ p: 0.5, mr: 1 }} />}
                      <ListItemText primary={m.title} />
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
              {draft.measures.length > 1 && draft.chart === 'kpi' && (
                <Typography variant="caption" color="text.secondary" sx={{ mt: '-8px !important' }}>
                  {t('pages.dashboard.builder.kpi_secondary')}
                </Typography>
              )}

              {/* Друг под другом: рядом в половине колонки «Без разбивки — одно число» обрезалось */}
              <Stack spacing={2}>
                <FormControl size="small" fullWidth>
                  <InputLabel shrink>{t('pages.dashboard.builder.group_by')}</InputLabel>
                  <Select label={t('pages.dashboard.builder.group_by')} value={draft.group_by || ''} displayEmpty notched
                    onChange={e => setMetric({ group_by: String(e.target.value) || null })}>
                    <MenuItem value="">{t('pages.dashboard.builder.no_grouping')}</MenuItem>
                    {dataset.dimensions.map(d => <MenuItem key={d.key} value={d.key}>{d.title}</MenuItem>)}
                  </Select>
                </FormControl>
                <FormControl size="small" fullWidth disabled={!draft.group_by}>
                  <InputLabel shrink>{t('pages.dashboard.builder.split')}</InputLabel>
                  <Select label={t('pages.dashboard.builder.split')} value={draft.split || ''} displayEmpty notched
                    onChange={e => setMetric({ split: String(e.target.value) || null })}>
                    <MenuItem value="">{t('pages.dashboard.builder.no_split')}</MenuItem>
                    {dataset.dimensions.filter(d => d.key !== draft.group_by).map(d => (
                      <MenuItem key={d.key} value={d.key}>{d.title}</MenuItem>
                    ))}
                  </Select>
                </FormControl>
              </Stack>

              <Box>
                <Typography variant="caption" color="text.secondary">{t('pages.dashboard.builder.chart')}</Typography>
                <ToggleButtonGroup size="small" exclusive value={draft.chart} onChange={(_e, c) => c && setChart(c)}
                  sx={{ display: 'flex', flexWrap: 'wrap', mt: 0.5 }}>
                  {charts.map(c => (
                    <Tooltip key={c} title={t(`pages.dashboard.builder.chart_${c}`)}>
                      <ToggleButton value={c} sx={{ px: 1.25 }}>{CHART_ICONS[c]}</ToggleButton>
                    </Tooltip>
                  ))}
                </ToggleButtonGroup>
                <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 0.5 }}>
                  {t(`pages.dashboard.builder.chart_${draft.chart}`)}
                </Typography>
              </Box>

              {(draft.split || draft.measures.length > 1) && ['bar', 'hbar', 'area'].includes(draft.chart) && (
                <FormControlLabel
                  control={<Switch size="small" checked={draft.stacked} onChange={e => setMetric({ stacked: e.target.checked })} />}
                  label={t('pages.dashboard.builder.stacked')}
                />
              )}

              {groupDimension?.kind === 'category' && (
                <Stack direction="row" spacing={1}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('pages.dashboard.builder.limit')}</InputLabel>
                    <Select label={t('pages.dashboard.builder.limit')} value={draft.limit}
                      onChange={e => setMetric({ limit: Number(e.target.value) })}>
                      {[5, 8, 10, 15, 20, 30, 50].map(n => <MenuItem key={n} value={n}>{n}</MenuItem>)}
                    </Select>
                  </FormControl>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('pages.dashboard.builder.sort')}</InputLabel>
                    <Select label={t('pages.dashboard.builder.sort')} value={draft.sort}
                      onChange={e => setMetric({ sort: e.target.value as MetricWidget['sort'] })}>
                      {(['auto', 'value', 'label'] as const).map(s => (
                        <MenuItem key={s} value={s}>{t(`pages.dashboard.builder.sort_${s}`)}</MenuItem>
                      ))}
                    </Select>
                  </FormControl>
                </Stack>
              )}

              {!dataset.snapshot && (
                <>
                  <Stack direction="row" spacing={1}>
                    {periodSelect(draft.period, null, v => setMetric({ period: v }))}
                    {dataset.date_fields.length > 1 && (
                      <FormControl size="small" fullWidth>
                        <InputLabel>{t('pages.dashboard.builder.date_field')}</InputLabel>
                        <Select label={t('pages.dashboard.builder.date_field')} value={draft.date_field || ''}
                          onChange={e => setMetric({ date_field: String(e.target.value) })}>
                          {dataset.date_fields.map(d => <MenuItem key={d.key} value={d.key}>{d.title}</MenuItem>)}
                        </Select>
                      </FormControl>
                    )}
                  </Stack>
                  {draft.period === 'custom' && customDates(draft.from, draft.to, (from, to) => setMetric({ from, to }))}
                </>
              )}
              {dataset.snapshot && (
                <Typography variant="caption" color="text.secondary">{t('pages.dashboard.builder.snapshot_hint')}</Typography>
              )}

              {dataset.dimensions.filter(d => d.filterable).map(dim => (
                <Autocomplete
                  key={dim.key}
                  multiple size="small"
                  options={dim.choices || []}
                  getOptionLabel={o => o.label}
                  isOptionEqualToValue={(a, b) => a.value === b.value}
                  value={(dim.choices || []).filter(c => (draft.where[dim.key] || []).includes(c.value))}
                  onChange={(_e, value) => {
                    const where = { ...draft.where };
                    if (value.length) where[dim.key] = value.map(v => v.value);
                    else delete where[dim.key];
                    setMetric({ where });
                  }}
                  renderInput={params => (
                    <TextField {...params} label={`${t('pages.dashboard.builder.filter')}: ${dim.title.toLowerCase()}`}
                      placeholder={draft.where[dim.key]?.length ? '' : t('pages.dashboard.builder.any')} />
                  )}
                />
              ))}

              {dataset.owner_title && (
                <FormControlLabel
                  control={<Switch size="small" checked={draft.mine} onChange={e => setMetric({ mine: e.target.checked })} />}
                  label={t('pages.dashboard.builder.mine', { who: dataset.owner_title.toLowerCase() })}
                />
              )}
            </>
          )}

          {draft.type === 'list' && listMeta && (
            <>
              {Object.entries(listMeta.options).map(([name, choices]) => (
                <FormControl key={name} size="small" fullWidth>
                  <InputLabel>{t(`pages.dashboard.builder.option_${name}`)}</InputLabel>
                  <Select label={t(`pages.dashboard.builder.option_${name}`)} value={String(draft.options[name])}
                    onChange={e => {
                      const choice = choices.find(c => String(c.value) === e.target.value);
                      setDraft({ ...draft, options: { ...draft.options, [name]: choice ? choice.value : null } });
                    }}>
                    {choices.map(c => <MenuItem key={String(c.value)} value={String(c.value)}>{c.label}</MenuItem>)}
                  </Select>
                </FormControl>
              ))}
              {listMeta.has_period && (
                <>
                  {periodSelect(draft.period, listMeta.key === 'plan_fact' ? PLAN_PERIODS : null,
                    v => setDraft({ ...draft, period: v }), listMeta.key === 'plan_fact')}
                  {draft.period === 'custom' && customDates(draft.from, draft.to, (from, to) => setDraft({ ...draft, from, to }))}
                </>
              )}
              {listMeta.chart !== 'plan_fact' && (
                <FormControl size="small" fullWidth>
                  <InputLabel>{t('pages.dashboard.builder.rows')}</InputLabel>
                  <Select label={t('pages.dashboard.builder.rows')} value={draft.limit}
                    onChange={e => setDraft({ ...draft, limit: Number(e.target.value) })}>
                    {[5, 8, 10, 15, 20, 30].map(n => <MenuItem key={n} value={n}>{n}</MenuItem>)}
                  </Select>
                </FormControl>
              )}
              {listMeta.has_mine && (
                <FormControlLabel
                  control={<Switch size="small" checked={draft.mine} onChange={e => setDraft({ ...draft, mine: e.target.checked })} />}
                  label={t('pages.dashboard.builder.only_mine')}
                />
              )}
            </>
          )}

          <TextField
            size="small" fullWidth label={t('pages.dashboard.builder.title')}
            value={localized(draft.title, lang)}
            placeholder={widgetTitle({ ...draft, title: '' }, catalog, lang)}
            InputLabelProps={{ shrink: true }}
            onChange={e => setDraft({ ...draft, title: e.target.value })}
          />
          {sizeControls}
        </Stack>

        <Box sx={{ flex: 1, minWidth: 0, bgcolor: 'action.hover', borderRadius: 2, p: 2, alignSelf: 'stretch' }}>
          <Typography variant="caption" color="text.secondary" component="div" sx={{ mb: 1 }}>
            {t('pages.dashboard.builder.preview')}
          </Typography>
          <Box sx={{ width: `${Math.max(draft.size.w / 12 * 100, 45)}%`, maxWidth: '100%' }}>
            <WidgetCard widget={draft} board={board} catalog={catalog} fixedHeight={previewHeight} />
          </Box>
        </Box>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t('common.cancel')}</Button>
        <Button variant="contained" onClick={() => onSave(draft)}>{t('common.save')}</Button>
      </DialogActions>
    </Dialog>
  );
}
