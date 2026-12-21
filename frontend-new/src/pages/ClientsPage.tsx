import { useState } from 'react';
import {
  Box, Typography, Button, Dialog, DialogTitle,
  DialogContent, Grid, TextField, Stack,
  FormControl, InputLabel, Select, MenuItem, Chip,
} from '@mui/material';
import { useTranslation } from 'react-i18next';
import type { GridColDef } from '@mui/x-data-grid';
import ResponsiveDataView from '../components/common/ResponsiveDataView';
import type { MobileCardField } from '../components/common/MobileCardList';
import { useQuery, useQueryClient, keepPreviousData } from '@tanstack/react-query';
import { useDebouncedWatch } from '../hooks/useDebounce';
import { useNavigate } from 'react-router-dom';
import { getClients } from '../api/clients';
import type { ClientFilters, Client } from '../api/clients';
import ClientForm from '../components/clients/ClientForm';
import { useForm, Controller } from 'react-hook-form';
import { LocalizedDateField } from '../components/common/LocalizedDateField';
import { useAuthStore } from '../store/authStore';
import { hasPermission } from '../utils/permissions';
import { useIsMobile } from '../hooks/useMobile';
import FilterBar from '../components/common/FilterBar';
import ExportButton from '../components/common/ExportButton';
import PeopleFilter from '../components/common/PeopleFilter';
import { joinPeople, peopleNames, splitPeople, usePeopleOptions } from '../hooks/usePeopleOptions';
import { asDate, buildChips } from '../utils/filterChips';
import DetailPanel from '../components/common/DetailPanel';
import { useDetailOutlet } from '../hooks/useDetailOutlet';

// Колонки для таблицы - теперь функция для поддержки i18n
const getColumns = (t: (key: string) => string): GridColDef[] => [
  { field: 'id', headerName: 'ID', width: 90 },
  {
    field: 'full_name',
    headerName: t('pages.clients.full_name'),
    // Длинные ФИО обрезались фиксированной шириной столбца
    flex: 1,
    minWidth: 260,
    // Без ссылки: открывается щелчком по всей строке, подсветка — у строки целиком
  },
  {
    field: 'primary_phone_number', // Используем новое поле из сериализатора
    headerName: t('pages.clients.phone'),
    width: 200
  },
  { field: 'email', headerName: t('forms.email'), flex: 0.8, minWidth: 180 },
  {
    field: 'status', headerName: t('forms.status'), width: 130,
    renderCell: (params) => params.value ? (
      <Chip size="small" variant="outlined" label={t(`statuses.client.${params.value}`)}
        color={params.value === 'ACTIVE' ? 'success' : 'default'} />
    ) : null,
  },
  { field: 'created_by', headerName: t('table.manager'), flex: 0.8, minWidth: 160,
    valueGetter: (value) => value || '—' },
  {
    field: 'created_at',
    headerName: t('table.created_at'),
    width: 200,
    type: 'dateTime',
    valueGetter: (value) => value ? new Date(value) : null,
  },
];

// Конфигурация полей для мобильных карточек
const getMobileFields = (): MobileCardField<Client>[] => [
  {
    key: 'full_name',
    label: 'pages.clients.full_name',
    primary: true,
  },
  {
    key: 'primary_phone_number',
    label: 'pages.clients.phone',
    secondary: true,
  },
  {
    key: 'email',
    label: 'forms.email',
  },
  {
    key: 'created_at',
    label: 'table.created_at',
    render: (value) => value ? new Date(value).toLocaleDateString() : '-',
  },
];

export default function ClientsPage() {
  const { t } = useTranslation();
  const { user } = useAuthStore();
  const navigate = useNavigate();
  const isMobile = useIsMobile();
  // Карточка открывается панелью поверх списка (дочерний маршрут)
  const panel = useDetailOutlet('/clients');
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [filters, setFilters] = useState<ClientFilters>({});
  const queryClient = useQueryClient();
  const { register, watch, control, reset, setValue } = useForm<ClientFilters>();

  const canCreate = hasPermission(user, 'ADD', 'CLIENT');

  useDebouncedWatch(watch, (value) => setFilters(value));

  // Кружки менеджеров — из самих клиентов, которые видит сотрудник
  const people = usePeopleOptions('/clients/');
  // Метки включённых отборов
  const filterChips = buildChips(filters as Record<string, unknown>, [
    { key: 'created_by', label: t('kanban.managers'), format: (value) => peopleNames(people, value) },
    { key: 'phone_number', label: t('pages.clients.search_by_phone') },
    { key: 'email', label: t('pages.clients.search_by_email') },
    { key: 'status', label: t('forms.status'), format: (value) => t(`statuses.client.${value}`) },
    { key: 'inn', label: t('pages.clients.inn') },
    { key: 'pinfl', label: t('pages.clients.pinfl') },
    { key: 'created_at_after', label: t('pages.clients.date_from'), format: asDate },
    { key: 'created_at_before', label: t('pages.clients.date_to'), format: asDate },
  ], (key) => setValue(key as keyof ClientFilters, '' as never));

  const { data, isLoading, isError } = useQuery({
    queryKey: ['clients', filters],
    queryFn: () => getClients(filters),
    // Смена фильтра — это новый ключ запроса и новые данные. Без этой
    // строки список на миг становился пустым, а разделы с крутилкой
    // во всю страницу подменялись целиком
    placeholderData: keepPreviousData,
  });

  const handleSuccess = () => {
    setIsModalOpen(false);
    queryClient.invalidateQueries({ queryKey: ['clients'] });
  };

  const handleClientClick = (client: Client) => {
    navigate(`/clients/${client.id}`);
  };

  return (
    <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: isMobile ? 2 : 3 }}>
      {/* Header */}
      <Box sx={{ 
        display: 'flex', 
        justifyContent: 'space-between', 
        alignItems: 'center',
        flexWrap: 'wrap',
        gap: 1
      }}>
        <Typography variant={isMobile ? 'h5' : 'h4'}>{t('pages.clients.title')}</Typography>
        <Stack direction="row" spacing={1}>
          {canCreate && (
            <Button 
              variant="contained" 
              onClick={() => setIsModalOpen(true)}
              size={isMobile ? 'small' : 'medium'}
            >
              {isMobile ? '+' : t('pages.clients.create_client')}
            </Button>
          )}
        </Stack>
      </Box>

      {/* Фильтры одной строкой: поиск на виду, остальное — окном */}
      <FilterBar
        quick={<TextField label={t('filters_ext.client_or_phone')} fullWidth size="small" {...register('search')} />}
        // Кто выбран — видно на кнопке сотрудников; метка остаётся только в окне выгрузки
        chips={filterChips.filter((chip) => chip.key !== 'created_by')}
        people={<PeopleFilter label={t('kanban.managers')} options={people} value={splitPeople(watch('created_by'))}
            onChange={(keys) => setValue('created_by', (joinPeople(keys) ?? '') as never)} storageKey="clients" />}
        onReset={() => reset({ search: '', full_name: '', phone_number: '', email: '', status: '', inn: '', pinfl: '',
          created_at_after: '', created_at_before: '', created_by: watch('created_by') ?? '' } as ClientFilters)}
        resultCount={data?.length}
        title={t('pages.clients.filters_title')}
        actions={<ExportButton resource="CLIENT" endpoint="/clients/" filters={filters} storageKey="clients"
          chips={filterChips} search={filters.search} />}
      >
          <Grid container spacing={2} alignItems="center">
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <TextField label={t('pages.clients.search_by_phone')} fullWidth size="small" {...register('phone_number')} />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <TextField label={t('pages.clients.search_by_email')} fullWidth size="small" {...register('email')} />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <Controller
                name="status"
                control={control}
                defaultValue=""
                render={({ field }) => (
                  <FormControl fullWidth size="small">
                    <InputLabel>{t('forms.status')}</InputLabel>
                    <Select {...field} label={t('forms.status')}>
                      <MenuItem value=""><em>{t('common.all')}</em></MenuItem>
                      <MenuItem value="ACTIVE">{t('statuses.client.ACTIVE')}</MenuItem>
                      <MenuItem value="INACTIVE">{t('statuses.client.INACTIVE')}</MenuItem>
                      <MenuItem value="ARCHIVED">{t('statuses.client.ARCHIVED')}</MenuItem>
                    </Select>
                  </FormControl>
                )}
              />
            </Grid>
            {(
              <>
                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                  <TextField label={t('pages.clients.inn')} fullWidth size="small" {...register('inn')} />
                </Grid>
                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                  <TextField label={t('pages.clients.pinfl')} fullWidth size="small" {...register('pinfl')} />
                </Grid>
                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                  <Controller
                    name="created_at_after"
                    control={control}
                    render={({ field }) => (
                      <LocalizedDateField
                        label={t('pages.clients.date_from')}
                        value={field.value || null}
                        onChange={field.onChange}
                      />
                    )}
                  />
                </Grid>
                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                  <Controller
                    name="created_at_before"
                    control={control}
                    render={({ field }) => (
                      <LocalizedDateField
                        label={t('pages.clients.date_to')}
                        value={field.value || null}
                        onChange={field.onChange}
                      />
                    )}
                  />
                </Grid>
              </>
            )}
          </Grid>
      </FilterBar>

      <Dialog 
        open={isModalOpen} 
        onClose={() => setIsModalOpen(false)} 
        maxWidth="sm" 
        fullWidth
        fullScreen={isMobile}
      >
        <DialogTitle>{t('pages.clients.new_client')}</DialogTitle>
        <DialogContent>
          <ClientForm onSuccess={handleSuccess} />
        </DialogContent>
      </Dialog>

      {/* Data View */}
      <Box sx={{ flex: 1, width: '100%', minHeight: 0, display: 'flex', flexDirection: 'column' }}>
        <ResponsiveDataView
          tableKey="clients"
          data={data || []}
          columns={getColumns(t)}
          mobileFields={getMobileFields()}
          isLoading={isLoading}
          error={isError ? t('errors.load_clients_error') : undefined}
          onRowClick={handleClientClick}
          dataGridProps={{
            initialState: {
              sorting: { sortModel: [{ field: 'id', sort: 'desc' }] },
            },
          }}
        />
      </Box>
      <DetailPanel open={panel.open} onClose={panel.close}>{panel.outlet}</DetailPanel>
    </Box>
  );
}
