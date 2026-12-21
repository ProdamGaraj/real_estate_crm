// src/components/deals/CreateBookingDialog.tsx
//
// Бронь прямо из карточки заявки: проект → дом → свободный объект → срок.
//
// Раньше бронь оформлялась только из шахматки: менеджер уходил из заявки,
// искал дом, открывал объект и заново выбирал там клиента и заявку. Здесь
// клиент и заявка уже известны, остаётся выбрать объект.

import { useEffect, useMemo, useState } from 'react';
import {
  Alert, Autocomplete, Button, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Stack,
  TextField, Typography,
} from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import { getProjects } from '../../api/projects';
import { getBuildingById } from '../../api/buildings';
import { createBooking, getBookingSettings } from '../../api/bookings';
import { extractApiError } from '../../utils/apiError';
import { formatMoney } from '../../utils/currency';

interface CreateBookingDialogProps {
  open: boolean;
  onClose: () => void;
  clientId: number;
  applicationId?: number | null;
  clientName?: string;
}

export default function CreateBookingDialog({
  open, onClose, clientId, applicationId, clientName,
}: CreateBookingDialogProps) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [projectId, setProjectId] = useState<number | ''>('');
  const [buildingId, setBuildingId] = useState<number | ''>('');
  const [propertyId, setPropertyId] = useState<number | null>(null);
  const [days, setDays] = useState<number | ''>('');

  const { data: projects } = useQuery({ queryKey: ['projects'], queryFn: () => getProjects(), enabled: open });
  const { data: settings } = useQuery({ queryKey: ['bookingSettings'], queryFn: getBookingSettings, enabled: open });
  const { data: building, isLoading: isLoadingBuilding } = useQuery({
    queryKey: ['building', projectId, buildingId],
    queryFn: () => getBuildingById({ projectId: Number(projectId), buildingId: Number(buildingId) }),
    enabled: open && projectId !== '' && buildingId !== '',
  });

  const minDays = settings?.min_booking_days || 1;
  useEffect(() => {
    if (open) {
      setDays('');
      setPropertyId(null);
    }
  }, [open]);

  const buildings = projects?.find((project) => project.id === projectId)?.buildings ?? [];
  // Бронировать можно только объект в подборе: занятый встал бы в очередь,
  // а это решение принимают в шахматке, видя очередь
  const freeUnits = useMemo(
    () => (building?.properties ?? [])
      .filter((unit) => unit.status === 'SELECTION')
      .sort((a, b) => a.floor - b.floor || String(a.unit_number).localeCompare(String(b.unit_number), undefined, { numeric: true })),
    [building],
  );
  const selected = freeUnits.find((unit) => unit.id === propertyId) ?? null;

  const mutation = useMutation({
    mutationFn: () => createBooking({
      client: clientId,
      property: Number(propertyId),
      application: applicationId ?? null,
      duration_days: Number(days || minDays),
    }),
    onSuccess: (booking) => {
      queryClient.invalidateQueries({ queryKey: ['bookings'] });
      queryClient.invalidateQueries({ queryKey: ['building'] });
      queryClient.invalidateQueries({ queryKey: ['applications'] });
      onClose();
      navigate(`/bookings/${booking.id}`);
    },
  });

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>{t('booking_dialog.title')}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ pt: 1 }}>
          {clientName && (
            <Typography variant="body2" color="text.secondary">
              {t('booking_dialog.client')}: <b>{clientName}</b>
            </Typography>
          )}
          <TextField
            select
            label={t('booking_dialog.project')}
            value={projectId}
            onChange={(event) => { setProjectId(Number(event.target.value)); setBuildingId(''); setPropertyId(null); }}
            fullWidth
            size="small"
          >
            {(projects ?? []).map((project) => <MenuItem key={project.id} value={project.id}>{project.name}</MenuItem>)}
          </TextField>
          <TextField
            select
            label={t('booking_dialog.building')}
            value={buildingId}
            onChange={(event) => { setBuildingId(Number(event.target.value)); setPropertyId(null); }}
            disabled={projectId === ''}
            fullWidth
            size="small"
          >
            {buildings.map((row) => <MenuItem key={row.id} value={row.id}>{row.name}</MenuItem>)}
          </TextField>
          <Autocomplete
            options={freeUnits}
            value={selected}
            loading={isLoadingBuilding}
            disabled={buildingId === ''}
            onChange={(_, value) => setPropertyId(value?.id ?? null)}
            getOptionLabel={(unit) => [
              `№${unit.unit_number}`,
              `${t('booking_dialog.floor')} ${unit.floor}`,
              `${unit.area} ${t('common.sqm')}`,
              unit.price ? formatMoney(unit.price, unit.price_currency, i18n.language) : null,
            ].filter(Boolean).join(' · ')}
            noOptionsText={t('booking_dialog.no_free_units')}
            renderInput={(params) => <TextField {...params} size="small" label={t('booking_dialog.unit')} />}
          />
          <TextField
            type="number"
            size="small"
            label={t('booking_dialog.days')}
            value={days === '' ? minDays : days}
            onChange={(event) => setDays(event.target.value === '' ? '' : Number(event.target.value))}
            slotProps={{ htmlInput: { min: minDays } }}
            helperText={t('booking_dialog.days_hint', { days: minDays })}
          />
          {mutation.isError && (
            <Alert severity="error">{extractApiError(mutation.error, t('errors.error_occurred'))}</Alert>
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t('common.cancel')}</Button>
        <Button
          variant="contained"
          disabled={!propertyId || mutation.isPending || Number(days || minDays) < minDays}
          onClick={() => mutation.mutate()}
        >
          {t('booking_dialog.submit')}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
