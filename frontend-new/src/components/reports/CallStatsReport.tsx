// real_estate_crm/frontend-new/src/components/reports/CallStatsReport.tsx

/**
 * Отчёт «Звонки сотрудников».
 *
 * Заказчик: «сколько времени говорил каждый сотрудник и с каким количеством
 * людей он поговорил; отдельно — с кем состоялся разговор, и общее число
 * звонков». Полоса — входящие (сплошь) и исходящие (штриховкой), как в
 * присланном отчёте MemorCRM; каждое число открывает список звонков.
 */

import { useState } from 'react';
import { Alert, Box, CircularProgress, Paper, Typography } from '@mui/material';
import { alpha, useTheme } from '@mui/material/styles';
import { useTranslation } from 'react-i18next';

import { hms, type ConversionReport, type ConversionRow } from '../../api/conversion';
import {
  ConversionToolbar, ItemsDialog, NumberLink, useConversionReport, type ItemsRequest,
} from './conversionShared';

const PALETTE = ['#f2994a', '#eb6b3c', '#e04545', '#4a5fd8', '#6f7cf2', '#3aa6ef', '#22a66e', '#9b59b6', '#16a085', '#c0392b'];

function Stat({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2, minWidth: 0 }}>
      <Typography variant="body2" color="text.secondary" noWrap>{label}</Typography>
      <Typography variant="body2" sx={{ fontWeight: 600, fontVariantNumeric: 'tabular-nums' }}>{children}</Typography>
    </Box>
  );
}

export default function CallStatsReport() {
  const { t, i18n } = useTranslation();
  const theme = useTheme();
  const report = useConversionReport('calls');
  const [items, setItems] = useState<ItemsRequest | null>(null);
  const data = report.data as ConversionReport | undefined;

  const title = (key: string) => data?.metrics.find((m) => m.key === key)?.title ?? key;
  const open = (metric: string, row?: ConversionRow) =>
    setItems({ metric, title: title(metric), user: row ? row.user : undefined, person: row?.name });

  const rows = (data?.rows ?? [])
    .filter((row) => (row.values.calls ?? 0) > 0)
    .sort((a, b) => (b.values.calls ?? 0) - (a.values.calls ?? 0));
  const max = Math.max(1, ...rows.map((row) => row.values.calls ?? 0));
  const totals = data?.totals ?? {};
  const noAccess = data && !data.sources.calls;

  return (
    <Box>
      <ConversionToolbar report={data} params={report.params} setParams={report.setParams}
        people={report.people} setPeople={report.setPeople} kind="calls" />

      {report.isError && <Alert severity="error" sx={{ mb: 2 }}>{t('common.error')}</Alert>}
      {noAccess && <Alert severity="info">{t('calls_report.no_access')}</Alert>}
      {!data && report.ready && <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}><CircularProgress /></Box>}

      {data && !noAccess && (
        <Box sx={{ opacity: report.isFetching ? 0.6 : 1, transition: 'opacity .2s' }}>
          {/* Итоги */}
          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(160px, 1fr))', gap: 1.5, mb: 2 }}>
            {[
              { key: 'calls', label: t('calls_report.total'), value: totals.calls },
              { key: 'contact', label: t('calls_report.contact'), value: totals.contact },
              { key: 'missed', label: t('calls_report.missed'), value: totals.missed },
              { key: 'people', label: t('calls_report.people'), value: totals.people },
            ].map((tile) => (
              <Paper key={tile.key} variant="outlined" sx={{ p: 1.5 }}>
                <Typography variant="h5" sx={{ fontWeight: 700 }}>
                  <NumberLink value={(tile.value ?? 0).toLocaleString(i18n.language)} color="inherit"
                    onClick={() => open(tile.key)} />
                </Typography>
                <Typography variant="body2" color="text.secondary">{tile.label}</Typography>
              </Paper>
            ))}
            <Paper variant="outlined" sx={{ p: 1.5 }}>
              <Typography variant="h5" sx={{ fontWeight: 700, fontVariantNumeric: 'tabular-nums' }}>{hms(totals.talk_sec)}</Typography>
              <Typography variant="body2" color="text.secondary">{t('calls_report.talk_time')}</Typography>
            </Paper>
          </Box>

          <Paper variant="outlined" sx={{ p: { xs: 2, md: 3 } }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 3, mb: 2, flexWrap: 'wrap' }}>
              <Typography variant="subtitle1" fontWeight={700} sx={{ mr: 'auto' }}>{t('calls_report.title')}</Typography>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <Typography variant="body2" color="text.secondary">{t('calls_report.incoming')}</Typography>
                <Box sx={{ width: 28, height: 12, borderRadius: 0.5, bgcolor: theme.palette.primary.main }} />
              </Box>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <Typography variant="body2" color="text.secondary">{t('calls_report.outgoing')}</Typography>
                <Box sx={{
                  width: 28, height: 12, borderRadius: 0.5,
                  background: `repeating-linear-gradient(135deg, ${theme.palette.primary.main} 0 2px, transparent 2px 6px)`,
                }} />
              </Box>
            </Box>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t('calls_report.hint')}</Typography>

            {rows.length === 0 && <Typography color="text.secondary" sx={{ py: 2 }}>{t('calls_report.no_calls')}</Typography>}

            {rows.map((row, index) => {
              const color = PALETTE[index % PALETTE.length];
              const v = row.values;
              const incoming = v.incoming ?? 0;
              const outgoing = v.outgoing ?? 0;
              const total = v.calls ?? 0;
              const width = (total / max) * 100;
              return (
                <Box key={row.user ?? 'none'} sx={{
                  display: 'grid', gridTemplateColumns: { xs: '1fr', md: 'minmax(240px, 300px) 1fr' },
                  gap: { xs: 1, md: 3 }, py: 1.5, borderTop: index ? 1 : 0, borderColor: 'divider', alignItems: 'center',
                }}>
                  <Box sx={{ minWidth: 0 }}>
                    <Typography variant="subtitle2" fontWeight={700} noWrap title={row.name}>{row.name}</Typography>
                    <Stat label={t('calls_report.talk_time')}>{hms(v.talk_sec)}</Stat>
                    <Stat label={t('calls_report.avg_talk')}>{hms(v.avg_talk_sec)}</Stat>
                    <Stat label={t('calls_report.people')}>
                      <NumberLink value={v.people ?? 0} onClick={() => open('people', row)} />
                    </Stat>
                    <Stat label={t('calls_report.contact')}>
                      <NumberLink value={v.contact ?? 0} onClick={() => open('contact', row)} />
                    </Stat>
                  </Box>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, minWidth: 0 }}>
                    <Box sx={{ display: 'flex', height: 30, width: `${Math.max(width, 8)}%`, minWidth: 64, flexShrink: 1 }}>
                      {incoming > 0 && (
                        <Box
                          component="button" type="button" onClick={() => open('incoming', row)}
                          title={`${t('calls_report.incoming')}: ${incoming}`}
                          sx={{
                            all: 'unset', cursor: 'pointer', bgcolor: color, color: '#fff', fontWeight: 700, fontSize: 13,
                            display: 'flex', alignItems: 'center', justifyContent: 'flex-end', px: 1,
                            borderRadius: '4px 0 0 4px', flex: `${incoming} 1 0`, minWidth: 34,
                            ...(outgoing ? {} : { borderRadius: 1 }),
                          }}
                        >
                          {incoming}
                        </Box>
                      )}
                      {outgoing > 0 && (
                        <Box
                          component="button" type="button" onClick={() => open('outgoing', row)}
                          title={`${t('calls_report.outgoing')}: ${outgoing}`}
                          sx={{
                            all: 'unset', cursor: 'pointer', flex: `${outgoing} 1 0`, minWidth: 12,
                            borderRadius: incoming ? '0 4px 4px 0' : 1,
                            border: `1px solid ${alpha(color, 0.5)}`,
                            background: `repeating-linear-gradient(135deg, ${color} 0 2px, transparent 2px 7px)`,
                          }}
                        />
                      )}
                    </Box>
                    <Box sx={{ fontWeight: 700, color, whiteSpace: 'nowrap' }}>
                      <NumberLink value={outgoing} color={color} bold onClick={() => open('outgoing', row)} />
                    </Box>
                    <Box sx={{ whiteSpace: 'nowrap' }}>
                      <NumberLink value={total} color={theme.palette.text.secondary} onClick={() => open('calls', row)} />
                    </Box>
                  </Box>
                </Box>
              );
            })}
          </Paper>
        </Box>
      )}

      {items && <ItemsDialog request={items} params={report.params} onClose={() => setItems(null)} />}
    </Box>
  );
}
