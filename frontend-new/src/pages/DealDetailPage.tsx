import { useState, useEffect } from 'react';
import { useParams, Link as RouterLink } from 'react-router-dom';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useForm, Controller } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { getDealById, updateDeal, updateDealTerms } from '../api/deals';
import type { DealUpdatePayload } from '../api/deals';
import DiscountsModal from '../components/deals/DiscountsModal';
import PaymentSchedule from '../components/deals/PaymentSchedule';
import LinkedTasks from '../components/tasks/LinkedTasks';
import ScanReplaceButton from '../components/deals/ScanReplaceButton';
import DocumentGeneration from '../components/deals/DocumentGeneration';
import HumanizedLog from '../components/logs/HumanizedLog';
import DealCancellationModal from '../components/deals/DealCancellationModal';
import LocalizedDateField from '../components/common/LocalizedDateField';
import { useIsMobile } from '../hooks/useMobile';

import {
  Typography, CircularProgress, Alert, Paper, Grid, Box, TextField, Button,
  Divider, Link as MuiLink, Stack, Stepper, Step, StepLabel, StepContent, Tabs, Tab, MenuItem, Chip
} from '@mui/material';
import { Timeline, TimelineItem, TimelineSeparator, TimelineConnector, TimelineContent, TimelineDot } from '@mui/lab';
import ErrorOutlineIcon from '@mui/icons-material/ErrorOutline';
import { extractApiError } from '../utils/apiError';
import { formatMoney, formatRate } from '../utils/currency';
import InstallmentCalculator from '../components/installments/InstallmentCalculator';
import type { ScheduleOptions } from '../components/installments/InstallmentCalculator';
import { useAuthStore } from '../store/authStore';
import { hasPermission } from '../utils/permissions';
import type { InstallmentVariant } from '../utils/installments';
import { comparePlans, isPlan } from '../utils/installments';
import { createPaymentSchedule, getPaymentTypes } from '../api/finances';
import DealOrganizationCard from '../components/deals/DealOrganizationCard';
import { DealSideCards, DealTiles, PaymentHistory } from '../components/deals/DealOverview';
import DealProgress from '../components/deals/DealProgress';
import { dealTotals } from '../utils/dealTotals';
import QuickAcceptPaymentDialog from '../components/finances/QuickAcceptPaymentDialog';
import AddCardIcon from '@mui/icons-material/AddCard';
import DescriptionIcon from '@mui/icons-material/Description';

// Вкладки карточки: график и история платежей — то, что открывают чаще
// всего; оформление (шаги сделки) и журнал — следом
const TAB_SCHEDULE = 0;
const TAB_HISTORY = 1;
const TAB_STEPS = 2;
const TAB_LOGS = 3;

type DealFormInputs = Pick<DealUpdatePayload, 'contract_price' | 'notes' | 'contract_number' | 'contract_date' | 'client_signature_date' | 'company_signature_date'> & {
  signed_document_scan?: FileList;
};

// Вспомогательный компонент для панели вкладок
interface TabPanelProps {
  children?: React.ReactNode;
  index: number;
  value: number;
  isMobile?: boolean;
}
function TabPanel(props: TabPanelProps) {
  const { children, value, index, isMobile = false, ...other } = props;
  return (
    <div role="tabpanel" hidden={value !== index} {...other}>
      {value === index && <Box sx={{ p: isMobile ? 1 : 2 }}>{children}</Box>}
    </div>
  );
}


export default function DealDetailPage() {
  const { dealId } = useParams<{ dealId: string }>();
  const queryClient = useQueryClient();
  const { t, i18n } = useTranslation();
  const isMobile = useIsMobile();

  const [isDiscountModalOpen, setDiscountModalOpen] = useState(false);
  const [mainTabValue, setMainTabValue] = useState(TAB_STEPS); // Для главных вкладок
  const [isAcceptOpen, setAcceptOpen] = useState(false);
  const [activeStep, setActiveStep] = useState(0); // Для шагов внутри степпера
  const [isInitialized, setIsInitialized] = useState(false);
  const [isCancellationModalOpen, setCancellationModalOpen] = useState(false);
  const [isInstallmentOpen, setInstallmentOpen] = useState(false);
  const { user } = useAuthStore();

  const getDateLocale = () => {
    const localeMap: Record<string, string> = { ru: 'ru-RU', en: 'en-US', uz: 'uz-UZ' };
    return localeMap[i18n.language] || 'ru-RU';
  };

  const { data: deal, isLoading, isError } = useQuery({
    queryKey: ['deal', dealId],
    queryFn: () => getDealById(Number(dealId)),
    enabled: !!dealId,
  });

  const { register, handleSubmit, reset, watch, setValue, control } = useForm<DealFormInputs>();

  useEffect(() => {
    if (deal && !isInitialized) {
      let initialStep = 0;
      if (deal.contract_price) initialStep = 1;
      if (deal.payments?.length > 0) initialStep = 2;
      if (deal.payments?.length > 0 && deal.contract_number && deal.contract_date) {
        initialStep = 3;
      }
      setActiveStep(initialStep);
      // Сделка с графиком открывается на графике, новая — на шагах оформления
      setMainTabValue(deal.payments?.length > 0 ? TAB_SCHEDULE : TAB_STEPS);
      setIsInitialized(true);
    }
    if (deal) {
      reset({
        contract_price: Number(deal.contract_price || deal.initial_price),
        notes: deal.notes || '',
        contract_number: deal.contract_number || '',
        contract_date: deal.contract_date || '',
        client_signature_date: deal.client_signature_date || '',
        company_signature_date: deal.company_signature_date || '',
      });
    }
  }, [deal, isInitialized, reset]);

  const updateDealMutation = useMutation({
    mutationFn: updateDeal,
    onSuccess: (updatedDeal) => {
      queryClient.setQueryData(['deal', dealId], updatedDeal);
      alert(t('common.changes_saved'));
      // Автоматически переходим к графику платежей если цена сохранена
      if (updatedDeal.contract_price && activeStep === 1) {
        setActiveStep(2);
      }
    },
    onError: (error: unknown) => {
        alert(extractApiError(error, t('errors.update_error')));
    }
  });

  const handleFormSubmit = (data: DealFormInputs) => {
    const payload: DealUpdatePayload = {
      notes: data.notes,
      contract_price: Number(data.contract_price),
      contract_number: data.contract_number,
      contract_date: data.contract_date,
      client_signature_date: data.client_signature_date,
      company_signature_date: data.company_signature_date,
      applied_discounts_ids: deal?.applied_discounts.map(d => d.id)
    };
    if (data.signed_document_scan && data.signed_document_scan.length > 0) {
      payload.signed_document_scan = data.signed_document_scan[0];
    }
    updateDealMutation.mutate({ id: Number(dealId), payload });
  };

  // График по условиям рассрочки: стоимость по договору — цена выбранного
  // варианта, строки — его платежи. Дальше график правится вручную, как обычно
  // Планы оплаты — типы платежей с заданным планом; в сделке — планы её компании и общие
  const { data: paymentTypes } = useQuery({ queryKey: ['paymentTypes'], queryFn: getPaymentTypes });

  // План оплаты сделки сохраняется сразу: от него зависят доступные скидки
  const planMutation = useMutation({
    mutationFn: (planId: number | null) => updateDealTerms({ id: Number(dealId), terms: { payment_plan: planId } }),
    onSuccess: (updatedDeal) => queryClient.setQueryData(['deal', dealId], updatedDeal),
    // Например, применена скидка «только для 100% оплаты», а выбран другой план
    onError: (error: unknown) => alert(extractApiError(error, t('errors.update_error'))),
  });

  const installmentMutation = useMutation({
    mutationFn: async ({ variant, options }: { variant: InstallmentVariant; options: ScheduleOptions }) => {
      // Скидки → цена → план: в сделку записываются план, действующие при нём
      // скидки и цена со скидками, затем — график этой цены
      const previous = {
        payment_plan: deal!.payment_plan,
        applied_discounts_ids: deal!.applied_discounts.map(d => d.id),
        contract_price: deal!.contract_price === null ? null : Number(deal!.contract_price),
      };
      await updateDealTerms({
        id: Number(dealId),
        terms: { payment_plan: variant.plan.id, applied_discounts_ids: options.discountIds, contract_price: variant.price },
      });
      try {
        await createPaymentSchedule({
          dealId: Number(dealId),
          payments: variant.rows.map(row => ({
            amount: row.amount,
            due_date: row.date,
            // Все платежи графика — с типом выбранного плана («Рассрочка на 12 месяцев»)
            payment_type_id: variant.plan.id,
            beneficiary_account_id: options.accountId,
            currency: deal!.currency,
            method: 'CASHLESS' as const,
          })),
        });
      } catch (error) {
        // Условия уже сменились, а график не сохранился — возвращаем прежние,
        // чтобы сделка не осталась с ценой варианта без графика
        try {
          await updateDealTerms({ id: Number(dealId), terms: previous });
        } catch {
          // Пользователю важнее исходная причина отказа
        }
        throw error;
      }
      return variant;
    },
    onSuccess: (variant) => {
      queryClient.invalidateQueries({ queryKey: ['deal', dealId] });
      setInstallmentOpen(false);
      setActiveStep(2);
      alert(t('installments.created', { price: formatMoney(variant.price, deal?.currency, i18n.language) }));
    },
    onError: (error: unknown) => {
      // Стоимость по договору могла уже сохраниться — перечитываем сделку
      queryClient.invalidateQueries({ queryKey: ['deal', dealId] });
      alert(extractApiError(error, t('finances.error_prefix')));
    },
  });

  const handleDiscountsSave = (newPrice: number, selectedIds: number[]) => {
    setValue('contract_price', newPrice);
    const payload: DealUpdatePayload = {
      contract_price: newPrice,
      applied_discounts_ids: selectedIds,
      notes: watch('notes')
    };
    updateDealMutation.mutate({ id: Number(dealId), payload });
    setDiscountModalOpen(false);
  };

  if (isLoading) return <CircularProgress />;
  if (isError || !deal) return <Alert severity="error">{t('errors.load_deal')}</Alert>;

  // Карточку видят шире, чем могут менять: сделку коллеги по отделу можно открыть,
  // а изменить или отменить — нет. Без этого кнопки отвечали отказом сервера
  const canEditDeal = deal.can_edit !== false;
  const isDealReadOnly = ['CLOSED_WON', 'CANCELLED', 'TERMINATED'].includes(deal.status) || !canEditDeal;
  const isDealTerminated = deal.status === 'TERMINATED';
  const missingPassport = deal.client_missing_passport_fields ?? [];
  // Скан договора меняется отдельно от остальной сделки — и у закрытой, и у расторгнутой
  const canReplaceSignedScan = canEditDeal && ['IN_PROGRESS', 'CLOSED_WON', 'TERMINATED'].includes(deal.status);
  const plans =(paymentTypes ?? [])
    .filter(isPlan)
    .filter(plan => plan.company === null || !deal.company || plan.company === deal.company)
    .sort(comparePlans);
  const canBuildSchedule = hasPermission(user, 'EDIT', 'DEAL') && hasPermission(user, 'ADD', 'PAYMENT');
  const installmentBlockReason = !canEditDeal
    ? t('installments.no_rights')
    : isDealReadOnly
    ? t('installments.deal_read_only')
    : (deal.payments?.length ?? 0) > 0 ? t('installments.schedule_exists')
      : !canBuildSchedule ? t('installments.no_rights') : null;
  // Кнопка расторжения доступна для сделок в работе и успешно закрытых (но не для уже отменённых/расторгнутых)
  // и только тем, у кого есть отдельное право «Отмена и расторжение»
  const canTerminateDeal = !['CANCELLED', 'TERMINATED'].includes(deal.status) && deal.can_cancel === true;
  const totals = dealTotals(deal);
  const canAcceptPayment = hasPermission(user, 'EDIT', 'PAYMENT') && totals.remainingCount > 0
    && !deal.payments_locked && !['CANCELLED', 'TERMINATED'].includes(deal.status);

  return (
    <>
      <Stack 
        direction={isMobile ? 'column' : 'row'} 
        justifyContent="space-between" 
        alignItems={isMobile ? 'stretch' : 'flex-start'} 
        spacing={isMobile ? 1 : 2}
        sx={{ mb: 2 }}
      >
        {/* Шапка: подпись «СДЕЛКА №…», крупно — клиент, ниже телефон и объект */}
        <Box sx={{ minWidth: 0 }}>
          <Typography
            variant="overline"
            color="primary"
            sx={{ lineHeight: 1.6, '&::before': { content: '""', display: 'inline-block', width: 22, height: 2,
              bgcolor: 'primary.main', mr: 1.25, verticalAlign: 'middle' } }}
          >
            {t('deal_stage.deal_no', { id: deal.id })}{deal.contract_number ? ` · ${deal.contract_number}` : ''}
          </Typography>
          <Typography variant="h4" sx={{ lineHeight: 1.15 }}>{deal.client.full_name}</Typography>
          <Stack direction="row" spacing={1.5} alignItems="center" flexWrap="wrap" useFlexGap sx={{ mt: 0.5 }}>
            <Chip size="small" label={t(`statuses.deal.${deal.status}`)}
              color={deal.status === 'CLOSED_WON' ? 'success' : ['CANCELLED', 'TERMINATED'].includes(deal.status) ? 'error' : 'primary'} />
            {deal.client.primary_phone_number && (
              <Typography variant="body2" color="text.secondary">{deal.client.primary_phone_number}</Typography>
            )}
            {deal.property_location && (
              <Typography variant="body2" color="text.secondary">
                {[deal.property_location.project, deal.property_location.building].filter(Boolean).join(', ')} · №{deal.property.unit_number}
              </Typography>
            )}
            {deal.created_by && (
              <Typography variant="body2" color="text.secondary">{t('deal_stage.manager', { name: deal.created_by })}</Typography>
            )}
          </Stack>
        </Box>
        <Box sx={{ flex: 1 }} />
        {canAcceptPayment && (
            <Button variant="contained" startIcon={<AddCardIcon />} onClick={() => setAcceptOpen(true)} size={isMobile ? 'small' : 'medium'}>
                {t('finances.accept_payment')}
            </Button>
        )}
        <Button
            variant="outlined"
            startIcon={<DescriptionIcon />}
            onClick={() => { setMainTabValue(TAB_STEPS); setActiveStep(3); }}
            size={isMobile ? 'small' : 'medium'}
        >
            {t('deal_card.documents')}
        </Button>
        {canTerminateDeal && (
            <Button
                variant="outlined"
                color="error"
                startIcon={<ErrorOutlineIcon />}
                onClick={() => setCancellationModalOpen(true)}
                size={isMobile ? 'small' : 'medium'}
                fullWidth={isMobile}
            >
                {t('pages.deals.cancel_terminate')}
            </Button>
        )}
      </Stack>
      {!canEditDeal && !['CANCELLED', 'TERMINATED'].includes(deal.status) && (
        <Alert severity="info" sx={{ mb: 2 }}>
          {t('pages.deals.view_only', { author: deal.created_by || '—' })}
        </Alert>
      )}
      {/* Паспорт клиента идёт в договор: без него сделку не закрыть.
          Предупреждаем заранее, а не отказом сервера */}
      {deal.status === 'IN_PROGRESS' && missingPassport.length > 0 && (
        <Alert
          severity="warning"
          sx={{ mb: 2 }}
          action={
            <Button color="inherit" size="small" component={RouterLink} to={`/clients/${deal.client.id}`}>
              {t('pages.deals.open_client')}
            </Button>
          }
        >
          {t('pages.deals.passport_needed_in_progress', {
            fields: missingPassport.map(field => t(`pages.clients.${field}`)).join(', '),
          })}
        </Alert>
      )}
      {/* --- НОВЫЙ БЛОК ИНФОРМАЦИИ --- */}
            {(deal.status === 'CANCELLED' || deal.status === 'TERMINATED') && (
                <Alert severity="error" sx={{ mb: 2 }}>
                    <Typography fontWeight="bold">{t('pages.deals.deal_closed', { status: deal.status === 'CANCELLED' ? t('pages.deals.cancelled') : t('pages.deals.terminated') })}</Typography>
                    {deal.status === 'CANCELLED' && <Typography variant={isMobile ? 'body2' : 'body1'}>{t('pages.deals.reason')}: {deal.cancellation_reason}</Typography>}
                    {deal.status === 'TERMINATED' && (
                        <>
                            <Typography variant={isMobile ? 'body2' : 'body1'}>{t('pages.deals.termination_date')}: {deal.termination_date}</Typography>
                            <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap sx={{ mt: 0.5 }}>
                                {deal.termination_document_scan && (
                                    <Typography variant={isMobile ? 'body2' : 'body1'}>
                                        {t('pages.deals.termination_document')}: <MuiLink href={deal.termination_document_scan} target="_blank" rel="noopener noreferrer">{t('common.view')}</MuiLink>
                                    </Typography>
                                )}
                                {canEditDeal && (
                                    <ScanReplaceButton dealId={deal.id} kind="termination" hasScan={!!deal.termination_document_scan} />
                                )}
                            </Stack>
                        </>
                    )}
                </Alert>
            )}

        {/* Этапы и «Следующий шаг»: что сделать дальше — одной кнопкой */}
        <DealProgress
          deal={deal}
          totals={totals}
          canAccept={canAcceptPayment}
          onAction={(action) => {
            if (action === 'accept') setAcceptOpen(true);
            else if (action === 'schedule') setMainTabValue(TAB_SCHEDULE);
            else if (action === 'terms') { setMainTabValue(TAB_STEPS); setActiveStep(1); }
            else { setMainTabValue(TAB_STEPS); setActiveStep(3); }
          }}
        />

        {/* Итоги плитками: сумма договора, первый взнос, оплачено, остаток, просрочено, следующий платёж */}
        <Box sx={{ mb: 2 }}>
          <DealTiles deal={deal} totals={totals} />
        </Box>

        <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', lg: 'minmax(0, 1fr) 280px' }, alignItems: 'start' }}>
        <Paper>
          <Box sx={{ borderBottom: 1, borderColor: 'divider' }}>
              <Tabs 
                value={mainTabValue} 
                onChange={(_, newValue) => setMainTabValue(newValue)}
                variant="scrollable"
                allowScrollButtonsMobile
              >
                  <Tab value={TAB_SCHEDULE} label={t('deal_card.schedule_tab')} />
                  <Tab value={TAB_HISTORY} label={`${t('deal_card.history_tab')} (${totals.paidCount})`} />
                  <Tab value={TAB_STEPS} label={t('pages.deals.deal_steps')} />
                  <Tab value={TAB_LOGS} label={`${t('pages.deals.logs_tab')} (${deal.logs_total ?? deal.logs?.length ?? 0})`} />
              </Tabs>
          </Box>

          {/* График платежей — сразу, без прохода по шагам оформления */}
          <TabPanel value={mainTabValue} index={TAB_SCHEDULE} isMobile={isMobile}>
            {/* Та же кнопка, что в шаге «График платежей»: пока графика нет, его
                удобнее собрать по плану оплаты, чем вводить платежи руками */}
            {!installmentBlockReason && (
              <Button variant="outlined" sx={{ mb: 2 }} onClick={() => setInstallmentOpen(true)}>
                {t('installments.create_from_terms')}
              </Button>
            )}
            {deal.contract_price ? (
              <PaymentSchedule
                dealId={deal.id}
                contractPrice={Number(deal.contract_price)}
                dealCurrency={deal.currency}
                dealCompanyId={deal.company}
                existingPayments={deal.payments || []}
                isDealTerminated={isDealTerminated}
                isReadOnly={isDealReadOnly}
                paymentsLocked={deal.payments_locked}
              />
            ) : (
              <Alert
                severity="warning"
                action={<Button color="inherit" size="small" onClick={() => { setMainTabValue(TAB_STEPS); setActiveStep(1); }}>{t('pages.deals.step_terms')}</Button>}
              >
                {t('pages.deals.save_price_first')}
              </Alert>
            )}
          </TabPanel>

          <TabPanel value={mainTabValue} index={TAB_HISTORY} isMobile={isMobile}>
            <PaymentHistory deal={deal} totals={totals} />
          </TabPanel>

          {/* ПАНЕЛЬ: ШАГИ СДЕЛКИ */}
          <TabPanel value={mainTabValue} index={TAB_STEPS} isMobile={isMobile}>
              <Stepper activeStep={activeStep} orientation="vertical">
                  {/* === ШАГ 1: ИНФОРМАЦИЯ О СДЕЛКЕ === */}
                  <Step>
                    <StepLabel onClick={() => setActiveStep(0)} sx={{cursor: 'pointer'}}>{t('pages.deals.step_info')}</StepLabel>
                    <StepContent>
                      <Grid container spacing={isMobile ? 1 : 2}>
                          <Grid size={{ xs: 12, sm: 6 }}>
                              <Typography variant={isMobile ? 'body2' : 'body1'}><b>{t('pages.deals.client')}:</b> <MuiLink component={RouterLink} to={`/clients/${deal.client.id}`}>{deal.client.full_name}</MuiLink></Typography>
                              <Typography variant={isMobile ? 'body2' : 'body1'}><b>{t('pages.deals.property')}:</b> {deal.property.property_type} №{deal.property.unit_number}, {deal.property.area} {t('common.sqm')}</Typography>
                          </Grid>
                          <Grid size={{ xs: 12, sm: 6 }}>
                              <Typography variant={isMobile ? 'body2' : 'body1'}><b>{t('table.created_at')}:</b> {new Date(deal.created_at).toLocaleString(getDateLocale())}</Typography>
                              {/* Срок, даты и цена брони живут на брони, а не на сделке */}
                              {deal.booking_info ? (
                                <>
                                  <Typography variant={isMobile ? 'body2' : 'body1'}>
                                    <b>{t('pages.deals.from_booking')}:</b>{' '}
                                    <MuiLink component={RouterLink} to={`/bookings/${deal.booking_info.id}`}>
                                      №{deal.booking_info.id}
                                    </MuiLink>
                                    {deal.booking_info.start_date
                                      ? ` (${new Date(deal.booking_info.start_date).toLocaleDateString(getDateLocale())})`
                                      : ''}
                                  </Typography>
                                  <Typography variant={isMobile ? 'body2' : 'body1'}>
                                    <b>{t('pages.bookings.booked_price')}:</b>{' '}
                                    {deal.booking_info.price
                                      ? formatMoney(deal.booking_info.price, deal.booking_info.currency, i18n.language)
                                      : '—'}
                                  </Typography>
                                </>
                              ) : (
                                <Typography variant={isMobile ? 'body2' : 'body1'} color="text.secondary">
                                  {t('pages.deals.without_booking')}
                                </Typography>
                              )}
                          </Grid>
                      </Grid>
                      <Button onClick={() => setActiveStep(1)} variant="contained" sx={{mt: 2}} disabled={isDealReadOnly} size={isMobile ? 'small' : 'medium'}>{t('common.next')}</Button>
                    </StepContent>
                  </Step>

                  {/* === ШАГ 2: УСЛОВИЯ СДЕЛКИ === */}
                  <Step>
                    <StepLabel onClick={() => setActiveStep(1)} sx={{cursor: 'pointer'}}>{t('pages.deals.step_terms')}</StepLabel>
                    <StepContent>
                      <form onSubmit={handleSubmit(handleFormSubmit)}>
                        <Grid container spacing={3}>
                          <Grid size={{ xs: 12, sm: 6, md: 3 }}><TextField label={t('pages.deals.initial_price')} value={formatMoney(deal.initial_price, deal.currency, i18n.language)} fullWidth InputProps={{ readOnly: true }}/></Grid>
                          <Grid size={{ xs: 12, sm: 6, md: 3 }}><TextField label={t('pages.deals.initial_price_per_sqm')} value={formatMoney(deal.initial_price_per_sqm, deal.currency, i18n.language)} fullWidth InputProps={{ readOnly: true }}/></Grid>
                          <Grid size={{ xs: 12, sm: 6, md: 3 }}><TextField label={`${t('pages.deals.contract_price')}, ${deal.currency}`} type="number" fullWidth {...register('contract_price')} disabled={isDealReadOnly} /></Grid>
                          <Grid size={{ xs: 12, sm: 6, md: 2 }}>
                            {/* Валюта сделки задаётся настройкой компании при брони и не меняется:
                                в ней цена, договор и весь график платежей */}
                            <TextField
                              label={t('finances.currency_label')}
                              fullWidth
                              value={deal.currency}
                              InputProps={{ readOnly: true }}
                              helperText={t('pages.deals.currency_fixed_hint')}
                            />
                          </Grid>
                          {deal.catalog_currency && deal.catalog_currency !== deal.currency && (
                            <Grid size={{ xs: 12 }}>
                              {/* Прайс проекта в другой валюте: показываем, из чего получена цена сделки */}
                              <Alert severity="info">
                                {t('pages.deals.catalog_conversion', {
                                  catalog: formatMoney(deal.catalog_price, deal.catalog_currency, i18n.language),
                                  rate: formatRate(deal.catalog_rate, i18n.language),
                                  price: formatMoney(deal.initial_price, deal.currency, i18n.language),
                                })}
                              </Alert>
                            </Grid>
                          )}
                          <Grid size={{ xs: 12, sm: 6, md: 4 }}>
                            {/* План оплаты: от него зависят скидки «только для планов»; дальше скидки дают цену, а план делит её на платежи */}
                            <TextField
                              select
                              fullWidth
                              label={t('pages.deals.payment_plan')}
                              value={deal.payment_plan ?? ''}
                              onChange={(e) => planMutation.mutate(e.target.value === '' ? null : Number(e.target.value))}
                              disabled={isDealReadOnly || planMutation.isPending}
                              helperText={t('pages.deals.payment_plan_hint')}
                              slotProps={{ select: { displayEmpty: true }, inputLabel: { shrink: true } }}
                            >
                              <MenuItem value="">{t('pages.deals.no_plan')}</MenuItem>
                              {plans.map(plan => <MenuItem key={plan.id} value={plan.id}>{plan.name}</MenuItem>)}
                              {/* План сделки мог перестать быть планом или уйти из списка — показываем его, чтобы поле не опустело */}
                              {deal.payment_plan && !plans.some(plan => plan.id === deal.payment_plan) && (
                                <MenuItem value={deal.payment_plan}>{deal.payment_plan_name}</MenuItem>
                              )}
                            </TextField>
                          </Grid>
                          {/* Фактические условия оплаты: название плана могло
                              обещать 18 месяцев, а в графике стоять два платежа */}
                          {deal.payment_terms && deal.payment_terms.scheduled_payments > 0 && (
                            <Grid size={{ xs: 12 }}>
                              <Alert severity={deal.payment_terms.matches_plan === false ? 'warning' : 'info'}>
                                {t('pages.deals.actual_terms', {
                                  count: deal.payment_terms.scheduled_payments,
                                  paid: deal.payment_terms.paid_payments,
                                  first: deal.payment_terms.first_due_date
                                    ? new Date(deal.payment_terms.first_due_date).toLocaleDateString()
                                    : '—',
                                  last: deal.payment_terms.last_due_date
                                    ? new Date(deal.payment_terms.last_due_date).toLocaleDateString()
                                    : '—',
                                })}
                                {deal.payment_terms.matches_plan === false && (
                                  <> {t('pages.deals.terms_mismatch', {
                                    plan: deal.payment_plan_name || '',
                                    expected: deal.payment_terms.expected_payments ?? 0,
                                  })}</>
                                )}
                              </Alert>
                            </Grid>
                          )}
                          <Grid size={{ xs: 12 }}><Button variant="outlined" sx={{mb: 1}} onClick={() => setDiscountModalOpen(true)} disabled={isDealReadOnly}>{t('pages.deals.apply_discounts')}</Button> <Button variant="outlined" sx={{mb: 1}} onClick={() => setInstallmentOpen(true)}>{t('installments.open_button')}</Button> <Typography component="span">{t('pages.deals.applied')} {deal.applied_discounts.map(d => `${d.name} (${d.percentage_value}%)`).join(', ') || t('common.none')}</Typography></Grid>
                          <Grid size={{ xs: 12 }}><TextField label={t('pages.deals.deal_notes')} multiline rows={4} fullWidth {...register('notes')} disabled={isDealReadOnly} /></Grid>
                        </Grid>
                        <Stack direction="row" spacing={2} sx={{mt: 2}}>
                          <Button type="submit" variant="contained" disabled={updateDealMutation.isPending || isDealReadOnly}>{t('pages.deals.save_and_schedule')}</Button>
                          <Button onClick={() => setActiveStep(0)} disabled={isDealReadOnly}>{t('common.back')}</Button>
                        </Stack>
                      </form>
                    </StepContent>
                  </Step>

                  {/* === ШАГ 3: ГРАФИК ПЛАТЕЖЕЙ === */}
                  <Step>
                    <StepLabel onClick={() => deal.contract_price && setActiveStep(2)} error={!deal.contract_price} sx={{cursor: 'pointer'}}>{t('pages.deals.step_payments')}</StepLabel>
                    <StepContent>
                       {!installmentBlockReason && (
                        <Button variant="outlined" sx={{ mb: 2 }} onClick={() => setInstallmentOpen(true)}>
                          {t('installments.create_from_terms')}
                        </Button>
                       )}
                       {deal.contract_price ? (
                        <PaymentSchedule
                            dealId={deal.id}
                            contractPrice={Number(deal.contract_price)}
                            dealCurrency={deal.currency}
                            dealCompanyId={deal.company}
                            existingPayments={deal.payments || []}
                            isDealTerminated={isDealTerminated}
                            isReadOnly={isDealReadOnly}
                            paymentsLocked={deal.payments_locked}
                        />
                        ) : <Alert severity="warning">{t('pages.deals.save_price_first')}</Alert>}
                      <Stack direction="row" spacing={2} sx={{mt: 2}}>
                          <Button onClick={() => setActiveStep(1)} disabled={isDealReadOnly}>{t('common.back')}</Button>
                          <Button variant="contained" onClick={() => setActiveStep(3)} disabled={!deal.payments || deal.payments.length === 0 || isDealReadOnly}>{t('common.next')}</Button>
                      </Stack>
                    </StepContent>
                  </Step>

                  {/* === ШАГ 4: ДОКУМЕНТЫ === */}
                  <Step>
                    <StepLabel onClick={() => deal.payments?.length > 0 && setActiveStep(3)} error={!deal.payments || deal.payments.length === 0} sx={{cursor: 'pointer'}}>{t('pages.deals.step_documents')}</StepLabel>
                    <StepContent>
                      <form onSubmit={handleSubmit(handleFormSubmit)}>
                          <Typography variant="h6" gutterBottom>{t('pages.deals.contract_data')}</Typography>
                          <Grid container spacing={2} sx={{mb: 2}}>
                              <Grid size={{ xs: 12, md: 6 }}><TextField fullWidth label={t('pages.deals.contract_number')} {...register('contract_number')} disabled={isDealReadOnly} /></Grid>
                              <Grid size={{ xs: 12, md: 6 }}>
                                <Controller name="contract_date" control={control} render={({ field }) => (
                                  <LocalizedDateField
                                    label={t('pages.deals.contract_date')}
                                    value={field.value || null}
                                    onChange={(date) => field.onChange(date || '')}
                                    fullWidth
                                    disabled={isDealReadOnly}
                                  />
                                )}/>
                              </Grid>
                          </Grid>
                          <Divider sx={{my: 3}}/>

                          <Typography variant="h6" gutterBottom>{t('pages.deals.generation')}</Typography>
                          {deal.contract_number && deal.contract_date ? (<DocumentGeneration deal={deal} />) : (<Alert severity="info">{t('pages.deals.save_contract_first')}</Alert>)}

                          {deal.contract_number && deal.contract_date && (
                              <>
                                  <Divider sx={{my: 3}}/>
                                  <Typography variant="h6" gutterBottom>{t('pages.deals.signed_documents')}</Typography>
                                  {deal.signed_document_scan && (
                                    <Alert
                                      severity="success"
                                      sx={{mb: 2}}
                                      action={canReplaceSignedScan && <ScanReplaceButton dealId={deal.id} kind="signed" hasScan />}
                                    >
                                      {t('pages.deals.signed_uploaded')} <MuiLink href={deal.signed_document_scan} target="_blank" rel="noopener noreferrer">{t('common.view')}</MuiLink>
                                    </Alert>
                                  )}
                                  {/* У закрытой сделки поле загрузки ниже недоступно — скан догружают отсюда */}
                                  {!deal.signed_document_scan && isDealReadOnly && canReplaceSignedScan && (
                                    <Alert
                                      severity="info"
                                      sx={{mb: 2}}
                                      action={<ScanReplaceButton dealId={deal.id} kind="signed" hasScan={false} />}
                                    >
                                      {t('pages.deals.no_scan')}
                                    </Alert>
                                  )}
                                  <Grid container spacing={2} sx={{mb: 2}}>
                                      <Grid size={{ xs: 12, md: 4 }}><TextField fullWidth label={t('pages.deals.upload_scan')} type="file" InputLabelProps={{ shrink: true }} {...register('signed_document_scan')} disabled={isDealReadOnly} /></Grid>
                                      <Grid size={{ xs: 12, md: 4 }}>
                                        <Controller name="client_signature_date" control={control} render={({ field }) => (
                                          <LocalizedDateField
                                            label={t('pages.deals.client_signature_date')}
                                            value={field.value || null}
                                            onChange={(date) => field.onChange(date || '')}
                                            fullWidth
                                            disabled={isDealReadOnly}
                                          />
                                        )}/>
                                      </Grid>
                                      <Grid size={{ xs: 12, md: 4 }}>
                                        <Controller name="company_signature_date" control={control} render={({ field }) => (
                                          <LocalizedDateField
                                            label={t('pages.deals.company_signature_date')}
                                            value={field.value || null}
                                            onChange={(date) => field.onChange(date || '')}
                                            fullWidth
                                            disabled={isDealReadOnly}
                                          />
                                        )}/>
                                      </Grid>
                                  </Grid>
                              </>
                          )}
                          <Stack direction="row" spacing={2} sx={{mt: 2}}>
                             <Button type="submit" variant="contained" disabled={updateDealMutation.isPending || isDealReadOnly}>{updateDealMutation.isPending ? t('common.saving') : t('common.save_data')}</Button>
                             <Button onClick={() => setActiveStep(2)} disabled={isDealReadOnly}>{t('common.back')}</Button>
                          </Stack>
                      </form>
                    </StepContent>
                  </Step>
              </Stepper>
          </TabPanel>

          {/* ПАНЕЛЬ: ЛОГИ */}
          <TabPanel value={mainTabValue} index={TAB_LOGS} isMobile={isMobile}>
              <Timeline>
                  {deal.logs?.map((log) => (
                      <TimelineItem key={log.id}>
                          <TimelineSeparator>
                              <TimelineDot color="grey" />
                              <TimelineConnector />
                          </TimelineSeparator>
                          <TimelineContent sx={{ py: isMobile ? '8px' : '12px', px: isMobile ? 1 : 2 }}>
                              <Typography variant={isMobile ? 'caption' : 'body2'} color="text.secondary">
                                  {new Date(log.created_at).toLocaleString(getDateLocale())} - {log.user || t('common.system')}
                              </Typography>
                              <HumanizedLog log={log} />
                          </TimelineContent>
                      </TimelineItem>
                  ))}
              </Timeline>
          </TabPanel>
        </Paper>
        {/* Клиент и объект рядом с деньгами: звонок в одно касание; ниже — задачи по сделке */}
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2, minWidth: 0 }}>
          <DealSideCards deal={deal} />
          <DealOrganizationCard deal={deal} />
          <LinkedTasks filter={{ deal: deal.id }}
            label={`${t('task_link.deal')} ${deal.contract_number || `№${deal.id}`}`} />
        </Box>
        </Box>

      <QuickAcceptPaymentDialog open={isAcceptOpen} onClose={() => setAcceptOpen(false)} dealId={deal.id} />

      {isCancellationModalOpen && (
          <DealCancellationModal
              open={isCancellationModalOpen}
              onClose={() => setCancellationModalOpen(false)}
              onSuccess={async () => {
                  setCancellationModalOpen(false);
                  await queryClient.invalidateQueries({ queryKey: ['deal', dealId] });
                  await queryClient.refetchQueries({ queryKey: ['deal', dealId] });
                  // Объект вернулся в продажу и подорожал: без сброса шахматка
                  // и карточка объекта показывали бы прежнюю цену, и менеджер
                  // продал бы его по ней
                  queryClient.invalidateQueries({ queryKey: ['building'] });
                  queryClient.invalidateQueries({ queryKey: ['propertyBookingQueue'] });
              }}
              deal={deal}
          />
      )}

      <InstallmentCalculator
        open={isInstallmentOpen}
        onClose={() => setInstallmentOpen(false)}
        basePrice={Number(deal.initial_price) || null}
        currency={deal.currency}
        discountSource={{ dealId: deal.id }}
        appliedDiscounts={deal.applied_discounts}
        preferredPlanId={deal.payment_plan}
        heading={[
          `${t('pages.deals.client')}: ${deal.client.full_name}`,
          `${t('pages.deals.property')}: ${t(`property_types.${deal.property.property_type}`)} №${deal.property.unit_number}, ${deal.property.area} ${t('common.sqm')}`,
        ]}
        priceNote={deal.catalog_currency && deal.catalog_currency !== deal.currency
          ? t('installments.converted_note', {
              catalog: formatMoney(deal.catalog_price, deal.catalog_currency, i18n.language),
              rate: formatRate(deal.catalog_rate, i18n.language),
            })
          : null}
        companyId={deal.company}
        onCreateSchedule={(variant, options) => installmentMutation.mutate({ variant, options })}
        createDisabledReason={installmentBlockReason}
        currentContractPrice={deal.contract_price ? Number(deal.contract_price) : null}
        isCreating={installmentMutation.isPending}
      />

      {isDiscountModalOpen && (
        <DiscountsModal
            open={isDiscountModalOpen}
            dealId={Number(dealId)}
            basePrice={Number(deal.initial_price)}
            appliedDiscountIds={deal.applied_discounts.map(d => d.id)}
            dealPlanId={deal.payment_plan}
            onClose={() => setDiscountModalOpen(false)}
            onSave={handleDiscountsSave}
        />
      )}
    </>
  );
}

