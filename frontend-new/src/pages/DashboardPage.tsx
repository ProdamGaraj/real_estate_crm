// src/pages/DashboardPage.tsx
//
// Настраиваемый дашборд. У сотрудника несколько досок (вкладки), на каждой
// виджеты из каталога данных, доступного по его правам. Пока сотрудник
// ничего не менял, он видит доски по своей роли (шаблон компании или
// встроенные: «Панель руководителя», «Операционный вид», «Менеджер»,
// «Финансы», «Колл-центр»…) — они не сохраняются, поэтому правка шаблона
// администратором доходит до всех, кто свой дашборд не настраивал.
// Первая же правка сохраняет доски сотрудника на сервере.

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert, Box, Button, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Divider, FormControl,
  IconButton, ListItemIcon, ListItemText, Menu, MenuItem, Paper, Select, Stack, Tab, Tabs, TextField, Tooltip,
  Typography,
} from '@mui/material';
import AddIcon from '@mui/icons-material/Add';
import TuneIcon from '@mui/icons-material/Tune';
import CheckIcon from '@mui/icons-material/Check';
import MoreVertIcon from '@mui/icons-material/MoreVert';
import EditOutlinedIcon from '@mui/icons-material/EditOutlined';
import RestartAltIcon from '@mui/icons-material/RestartAlt';
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline';
import DashboardCustomizeIcon from '@mui/icons-material/DashboardCustomize';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import {
  getCatalog, getLayout, getPresetBoard, resetLayout, saveLayout, type Board, type Layout, type WidgetConfig,
} from '../api/dashboards';
import WidgetCard from '../components/dashboard/WidgetCard';
import WidgetEditor from '../components/dashboard/WidgetEditor';
import { AddBoardDialog, RenameDialog, TemplatesDialog } from '../components/dashboard/BoardDialogs';
import { GAP, ROW_HEIGHT, localized, newId } from '../components/dashboard/dashboardUtils';
import { useIsMobile, useIsTablet } from '../hooks/useMobile';

const ACTIVE_KEY = 'dashboard:activeBoard';

export default function DashboardPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const isMobile = useIsMobile();
  const isTablet = useIsTablet();
  const queryClient = useQueryClient();

  const catalogQuery = useQuery({
    queryKey: ['dashboard-catalog', lang],
    queryFn: () => getCatalog(lang),
    staleTime: 5 * 60_000,
  });
  const layoutQuery = useQuery({ queryKey: ['dashboard-layout'], queryFn: getLayout, staleTime: Infinity });

  const [boards, setBoards] = useState<Board[] | null>(null);
  const [active, setActive] = useState('');
  const [isDefault, setIsDefault] = useState(true);
  const [editing, setEditing] = useState(false);
  const [editor, setEditor] = useState<{ open: boolean; widget: WidgetConfig | null }>({ open: false, widget: null });
  const [addBoardOpen, setAddBoardOpen] = useState(false);
  const [renameOpen, setRenameOpen] = useState(false);
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [confirm, setConfirm] = useState<null | 'delete_board' | 'reset_all'>(null);
  const [menu, setMenu] = useState<HTMLElement | null>(null);
  const dragId = useRef<string | null>(null);
  const [dropTarget, setDropTarget] = useState<string | null>(null);

  const apply = useCallback((layout: Layout) => {
    setBoards(layout.boards);
    setIsDefault(layout.is_default);
    const remembered = localStorage.getItem(ACTIVE_KEY);
    const pick = layout.is_default && remembered && layout.boards.some(b => b.id === remembered) ? remembered : layout.active;
    setActive(pick || layout.boards[0]?.id || '');
  }, []);

  useEffect(() => {
    if (layoutQuery.data && boards === null) apply(layoutQuery.data);
  }, [layoutQuery.data, boards, apply]);

  // Сохранение с задержкой: перетаскивание и правки подряд — один запрос.
  // Несохранённое уходит и при уходе со страницы
  const [saveError, setSaveError] = useState(false);
  const pending = useRef<{ boards: Board[]; active: string } | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const flush = useCallback(() => {
    window.clearTimeout(timer.current);
    const payload = pending.current;
    if (!payload) return;
    pending.current = null;
    queryClient.setQueryData(['dashboard-layout'], { ...payload, is_default: false });
    saveLayout(payload).then(() => setSaveError(false)).catch(() => setSaveError(true));
  }, [queryClient]);
  useEffect(() => () => flush(), [flush]);

  const commit = (nextBoards: Board[], nextActive = active) => {
    setBoards(nextBoards);
    setActive(nextActive);
    setIsDefault(false);
    pending.current = { boards: nextBoards, active: nextActive };
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(flush, 600);
  };

  const reset = useMutation({
    mutationFn: resetLayout,
    onSuccess: layout => {
      pending.current = null;
      queryClient.setQueryData(['dashboard-layout'], layout);
      apply(layout);
      setEditing(false);
    },
  });

  const catalog = catalogQuery.data;
  if (catalogQuery.isLoading || layoutQuery.isLoading || (layoutQuery.data && boards === null)) {
    return <Box sx={{ p: 4, display: 'flex', justifyContent: 'center' }}><CircularProgress /></Box>;
  }
  if (catalogQuery.isError || layoutQuery.isError || !catalog || !boards) {
    return <Alert severity="error">{t('errors.load_data_error')}</Alert>;
  }

  const board = boards.find(b => b.id === active) || boards[0];
  const updateBoard = (patch: Partial<Board>) => commit(boards.map(b => (b.id === board.id ? { ...b, ...patch } : b)));
  const setWidgets = (widgets: WidgetConfig[]) => updateBoard({ widgets });

  const selectBoard = (id: string) => {
    setActive(id);
    if (isDefault) localStorage.setItem(ACTIVE_KEY, id);
    else commit(boards, id);
  };

  const saveWidget = (widget: WidgetConfig) => {
    const exists = board.widgets.some(w => w.id === widget.id);
    setWidgets(exists ? board.widgets.map(w => (w.id === widget.id ? widget : w)) : [...board.widgets, widget]);
    setEditor({ open: false, widget: null });
  };

  const moveWidget = (fromId: string, toId: string) => {
    if (fromId === toId) return;
    const list = [...board.widgets];
    const from = list.findIndex(w => w.id === fromId);
    const to = list.findIndex(w => w.id === toId);
    if (from < 0 || to < 0) return;
    const [item] = list.splice(from, 1);
    list.splice(to, 0, item);
    setWidgets(list);
  };

  const resetBoard = async () => {
    setMenu(null);
    if (!board.preset) return;
    const fresh = await getPresetBoard(board.preset);
    commit(boards.map(b => (b.id === board.id ? { ...fresh, id: b.id } : b)));
  };

  // Телефон: числа по два в ряд, графики во всю ширину; планшет — половины
  const span = (w: WidgetConfig) => {
    const kpi = w.type === 'metric' && w.chart === 'kpi';
    if (isMobile) return kpi ? 6 : 12;
    if (isTablet) return w.size.w <= 6 ? 6 : 12;
    return w.size.w;
  };

  return (
    <Box>
      <Stack direction={{ xs: 'column', md: 'row' }} alignItems={{ xs: 'stretch', md: 'center' }} spacing={1} sx={{ mb: 1.5 }}>
        <Stack direction="row" alignItems="center" sx={{ minWidth: 0, flex: 1 }}>
          <Typography variant={isMobile ? 'h5' : 'h4'} sx={{ mr: 2, flexShrink: 0 }}>{t('pages.dashboard.title')}</Typography>
          <Tabs value={board.id} onChange={(_e, id) => selectBoard(id)} variant="scrollable" scrollButtons="auto" sx={{ minHeight: 36, minWidth: 0 }}>
            {boards.map(b => (
              <Tab key={b.id} value={b.id} label={localized(b.title, lang)} sx={{ minHeight: 36, py: 0.5 }} />
            ))}
          </Tabs>
          <Tooltip title={t('pages.dashboard.builder.add_board')}>
            <IconButton size="small" onClick={() => setAddBoardOpen(true)} sx={{ ml: 0.5 }}><AddIcon fontSize="small" /></IconButton>
          </Tooltip>
        </Stack>
        <Stack direction="row" spacing={1} alignItems="center" sx={{ flexWrap: 'wrap', rowGap: 1 }}>
          <FormControl size="small" sx={{ minWidth: 160 }}>
            <Select value={board.period} onChange={e => updateBoard({ period: String(e.target.value) })}>
              {catalog.periods.map(p => <MenuItem key={p.key} value={p.key}>{p.title}</MenuItem>)}
            </Select>
          </FormControl>
          {board.period === 'custom' && (
            <>
              <TextField size="small" type="date" value={board.from || ''} onChange={e => updateBoard({ from: e.target.value })} sx={{ width: 150 }} />
              <TextField size="small" type="date" value={board.to || ''} onChange={e => updateBoard({ to: e.target.value })} sx={{ width: 150 }} />
            </>
          )}
          {catalog.projects.length > 1 && (
            <FormControl size="small" sx={{ minWidth: 160, maxWidth: 240 }}>
              <Select
                displayEmpty
                value={board.project === null ? '' : String(board.project)}
                onChange={e => updateBoard({ project: e.target.value ? Number(e.target.value) : null })}
              >
                <MenuItem value="">{t('pages.dashboard.builder.all_projects')}</MenuItem>
                {catalog.projects.map(p => <MenuItem key={p.id} value={String(p.id)}>{p.name}</MenuItem>)}
              </Select>
            </FormControl>
          )}
          <Button
            variant={editing ? 'contained' : 'outlined'}
            startIcon={editing ? <CheckIcon /> : <TuneIcon />}
            onClick={() => { if (editing) flush(); setEditing(!editing); }}
          >
            {editing ? t('pages.dashboard.builder.done') : t('pages.dashboard.builder.customize')}
          </Button>
          <IconButton onClick={e => setMenu(e.currentTarget)}><MoreVertIcon /></IconButton>
        </Stack>
      </Stack>

      {saveError && (
        <Alert severity="warning" onClose={() => setSaveError(false)} sx={{ mb: 1.5 }}>
          {t('pages.dashboard.builder.save_error')}
        </Alert>
      )}

      {editing && (
        <Paper variant="outlined" sx={{ p: 1, px: 1.5, mb: 1.5, display: 'flex', alignItems: 'center', gap: 1.5, flexWrap: 'wrap', bgcolor: 'action.hover' }}>
          <Button variant="contained" size="small" startIcon={<AddIcon />} onClick={() => setEditor({ open: true, widget: null })}>
            {t('pages.dashboard.builder.add_widget')}
          </Button>
          <Typography variant="body2" color="text.secondary" sx={{ flex: 1 }}>{t('pages.dashboard.builder.editing_hint')}</Typography>
        </Paper>
      )}

      {board.widgets.length === 0 ? (
        <Paper variant="outlined" sx={{ p: 4, textAlign: 'center' }}>
          <DashboardCustomizeIcon sx={{ fontSize: 40, color: 'text.disabled' }} />
          <Typography color="text.secondary" sx={{ my: 1 }}>{t('pages.dashboard.builder.empty_board_hint')}</Typography>
          <Button variant="contained" startIcon={<AddIcon />} onClick={() => { setEditing(true); setEditor({ open: true, widget: null }); }}>
            {t('pages.dashboard.builder.add_widget')}
          </Button>
        </Paper>
      ) : (
        <Box sx={{
          display: 'grid', gridTemplateColumns: 'repeat(12, minmax(0, 1fr))', gridAutoRows: `${ROW_HEIGHT}px`,
          gap: `${GAP}px`, gridAutoFlow: 'row dense', pb: 2,
        }}>
          {board.widgets.map(widget => (
            <Box
              key={widget.id}
              draggable={editing}
              onDragStart={e => { dragId.current = widget.id; e.dataTransfer.effectAllowed = 'move'; }}
              onDragOver={e => { if (dragId.current) { e.preventDefault(); setDropTarget(widget.id); } }}
              onDragLeave={() => setDropTarget(prev => (prev === widget.id ? null : prev))}
              onDrop={e => { e.preventDefault(); if (dragId.current) moveWidget(dragId.current, widget.id); dragId.current = null; setDropTarget(null); }}
              onDragEnd={() => { dragId.current = null; setDropTarget(null); }}
              sx={{
                gridColumn: `span ${span(widget)}`, gridRow: `span ${widget.size.h}`, minWidth: 0,
                outline: dropTarget === widget.id && dragId.current !== widget.id ? '2px solid' : 'none',
                outlineColor: 'primary.main', borderRadius: 1,
              }}
            >
              <WidgetCard
                widget={widget}
                board={board}
                catalog={catalog}
                editing={editing}
                onEdit={() => setEditor({ open: true, widget })}
                onRemove={() => setWidgets(board.widgets.filter(w => w.id !== widget.id))}
                onDuplicate={() => {
                  const index = board.widgets.findIndex(w => w.id === widget.id);
                  const list = [...board.widgets];
                  list.splice(index + 1, 0, { ...widget, id: newId() });
                  setWidgets(list);
                }}
                onResize={size => setWidgets(board.widgets.map(w => (w.id === widget.id ? { ...w, size } : w)))}
              />
            </Box>
          ))}
        </Box>
      )}

      <Menu anchorEl={menu} open={!!menu} onClose={() => setMenu(null)}>
        <MenuItem onClick={() => { setMenu(null); setRenameOpen(true); }}>
          <ListItemIcon><EditOutlinedIcon fontSize="small" /></ListItemIcon>
          <ListItemText>{t('pages.dashboard.builder.rename_board')}</ListItemText>
        </MenuItem>
        <MenuItem onClick={() => { setMenu(null); setAddBoardOpen(true); }}>
          <ListItemIcon><AddIcon fontSize="small" /></ListItemIcon>
          <ListItemText>{t('pages.dashboard.builder.add_board')}</ListItemText>
        </MenuItem>
        {board.preset && catalog.presets.some(p => p.key === board.preset) && (
          <MenuItem onClick={resetBoard}>
            <ListItemIcon><RestartAltIcon fontSize="small" /></ListItemIcon>
            <ListItemText>{t('pages.dashboard.builder.reset_board')}</ListItemText>
          </MenuItem>
        )}
        {catalog.can_manage_templates && (
          <MenuItem onClick={() => { setMenu(null); setTemplatesOpen(true); }}>
            <ListItemIcon><DashboardCustomizeIcon fontSize="small" /></ListItemIcon>
            <ListItemText>{t('pages.dashboard.builder.company_templates')}</ListItemText>
          </MenuItem>
        )}
        <Divider />
        {boards.length > 1 && (
          <MenuItem onClick={() => { setMenu(null); setConfirm('delete_board'); }} sx={{ color: 'error.main' }}>
            <ListItemIcon><DeleteOutlineIcon fontSize="small" color="error" /></ListItemIcon>
            <ListItemText>{t('pages.dashboard.builder.delete_board')}</ListItemText>
          </MenuItem>
        )}
        {!isDefault && (
          <MenuItem onClick={() => { setMenu(null); setConfirm('reset_all'); }}>
            <ListItemIcon><RestartAltIcon fontSize="small" /></ListItemIcon>
            <ListItemText>{t('pages.dashboard.builder.reset_all')}</ListItemText>
          </MenuItem>
        )}
      </Menu>

      <WidgetEditor
        open={editor.open}
        initial={editor.widget}
        board={board}
        catalog={catalog}
        onClose={() => setEditor({ open: false, widget: null })}
        onSave={saveWidget}
      />
      <AddBoardDialog
        open={addBoardOpen}
        catalog={catalog}
        onClose={() => setAddBoardOpen(false)}
        onAdd={newBoard => {
          setAddBoardOpen(false);
          commit([...boards, newBoard], newBoard.id);
          if (!newBoard.widgets.length) setEditing(true);
        }}
      />
      <RenameDialog
        open={renameOpen}
        value={localized(board.title, lang)}
        onClose={() => setRenameOpen(false)}
        onSave={title => { setRenameOpen(false); updateBoard({ title }); }}
      />
      <TemplatesDialog open={templatesOpen} catalog={catalog} board={board} onClose={() => setTemplatesOpen(false)} />
      <Dialog open={!!confirm} onClose={() => setConfirm(null)} maxWidth="xs" fullWidth>
        <DialogTitle>
          {confirm === 'delete_board' ? t('pages.dashboard.builder.delete_board') : t('pages.dashboard.builder.reset_all')}
        </DialogTitle>
        <DialogContent>
          <Typography variant="body2">
            {confirm === 'delete_board'
              ? t('pages.dashboard.builder.delete_board_confirm', { name: localized(board.title, lang) })
              : t('pages.dashboard.builder.reset_all_confirm')}
          </Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirm(null)}>{t('common.cancel')}</Button>
          <Button
            color="error" variant="contained"
            onClick={() => {
              if (confirm === 'delete_board') {
                const rest = boards.filter(b => b.id !== board.id);
                commit(rest, rest[0].id);
              } else {
                reset.mutate();
              }
              setConfirm(null);
            }}
          >
            {confirm === 'delete_board' ? t('common.delete') : t('common.reset')}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
}
