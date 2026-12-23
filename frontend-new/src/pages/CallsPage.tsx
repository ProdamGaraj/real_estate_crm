import { useMemo, useState } from 'react';
import {
  Box, Chip, FormControl, Grid, InputLabel,
  MenuItem, Paper, Select, Stack, TextField, Tooltip, Typography,
} from '@mui/material';
import CallMadeIcon from '@mui/icons-material/CallMade';
import CallReceivedIcon from '@mui/icons-material/CallReceived';
import MicIcon from '@mui/icons-material/Mic';
import { useQuery, keepPreviousData } from '@tanstack/react-query';
import { useForm, Controller } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import type { GridColDef } from '@mui/x-data-grid';

import ResponsiveDataView from '../components/common/ResponsiveDataView';
import type { MobileCardField } from '../components/common/MobileCardList';
import CallDetailModal from '../components/calls/CallDetailModal';
import { useDebouncedWatch } from '../hooks/useDebounce';
import FilterBar from '../components/common/FilterBar';
import ExportButton from '../components/common/ExportButton';
import { asDate, buildChips, byId } from '../utils/filterChips';
import PeopleFilter from '../components/common/PeopleFilter';
import { joinPeople, peopleNames, splitPeople, usePeopleOptions } from '../hooks/usePeopleOptions';
import {
  getCalls, getCallStats, getCallResults, formatDuration,
  type Call, type CallFilters, type CallResult,
} from '../api/calls';

/**
 * Раздел «Звонки».
 *
 * Сводка считается тем же набором фильтров, что и таблица, отдельным
 * запросом: иначе цифры наверху относились бы к одной выборке, а строки
 * ниже — к другой, и объяснить расхождение было бы нечем.
 *
 * Запись в таблице обозначена значком, но не проигрывается: право видеть
 * звонок и право слушать разговор выдаются раздельно, ссылка на файл
 * запрашивается только при открытии карточки.
 */

/** Плитка сводки: «Всего», «Состоялись», «Без ответа» и прочее */
function StatTile({ label, value }: { label: string; value: string | number }) {
  return (
    <Paper variant="outlined" sx={{ p: 1.5, height: '100%' }}>
      <Typography variant="caption" color="text.secondary" display="block">
        {label}
      </Typography>
      <Typography variant="h6">{value}</Typography>
    </Paper>
  );
}

export default function CallsPage() {
  const { t } = useTranslation();
  const [filters, setFilters] = useState<CallFilters>({});
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const { control, watch, reset, setValue } = useForm<CallFilters>({ defaultValues: {} });
  // Без задержки каждый набранный символ в поиске по номеру уходил бы
  // отдельным запросом и перерисовывал таблицу
  useDebouncedWatch(watch, (value) => setFilters(value as CallFilters));


  // Кружки сотрудников — из самих звонков, которые видит пользователь
  const people = usePeopleOptions('/calls/');

  const { data: results } = useQuery<CallResult[]>({
    queryKey: ['call-results'],
    queryFn: getCallResults,
    staleTime: 5 * 60 * 1000,
  });

  // Метки включённых отборов
  const filterChips = buildChips(filters as Record<string, unknown>, [
    { key: 'user', label: t('people.employees'), format: (value) => peopleNames(people, value) },
    { key: 'direction', label: t('calls.col_direction'), format: (value) => t(`calls.direction_${value}`) },
    { key: 'status', label: t('calls.col_status'), format: (value) => t(`calls.status_${value}`) },
    { key: 'source', label: t('calls_ext.source'), format: (value) => t(`calls_ext.source_${value}`) },
    { key: 'result', label: t('calls.col_result'), format: byId(results, (row) => row.name) },
    { key: 'date_from', label: t('calls.filter_date_from'), format: asDate },
    { key: 'date_to', label: t('calls.filter_date_to'), format: asDate },
    { key: 'client_name', label: t('calls.col_client') },
    { key: 'min_talk', label: t('calls_ext.min_talk') },
    { key: 'max_talk', label: t('calls_ext.max_talk') },
    { key: 'has_recording', label: t('calls.col_recording'),
      format: (value) => (String(value) === 'true' ? t('calls.recording_yes') : t('calls.recording_no')) },
    { key: 'has_result', label: t('calls.filter_has_result'),
      format: (value) => (String(value) === 'true' ? t('calls.result_set') : t('calls.result_empty')) },
  ], (key) => setValue(key as keyof CallFilters, '' as never));

  const { data, isLoading, isError } = useQuery({
    queryKey: ['calls', filters],
    queryFn: () => getCalls(filters),
    // Старые строки остаются на экране, пока грузятся новые: иначе при
    // каждой смене фильтра таблица схлопывалась бы в пустую
    placeholderData: keepPreviousData,
  });

  const { data: stats } = useQuery({
    queryKey: ['call-stats', filters],
    queryFn: () => getCallStats(filters),
    placeholderData: keepPreviousData,
  });

  const columns: GridColDef[] = useMemo(() => [
    {
      field: 'direction',
      headerName: t('calls.col_direction'),
      width: 60,
      sortable: false,
      renderCell: (params) => (
        <Tooltip title={params.row.direction_display}>
          {params.row.direction === 'in'
            ? <CallReceivedIcon fontSize="small" color="success" />
            : <CallMadeIcon fontSize="small" color="primary" />}
        </Tooltip>
      ),
    },
    {
      field: 'started_at',
      headerName: t('calls.col_started_at'),
      width: 160,
      valueFormatter: (value: string) => (value ? new Date(value).toLocaleString() : ''),
    },
    { field: 'client_phone', headerName: t('calls.col_client_phone'), width: 150 },
    {
      field: 'client_name',
      headerName: t('calls.col_client'),
      flex: 1,
      minWidth: 140,
      valueGetter: (value: string | null) => value || '—',
    },
    {
      field: 'user_name',
      headerName: t('calls.col_user'),
      width: 160,
      valueGetter: (value: string | null) => value || '—',
    },
    {
      field: 'talk_sec',
      headerName: t('calls.col_talk'),
      width: 90,
      valueFormatter: (value: number) => formatDuration(value),
    },
    {
      field: 'status',
      headerName: t('calls.col_status'),
      width: 120,
      renderCell: (params) => (
        <Chip
          size="small"
          label={params.row.status_display}
          color={params.row.status === 'answered' ? 'success' : 'default'}
          variant={params.row.status === 'answered' ? 'filled' : 'outlined'}
        />
      ),
    },
    {
      field: 'result_name',
      headerName: t('calls.col_result'),
      width: 160,
      valueGetter: (value: string | null) => value || '—',
    },
    {
      field: 'has_recording',
      headerName: t('calls.col_recording'),
      width: 70,
      sortable: false,
      renderCell: (params) => (params.row.has_recording
        ? <MicIcon fontSize="small" color="action" />
        : null),
    },
  ], [t]);

  const mobileFields: MobileCardField<Call>[] = useMemo(() => [
    { key: 'client_phone', label: t('calls.col_client_phone'), primary: true },
    {
      key: 'started_at',
      label: t('calls.col_started_at'),
      secondary: true,
      render: (value: string) => new Date(value).toLocaleString(),
    },
    { key: 'user_name', label: t('calls.col_user'), render: (v: string | null) => v || '—' },
    { key: 'talk_sec', label: t('calls.col_talk'), render: (v: number) => formatDuration(v) },
    { key: 'status_display', label: t('calls.col_status') },
    { key: 'result_name', label: t('calls.col_result'), render: (v: string | null) => v || '—' },
  ], [t]);

  return (
    <Box>
      {/* Заголовок; поиск, «Фильтры», сотрудники и Excel — строкой ниже */}
      <Stack direction="row" alignItems="center" columnGap={3} rowGap={1} flexWrap="wrap" useFlexGap sx={{ mb: 2 }}>
        <Typography variant="h5">{t('calls.title')}</Typography>
      </Stack>

      {stats && (
        <Grid container spacing={1.5} sx={{ mb: 2 }}>
          <Grid size={{ xs: 6, sm: 4, md: 2 }}>
            <StatTile label={t('calls.stat_total')} value={stats.total} />
          </Grid>
          <Grid size={{ xs: 6, sm: 4, md: 2 }}>
            <StatTile label={t('calls.stat_answered')} value={stats.answered} />
          </Grid>
          <Grid size={{ xs: 6, sm: 4, md: 2 }}>
            <StatTile label={t('calls.stat_missed')} value={stats.missed} />
          </Grid>
          <Grid size={{ xs: 6, sm: 4, md: 2 }}>
            <StatTile label={t('calls.stat_talk')} value={formatDuration(stats.talk_sec)} />
          </Grid>
          <Grid size={{ xs: 6, sm: 4, md: 2 }}>
            <StatTile label={t('calls.stat_avg')} value={formatDuration(stats.avg_talk_sec)} />
          </Grid>
          <Grid size={{ xs: 6, sm: 4, md: 2 }}>
            <StatTile label={t('calls.stat_without_result')} value={stats.without_result} />
          </Grid>
        </Grid>
      )}

      {/* Фильтры одной строкой: поиск на виду, остальное — окном, включённые отборы — метками */}
      <FilterBar
          quick={<Controller
                name="phone"
                control={control}
                render={({ field }) => (
                  <TextField {...field} value={field.value ?? ''} size="small" fullWidth
                    label={t('calls.filter_phone')} />
                )}
              />}
          // Кто выбран — видно на кнопке сотрудников; метка остаётся только в окне выгрузки
          chips={filterChips.filter((chip) => chip.key !== 'user')}
          people={<PeopleFilter label={t('people.employees')} options={people} value={splitPeople(watch('user'))}
              onChange={(keys) => setValue('user', (joinPeople(keys) ?? '') as never)} storageKey="calls" />}
          onReset={() => reset({ phone: '', user: watch('user') ?? '', direction: '', status: '', source: '', result: '', date_from: '', date_to: '', min_talk: '', max_talk: '', client_name: '', has_recording: '', has_result: '' })}
          resultCount={data?.length}
          title={t('calls_ext.filters_title')}
          actions={<ExportButton resource="CALL" endpoint="/calls/" filters={filters} storageKey="calls"
            chips={filterChips} search={filters.phone} />}
      >
          <Grid container spacing={2}>
            
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <Controller
                name="direction"
                control={control}
                render={({ field }) => (
                  <FormControl fullWidth size="small">
                    <InputLabel>{t('calls.col_direction')}</InputLabel>
                    <Select {...field} value={field.value ?? ''} label={t('calls.col_direction')}>
                      <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                      <MenuItem value="in">{t('calls.direction_in')}</MenuItem>
                      <MenuItem value="out">{t('calls.direction_out')}</MenuItem>
                    </Select>
                  </FormControl>
                )}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <Controller
                name="status"
                control={control}
                render={({ field }) => (
                  <FormControl fullWidth size="small">
                    <InputLabel>{t('calls.col_status')}</InputLabel>
                    <Select {...field} value={field.value ?? ''} label={t('calls.col_status')}>
                      <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                      <MenuItem value="answered">{t('calls.status_answered')}</MenuItem>
                      <MenuItem value="no_answer">{t('calls.status_no_answer')}</MenuItem>
                      <MenuItem value="busy">{t('calls.status_busy')}</MenuItem>
                      <MenuItem value="failed">{t('calls.status_failed')}</MenuItem>
                    </Select>
                  </FormControl>
                )}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <Controller
                name="result"
                control={control}
                render={({ field }) => (
                  <FormControl fullWidth size="small">
                    <InputLabel>{t('calls.col_result')}</InputLabel>
                    <Select {...field} value={field.value ?? ''} label={t('calls.col_result')}>
                      <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                      {(results || []).map((r) => (
                        <MenuItem key={r.id} value={r.id}>{r.name}</MenuItem>
                      ))}
                    </Select>
                  </FormControl>
                )}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <Controller
                name="date_from"
                control={control}
                render={({ field }) => (
                  <TextField {...field} value={field.value ?? ''} size="small" fullWidth
                    type="date" InputLabelProps={{ shrink: true }}
                    label={t('calls.filter_date_from')} />
                )}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <Controller
                name="date_to"
                control={control}
                render={({ field }) => (
                  <TextField {...field} value={field.value ?? ''} size="small" fullWidth
                    type="date" InputLabelProps={{ shrink: true }}
                    label={t('calls.filter_date_to')} />
                )}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <Controller
                name="source"
                control={control}
                render={({ field }) => (
                  <FormControl fullWidth size="small">
                    <InputLabel>{t('calls_ext.source')}</InputLabel>
                    <Select {...field} value={field.value ?? ''} label={t('calls_ext.source')}>
                      <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                      <MenuItem value="mobile">{t('calls_ext.source_mobile')}</MenuItem>
                      <MenuItem value="pbx">{t('calls_ext.source_pbx')}</MenuItem>
                      <MenuItem value="manual">{t('calls_ext.source_manual')}</MenuItem>
                    </Select>
                  </FormControl>
                )}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <Controller
                name="min_talk"
                control={control}
                render={({ field }) => (
                  <TextField {...field} value={field.value ?? ''} size="small" fullWidth type="number"
                    label={t('calls_ext.min_talk')} helperText={t('calls_ext.min_talk_hint')} />
                )}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <Controller
                name="max_talk"
                control={control}
                render={({ field }) => (
                  <TextField {...field} value={field.value ?? ''} size="small" fullWidth type="number"
                    label={t('calls_ext.max_talk')} />
                )}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <Controller
                name="client_name"
                control={control}
                render={({ field }) => (
                  <TextField {...field} value={field.value ?? ''} size="small" fullWidth label={t('calls.col_client')} />
                )}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <Controller
                name="has_recording"
                control={control}
                render={({ field }) => (
                  <FormControl fullWidth size="small">
                    <InputLabel>{t('calls.col_recording')}</InputLabel>
                    <Select {...field} value={field.value ?? ''} label={t('calls.col_recording')}>
                      <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                      <MenuItem value="true">{t('calls.recording_yes')}</MenuItem>
                      <MenuItem value="false">{t('calls.recording_no')}</MenuItem>
                    </Select>
                  </FormControl>
                )}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <Controller
                name="has_result"
                control={control}
                render={({ field }) => (
                  <FormControl fullWidth size="small">
                    <InputLabel>{t('calls.filter_has_result')}</InputLabel>
                    <Select {...field} value={field.value ?? ''} label={t('calls.filter_has_result')}>
                      <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                      <MenuItem value="false">{t('calls.result_empty')}</MenuItem>
                      <MenuItem value="true">{t('calls.result_set')}</MenuItem>
                    </Select>
                  </FormControl>
                )}
              />
            </Grid>
          </Grid>
      </FilterBar>

      <ResponsiveDataView<Call>
        data={data || []}
        columns={columns}
        mobileFields={mobileFields}
        isLoading={isLoading}
        error={isError ? t('common.error') : undefined}
        onRowClick={(item) => setSelectedId(item.id)}
        emptyMessage={t('calls.empty')}
        tableKey="calls"
      />

      <CallDetailModal callId={selectedId} onClose={() => setSelectedId(null)} />
    </Box>
  );
}
