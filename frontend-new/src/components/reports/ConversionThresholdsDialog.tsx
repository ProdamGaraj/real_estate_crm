// real_estate_crm/frontend-new/src/components/reports/ConversionThresholdsDialog.tsx

/**
 * Пороги цветов конверсий — одни на компанию. «Визит из лида» 10% — хорошо,
 * а «Качественный лид» 10% — плохо, поэтому у каждой доли пороги свои.
 */

import { useState } from 'react';
import {
  Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, TextField, Typography,
} from '@mui/material';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { saveConversionThresholds, type ConversionRatio, type ConversionThreshold } from '../../api/conversion';
import { extractApiError } from '../../utils/apiError';

type Draft = Record<string, { warn: string; good: string }>;

const toDraft = (ratios: ConversionRatio[], pick: (ratio: ConversionRatio) => ConversionThreshold): Draft =>
  Object.fromEntries(ratios.map((r) => [r.key, { warn: String(pick(r).warn), good: String(pick(r).good) }]));

const parse = (value: string) => (value.trim() === '' ? NaN : Number(value));
const isValid = ({ warn, good }: { warn: string; good: string }) => {
  const [low, high] = [parse(warn), parse(good)];
  return low >= 0 && low <= high && high <= 100;
};

export default function ConversionThresholdsDialog({ ratios, onClose }: {
  ratios: ConversionRatio[]; onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Draft>(() => toDraft(ratios, (r) => r.thresholds));
  const valid = ratios.every((r) => isValid(draft[r.key]));
  const mutation = useMutation({
    mutationFn: () => saveConversionThresholds(Object.fromEntries(
      ratios.map((r) => [r.key, { warn: parse(draft[r.key].warn), good: parse(draft[r.key].good) }]))),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['conversionReport'] }); onClose(); },
  });

  return (
    <Dialog open onClose={onClose} maxWidth="sm" fullWidth>
      <form onSubmit={(event) => { event.preventDefault(); if (valid) mutation.mutate(); }}>
        <DialogTitle>{t('conversion.settings_title')}</DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t('conversion.settings_hint')}</Typography>
          {mutation.isError && (
            <Alert severity="error" sx={{ mb: 2 }}>{extractApiError(mutation.error, t('common.error'))}</Alert>
          )}
          {ratios.map((ratio) => (
            <Box key={ratio.key} sx={{
              display: 'grid', gridTemplateColumns: { xs: '1fr 1fr', sm: '1fr 130px 130px' }, gap: 1.5,
              alignItems: 'center', py: 1.25,
            }}>
              <Box sx={{ gridColumn: { xs: '1 / -1', sm: 'auto' } }}>
                <Typography variant="body2" fontWeight={600}>{ratio.title}</Typography>
                <Typography variant="caption" color="text.secondary">{ratio.formula}</Typography>
              </Box>
              {(['warn', 'good'] as const).map((name) => (
                <TextField
                  key={name} size="small" type="number" label={t(`conversion.from_${name}`)}
                  value={draft[ratio.key][name]} error={!isValid(draft[ratio.key])}
                  slotProps={{ htmlInput: { min: 0, max: 100, step: 0.1 } }}
                  onChange={(event) => setDraft((current) => ({
                    ...current, [ratio.key]: { ...current[ratio.key], [name]: event.target.value },
                  }))}
                />
              ))}
            </Box>
          ))}
          {!valid && <Typography variant="body2" color="error">{t('conversion.settings_invalid')}</Typography>}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDraft(toDraft(ratios, (r) => r.default_thresholds))} sx={{ mr: 'auto' }}>
            {t('conversion.settings_reset')}
          </Button>
          <Button onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" variant="contained" disabled={!valid || mutation.isPending}>
            {mutation.isPending ? t('common.saving') : t('common.save')}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
