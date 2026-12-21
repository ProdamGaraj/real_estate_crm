// src/components/deals/DealProgress.tsx
//
// Этапы сделки полосой и «Следующий шаг» с одной кнопкой.
//
// Карточка сделки показывала шаги оформления только внутри вкладки, и чтобы
// понять, на каком этапе договор и что делать дальше, менеджер открывал
// каждый шаг. Полоса показывает этап сразу, а блок «Следующий шаг» говорит,
// что сделать, и ведёт туда одной кнопкой.

import { Box, Button, Paper, Stack, Typography } from '@mui/material';
import { alpha, useTheme } from '@mui/material/styles';
import PlayArrowIcon from '@mui/icons-material/PlayArrow';
import { useTranslation } from 'react-i18next';
import type { Deal } from '../../api/deals';
import type { DealTotals } from '../../utils/dealTotals';
import { formatMoney } from '../../utils/currency';
import { getDateLocale } from '../../utils/dateLocale';

export type DealAction = 'terms' | 'schedule' | 'documents' | 'accept';

const STAGES = ['booking', 'terms', 'schedule', 'contract', 'signed', 'paid'] as const;
type Stage = typeof STAGES[number];

function stageDone(deal: Deal, totals: DealTotals): Record<Stage, boolean> {
  const signed = deal.status === 'CLOSED_WON' || Boolean(deal.client_signature_date && deal.company_signature_date);
  return {
    // Сделка без брони (продажа по свободному объекту) этап брони пропускает
    booking: true,
    terms: Boolean(deal.contract_price),
    schedule: (deal.payments?.length ?? 0) > 0,
    contract: Boolean(deal.contract_number && deal.contract_date),
    signed,
    paid: totals.paidCount > 0 && totals.remainingCount === 0,
  };
}

interface DealProgressProps {
  deal: Deal;
  totals: DealTotals;
  canAccept: boolean;
  onAction: (action: DealAction) => void;
}

export default function DealProgress({ deal, totals, canAccept, onAction }: DealProgressProps) {
  const { t, i18n } = useTranslation();
  const theme = useTheme();
  const closed = deal.status === 'CANCELLED' || deal.status === 'TERMINATED';
  const done = stageDone(deal, totals);
  const currentIndex = STAGES.findIndex((stage) => !done[stage]);
  const current: Stage | null = currentIndex === -1 ? null : STAGES[currentIndex];
  const money = (value: number | string) => formatMoney(value, deal.currency, i18n.language);

  // Что делать дальше и куда ведёт кнопка
  let step: { title: string; text: string; action?: DealAction; button?: string } | null = null;
  if (!closed && current) {
    if (current === 'terms') step = { title: t('deal_stage.next_terms'), text: t('deal_stage.next_terms_text'), action: 'terms', button: t('deal_stage.go_terms') };
    if (current === 'schedule') step = { title: t('deal_stage.next_schedule'), text: t('deal_stage.next_schedule_text'), action: 'schedule', button: t('deal_stage.go_schedule') };
    if (current === 'contract') step = { title: t('deal_stage.next_contract'), text: t('deal_stage.next_contract_text'), action: 'documents', button: t('deal_stage.go_documents') };
    if (current === 'signed') step = { title: t('deal_stage.next_signed'), text: t('deal_stage.next_signed_text'), action: 'documents', button: t('deal_stage.go_documents') };
    if (current === 'paid') {
      step = totals.overdueCount > 0
        ? {
          title: t('deal_stage.next_debt', { count: totals.overdueCount }),
          text: t('deal_stage.next_debt_text', { sum: money(totals.overdue) }),
          action: canAccept ? 'accept' : undefined,
          button: t('finances.accept_payment'),
        }
        : {
          title: t('deal_stage.next_payment'),
          text: totals.next
            ? t('deal_stage.next_payment_text', {
              date: new Date(totals.next.due_date).toLocaleDateString(getDateLocale(i18n.language)),
              sum: money(totals.next.amount),
            })
            : '',
          action: canAccept && totals.next ? 'accept' : undefined,
          button: t('finances.accept_payment'),
        };
    }
  }

  return (
    <Stack spacing={1.5} sx={{ mb: 2 }}>
      <Paper variant="outlined" sx={{ px: 2, py: 1.5 }}>
        <Box sx={{ display: 'grid', gridTemplateColumns: `repeat(${STAGES.length}, minmax(0, 1fr))`, gap: 0.75 }}>
          {STAGES.map((stage, index) => {
            const isDone = done[stage] && (current === null || index < currentIndex);
            const isCurrent = stage === current && !closed;
            const color = closed ? theme.palette.text.disabled
              : isDone || isCurrent ? theme.palette.primary.main : theme.palette.divider;
            return (
              <Box key={stage}>
                <Box sx={{ height: 5, borderRadius: 3, bgcolor: color, opacity: isDone && !isCurrent ? 0.55 : 1 }} />
                <Typography
                  variant="caption"
                  component="div"
                  noWrap
                  sx={{ textAlign: 'center', mt: 0.5, fontWeight: isCurrent ? 700 : 500,
                    color: isCurrent ? 'text.primary' : 'text.secondary' }}
                >
                  <Box component="span" sx={{ fontStyle: 'italic', mr: 0.5 }}>{index + 1}</Box>
                  {t(`deal_stage.${stage}`)}
                </Typography>
              </Box>
            );
          })}
        </Box>
      </Paper>

      {step && (
        <Paper
          variant="outlined"
          sx={{
            px: 2, py: 1.5, display: 'flex', alignItems: 'center', gap: 2, flexWrap: 'wrap',
            borderColor: 'primary.main', borderLeftWidth: 4,
            bgcolor: alpha(theme.palette.primary.main, theme.palette.mode === 'dark' ? 0.08 : 0.06),
          }}
        >
          <Box sx={{ flex: 1, minWidth: 220 }}>
            <Typography variant="overline" color="primary" sx={{ lineHeight: 1.5 }}>{t('deal_stage.next_step')}</Typography>
            <Typography variant="subtitle1" fontWeight={700}>{step.title}</Typography>
            {step.text && <Typography variant="body2" color="text.secondary">{step.text}</Typography>}
          </Box>
          {step.action && (
            <Button variant="contained" size="medium" startIcon={<PlayArrowIcon />} onClick={() => onAction(step!.action!)}>
              {step.button}
            </Button>
          )}
        </Paper>
      )}
    </Stack>
  );
}
