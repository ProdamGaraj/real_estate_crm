// src/components/dashboard/BoardDialogs.tsx
//
// Окна досок: добавить доску (встроенную по роли, шаблон компании или
// пустую), переименовать и шаблоны компании для ролей.

import { useState } from 'react';
import {
  Alert, Autocomplete, Box, Button, Card, CardActionArea, CardContent, Chip, Dialog, DialogActions, DialogContent,
  DialogTitle, Divider, IconButton, Stack, TextField, Tooltip, Typography,
} from '@mui/material';
import AddIcon from '@mui/icons-material/Add';
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline';
import SyncIcon from '@mui/icons-material/Sync';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import {
  createTemplate, deleteTemplate, getPresetBoard, updateTemplate, type Board, type Catalog,
} from '../../api/dashboards';
import { localized, newId } from './dashboardUtils';

export function AddBoardDialog({ open, catalog, onClose, onAdd }: {
  open: boolean; catalog: Catalog; onClose: () => void; onAdd: (board: Board) => void;
}) {
  const { t } = useTranslation();
  const [loading, setLoading] = useState<string | null>(null);
  const [error, setError] = useState(false);

  const addPreset = async (key: string) => {
    setLoading(key);
    setError(false);
    try {
      onAdd(await getPresetBoard(key));
    } catch {
      setError(true);
    } finally {
      setLoading(null);
    }
  };

  const option = (key: string, title: string, description: string, meta: string, onClick: () => void) => (
    <Card key={key} variant="outlined" sx={{ opacity: loading && loading !== key ? 0.5 : 1 }}>
      <CardActionArea onClick={onClick} disabled={!!loading} sx={{ height: '100%' }}>
        <CardContent sx={{ p: 1.5 }}>
          <Typography variant="subtitle2" fontWeight={700}>{title}</Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>{description}</Typography>
          {meta && <Typography variant="caption" color="text.disabled">{meta}</Typography>}
        </CardContent>
      </CardActionArea>
    </Card>
  );
  const grid = { display: 'grid', gap: 1.5, gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr', md: '1fr 1fr 1fr' } };

  return (
    <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth>
      <DialogTitle>{t('pages.dashboard.builder.add_board')}</DialogTitle>
      <DialogContent dividers>
        {error && <Alert severity="error" sx={{ mb: 2 }}>{t('pages.dashboard.builder.load_error')}</Alert>}
        <Typography variant="overline" color="text.secondary">{t('pages.dashboard.builder.presets')}</Typography>
        <Box sx={grid}>
          {catalog.presets.map(p => option(
            p.key, p.title, p.description, t('pages.dashboard.builder.widgets_count', { count: p.widgets }),
            () => addPreset(p.key),
          ))}
        </Box>
        {catalog.templates.length > 0 && (
          <>
            <Typography variant="overline" color="text.secondary" component="div" sx={{ mt: 2 }}>
              {t('pages.dashboard.builder.company_templates')}
            </Typography>
            <Box sx={grid}>
              {catalog.templates.map(tpl => option(
                `tpl-${tpl.id}`, tpl.name, '', t('pages.dashboard.builder.widgets_count', { count: tpl.board.widgets.length }),
                () => onAdd({ ...tpl.board, id: newId('b'), title: tpl.name }),
              ))}
            </Box>
          </>
        )}
        <Typography variant="overline" color="text.secondary" component="div" sx={{ mt: 2 }}>
          {t('pages.dashboard.builder.from_scratch')}
        </Typography>
        <Box sx={grid}>
          {option('empty', t('pages.dashboard.builder.empty_board'), t('pages.dashboard.builder.empty_board_hint'), '',
            () => onAdd({
              id: newId('b'), title: t('pages.dashboard.builder.new_board'), preset: '', period: 'month',
              project: null, widgets: [],
            }))}
        </Box>
      </DialogContent>
      <DialogActions><Button onClick={onClose}>{t('common.cancel')}</Button></DialogActions>
    </Dialog>
  );
}

export function RenameDialog({ open, value, onClose, onSave }: {
  open: boolean; value: string; onClose: () => void; onSave: (value: string) => void;
}) {
  const { t } = useTranslation();
  const [text, setText] = useState(value);
  return (
    <Dialog open={open} onClose={onClose} maxWidth="xs" fullWidth TransitionProps={{ onEnter: () => setText(value) }}>
      <DialogTitle>{t('pages.dashboard.builder.rename_board')}</DialogTitle>
      <DialogContent>
        <TextField autoFocus fullWidth size="small" sx={{ mt: 1 }} value={text} onChange={e => setText(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter' && text.trim()) onSave(text.trim()); }} />
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t('common.cancel')}</Button>
        <Button variant="contained" disabled={!text.trim()} onClick={() => onSave(text.trim())}>{t('common.save')}</Button>
      </DialogActions>
    </Dialog>
  );
}

/**
 * Шаблоны компании: текущая доска сохраняется образцом и назначается ролям.
 * Сотрудник с такой ролью, ещё не настраивавший дашборд, видит её сразу.
 */
export function TemplatesDialog({ open, catalog, board, onClose }: {
  open: boolean; catalog: Catalog; board: Board; onClose: () => void;
}) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [name, setName] = useState('');
  const [roles, setRoles] = useState<number[]>([]);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['dashboard-catalog'] });
  const create = useMutation({
    mutationFn: () => createTemplate({ name: name.trim(), board, roles }),
    onSuccess: () => { setName(''); setRoles([]); refresh(); },
  });
  const update = useMutation({
    mutationFn: ({ id, payload }: { id: number; payload: Parameters<typeof updateTemplate>[1] }) => updateTemplate(id, payload),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: (id: number) => deleteTemplate(id), onSuccess: refresh });
  const roleOptions = catalog.roles;
  const rolePicker = (value: number[], onChange: (ids: number[]) => void) => (
    <Autocomplete
      multiple size="small" options={roleOptions} getOptionLabel={o => o.name}
      value={roleOptions.filter(r => value.includes(r.id))}
      isOptionEqualToValue={(a, b) => a.id === b.id}
      onChange={(_e, v) => onChange(v.map(r => r.id))}
      renderTags={(value, getTagProps) => value.map((option, index) => (
        <Chip size="small" label={option.name} {...getTagProps({ index })} key={option.id} />
      ))}
      renderInput={params => <TextField {...params} label={t('pages.dashboard.builder.template_roles')} />}
    />
  );

  return (
    <Dialog open={open} onClose={onClose} maxWidth="sm" fullWidth
      TransitionProps={{ onEnter: () => setName(localized(board.title, i18n.language)) }}>
      <DialogTitle>{t('pages.dashboard.builder.company_templates')}</DialogTitle>
      <DialogContent dividers>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t('pages.dashboard.builder.templates_hint')}</Typography>
        <Stack spacing={1.5}>
          <Typography variant="subtitle2">{t('pages.dashboard.builder.save_board_as_template')}</Typography>
          <TextField size="small" label={t('pages.dashboard.builder.template_name')} value={name} onChange={e => setName(e.target.value)} />
          {rolePicker(roles, setRoles)}
          <Box>
            <Button variant="contained" startIcon={<AddIcon />} disabled={!name.trim() || !board.widgets.length || create.isPending}
              onClick={() => create.mutate()}>
              {t('pages.dashboard.builder.save_template')}
            </Button>
          </Box>
        </Stack>
        {catalog.templates.length > 0 && <Divider sx={{ my: 2 }} />}
        <Stack spacing={2}>
          {catalog.templates.map(tpl => (
            <Box key={tpl.id}>
              <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
                <Typography variant="subtitle2" sx={{ flex: 1 }}>{tpl.name}</Typography>
                <Typography variant="caption" color="text.secondary">
                  {t('pages.dashboard.builder.widgets_count', { count: tpl.widgets_total })}
                </Typography>
                <Tooltip title={t('pages.dashboard.builder.template_update')}>
                  <IconButton size="small" onClick={() => update.mutate({ id: tpl.id, payload: { board } })}>
                    <SyncIcon fontSize="small" />
                  </IconButton>
                </Tooltip>
                <Tooltip title={t('common.delete')}>
                  <IconButton size="small" color="error" onClick={() => remove.mutate(tpl.id)}><DeleteOutlineIcon fontSize="small" /></IconButton>
                </Tooltip>
              </Stack>
              {rolePicker(tpl.roles, ids => update.mutate({ id: tpl.id, payload: { roles: ids } }))}
            </Box>
          ))}
        </Stack>
      </DialogContent>
      <DialogActions><Button onClick={onClose}>{t('common.close')}</Button></DialogActions>
    </Dialog>
  );
}
