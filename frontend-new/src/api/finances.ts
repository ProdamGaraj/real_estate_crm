// real_estate_crm/frontend-new/src/api/finances.ts

import apiClient from './axios';
import type { DealListItem } from './deals';

// --- ИНТЕРФЕЙСЫ ---

// Справочники

/**
 * План оплаты типа платежа:
 * FULL — вся сумма сразу; INSTALLMENT — взнос и ежемесячные платежи;
 * DEFERRED — взнос и остаток одним платежом через plan_months (ипотека).
 * Пусто — тип без плана, просто название платежа.
 */
export type PlanKind = '' | 'FULL' | 'INSTALLMENT' | 'DEFERRED';

export interface PaymentType {
  id: number;
  name: string;
  /** Пусто — общий для всех компаний (меняет только системный администратор) */
  company: number | null;
  company_name: string | null;
  plan_kind: PlanKind;
  plan_months: number;
  down_payment_percent: string;
}

export type PaymentTypePayload = Partial<Omit<PaymentType, 'id' | 'company' | 'company_name'>> & {
  /** Только системный администратор: id компании или null — общий тип */
  company?: number | null;
};

export interface BeneficiaryAccount {
  id: number;
  name: string;
  details: string;
  company: number | null;
  company_name: string | null;
}

export type BeneficiaryAccountPayload = Partial<Pick<BeneficiaryAccount, 'name' | 'details'>> & {
  company?: number | null;
};

/** Юрлицо, от которого заключают договоры */
export interface Organization {
  id: number;
  company: number;
  company_name: string;
  name: string;
  inn: string;
  /** Подставляется в новые сделки */
  is_default: boolean;
}

export type OrganizationPayload = Pick<Organization, 'name' | 'inn' | 'is_default'> & { company?: number | null };

export const getOrganizations = async (): Promise<Organization[]> => (
  (await apiClient.get('/finances/organizations/')).data
);
export const saveOrganization = async ({ id, payload }: { id?: number; payload: OrganizationPayload }): Promise<Organization> => (
  id
    ? (await apiClient.patch(`/finances/organizations/${id}/`, payload)).data
    : (await apiClient.post('/finances/organizations/', payload)).data
);
export const deleteOrganization = async (id: number): Promise<void> => {
  await apiClient.delete(`/finances/organizations/${id}/`);
};

// Платеж
export interface Payment {
  id: number;
  /** Сумма в валюте сделки */
  amount: string;
  currency: string;
  /**
   * Как строку ввели, если не в валюте сделки: сумма, валюта и курс пересчёта.
   * У строк, введённых сразу в валюте сделки, пусто
   */
  entered_amount: string | null;
  entered_currency: string;
  entered_rate: string | null;
  method: string;
  /** Возвращённое ушло на другой договор клиента, а не ему самому */
  is_transferred?: boolean;
  /** Общая метка частей одной строки графика, разделённой частичной оплатой */
  plan_line?: string | null;
  /** Оплату загрузили из 1С; у отмеченной вручную — false */
  is_from_onec?: boolean;
  due_date: string;
  payment_date: string | null;
  /** CANCELLED — платёж отменённой или расторгнутой сделки: денег по нему не ждут */
  status: 'PENDING' | 'PAID' | 'OVERDUE' | 'TO_BE_RETURNED' | 'RETURNED' | 'CANCELLED';
  status_display: string;
  created_at: string;
  payment_type: string;
  beneficiary_account: string;
  /** Идентификаторы справочников: по названию их искать нельзя — оно может измениться или запись быть удалена */
  payment_type_ref: number | null;
  beneficiary_account_ref: number | null;
  created_by: string;
  responsible_employee: string;
  client: { id: number; full_name: string; };
  deal: DealListItem | null;
}

// Данные для создания одного платежа в графике
export interface PaymentSchedulePayloadItem {
  /**
   * ID существующего платежа. Передаётся при правке графика, чтобы бэкенд
   * обновил строку на месте и не потерял отметку об оплате.
   * У новых строк отсутствует.
   */
  id?: number;
  amount: number;
  due_date: string;
  payment_type_id: number;
  beneficiary_account_id: number;
  /**
   * Валюта ввода: валюта сделки или одна из поддерживаемых валют компании.
   * Строки не в валюте сделки бэкенд пересчитывает при сохранении
   */
  currency: string;
  method: 'CASH' | 'CASHLESS';
}

/** Способы оплаты. Кроме первых двух, все приходят только из 1С */
export const PAYMENT_METHODS = ['CASH', 'CASHLESS', 'TERMINAL', 'PAYME', 'CLICK', 'TRANSFER'] as const;

export interface PaymentFilters {
    client_name?: string;
    deal_id?: number | null;
    status?: string;
    /** Плановый срок оплаты — для планирования */
    due_date_after?: string;
    due_date_before?: string;
    /** Фактическая оплата — для отчёта о поступлениях */
    payment_date_after?: string;
    payment_date_before?: string;
    /** День создания строки графика (по местному времени) — для отчёта «Платежи» */
    created_at_after?: string;
    created_at_before?: string;
    /** «Оплаченные» — проведённые; «неоплаченные» — к оплате и просроченные */
    paid?: 'paid' | 'unpaid';
    /** Клиент (имя или телефон) или номер договора */
    search?: string;
    project?: number | '';
    /** Ответственные: один или несколько id через запятую — кружки над списком */
    manager?: number | string;
    method?: '' | (typeof PAYMENT_METHODS)[number];
    amount_min?: number | '';
    amount_max?: number | '';
    /** Тип платежа: один или несколько id через запятую */
    payment_type?: number | string;
}

export interface FinanceSummaryFilters {
    group_by: 'status' | 'project' | 'manager';
    due_date_after?: string;
    due_date_before?: string;
    payment_date_after?: string;
    payment_date_before?: string;
}

/** Итоги по одной валюте: суммы разных валют не складываются в одно число */
export interface FinanceCurrencyTotals {
    currency: string;
    overdue_sum: number;
    paid_sum: number;
}

/** Итоги, приведённые к валюте сделок компании по курсу на дату события */
export interface FinanceBaseTotals {
    currency: string;
    overdue_sum: number;
    paid_sum: number;
    /** Валюты без курса: их суммы в итог не вошли */
    missing_rates: string[];
}

export interface FinanceSummaryResponse {
    summary: Record<string, string | number | null>[];
    widgets: {
        by_currency: FinanceCurrencyTotals[];
        in_base?: FinanceBaseTotals;
    };
}

/**
 * Итоги под отфильтрованным списком платежей.
 * `remaining_sum` — то, чего ещё ждут («К оплате» и «Просрочен»);
 * отменённые и возвращённые платежи в остаток не входят.
 */
export interface PaymentTotalsRow {
    currency: string;
    count: number;
    total_sum: number;
    paid_sum: number;
    remaining_sum: number;
    overdue_sum: number;
}

export interface PaymentTotals {
    by_currency: PaymentTotalsRow[];
    /** Те же итоги в валюте сделок компании; `missing_rates` — валюты без курса */
    in_base: PaymentTotalsRow & { missing_rates: string[] };
}

// --- ФУНКЦИИ API ---

export const getFinanceSummary = async (filters: FinanceSummaryFilters): Promise<FinanceSummaryResponse> => {
    const response = await apiClient.get('/finances/summary/', { params: filters });
    return response.data;
};

export const downloadFinanceSummary = async (filters: FinanceSummaryFilters) => {
    const response = await apiClient.get('/finances/summary/', {
        // «export», а не «format»: format DRF принимает за выбор рендерера и отвечает 404
        params: { ...filters, export: 'excel' },
        responseType: 'blob',
    });
    const url = window.URL.createObjectURL(new Blob([response.data]));
    const link = document.createElement('a');
    link.href = url;
    link.setAttribute('download', `finance_summary_${filters.group_by}.xlsx`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(url);
};


/**
 * Строка списка «Финансы».
 *
 * Список отдаёт не весь платёж, а только то, что показывает таблица: полный
 * `Payment` со счётом получателя, исходной суммой ввода и ссылками на
 * справочники остаётся у карточки платежа и у графика в карточке сделки.
 */
export interface PaymentListRow {
  id: number;
  client: { id: number; full_name: string } | null;
  deal: { id: number; status: string } | null;
  amount: string;
  currency: string;
  due_date: string;
  /** Дата фактической оплаты; у неоплаченных — null */
  payment_date: string | null;
  /** Когда строка графика заведена, ISO со временем */
  created_at: string;
  status: Payment['status'];
  payment_type: string | null;
  created_by: string | null;
  responsible_employee: string | null;
}

/** Страница списка: строки и сколько их всего в выборке */
export interface PaymentPage {
  results: PaymentListRow[];
  count: number;
}

export interface PaymentQuery {
  /** Номер страницы, начиная с 1 */
  page: number;
  pageSize: number;
  /** Поле сортировки для сервера, со знаком «-» для убывания */
  ordering?: string;
}

/**
 * Страница списка платежей.
 *
 * Раньше запрашивались сразу все платежи: на проде это несколько тысяч строк
 * и около 3,6 с ожидания. Теперь берётся одна страница, а сортировка идёт на
 * сервере — щелчок по заголовку столбца упорядочивает всю выборку, а не
 * только то, что видно на экране.
 */
export const getPayments = async (
  filters: PaymentFilters,
  query: PaymentQuery,
): Promise<PaymentPage> => {
    const params: Record<string, unknown> = Object.fromEntries(
      Object.entries(filters).filter(([, v]) => v != null && v !== '')
    );
    params.page = query.page;
    params.page_size = query.pageSize;
    if (query.ordering) {
      params.ordering = query.ordering;
    }
    const response = await apiClient.get('/finances/payments/', { params });
    return { results: response.data.results, count: response.data.count };
};

/** Итоги по тем же фильтрам, что и список: план, оплачено, остаток */
export const getPaymentTotals = async (filters: PaymentFilters): Promise<PaymentTotals> => {
    const params = Object.fromEntries(
      Object.entries(filters).filter(([, v]) => v != null && v !== '')
    );
    const response = await apiClient.get('/finances/payments/totals/', { params });
    return response.data;
};

export const getPaymentById = async (id: number): Promise<Payment> => {
    const response = await apiClient.get(`/finances/payments/${id}/`);
    return response.data;
};

export const getPaymentTypes = async (): Promise<PaymentType[]> => {
  const response = await apiClient.get('/finances/payment-types/');
  return response.data;
};
export const createPaymentType = async (payload: PaymentTypePayload): Promise<PaymentType> => {
  return (await apiClient.post('/finances/payment-types/', payload)).data;
};
export const updatePaymentType = async ({ id, payload }: { id: number; payload: PaymentTypePayload }): Promise<PaymentType> => {
  return (await apiClient.patch(`/finances/payment-types/${id}/`, payload)).data;
};
export const deletePaymentType = async (id: number): Promise<void> => {
  await apiClient.delete(`/finances/payment-types/${id}/`);
};
export const getBeneficiaryAccounts = async (): Promise<BeneficiaryAccount[]> => {
  const response = await apiClient.get('/finances/beneficiary-accounts/');
  return response.data;
};

export const createPaymentSchedule = async ({ dealId, payments }: { dealId: number; payments: PaymentSchedulePayloadItem[] }): Promise<Payment[]> => {
  const response = await apiClient.post(`/deals/${dealId}/payment-schedule/`, payments);
  return response.data;
};
export const createBeneficiaryAccount = async (payload: BeneficiaryAccountPayload): Promise<BeneficiaryAccount> => {
  return (await apiClient.post('/finances/beneficiary-accounts/', payload)).data;
};
export const updateBeneficiaryAccount = async (
  { id, payload }: { id: number; payload: BeneficiaryAccountPayload }
): Promise<BeneficiaryAccount> => {
  return (await apiClient.patch(`/finances/beneficiary-accounts/${id}/`, payload)).data;
};
export const deleteBeneficiaryAccount = async (id: number): Promise<void> => {
  await apiClient.delete(`/finances/beneficiary-accounts/${id}/`);
};
export interface PaymentUpdatePayload {
  payment_date?: string | null;
  /** Вид оплаты: наличные или безналичные — записывается при приёме платежа */
  method?: 'CASH' | 'CASHLESS';
}
export const updatePayment = async ({ id, payload }: { id: number; payload: PaymentUpdatePayload }): Promise<Payment> => {
  const response = await apiClient.patch(`/finances/payments/${id}/`, payload);
  return response.data;
};

// --- Календарь платежей и задолженность ---

/** Общие фильтры вкладок бухгалтерии: проект и ответственный */
export interface FinanceScopeFilters {
    project?: number | '';
    manager?: number | '';
}

/** Сумма и число платежей в разрезе: всё, оплачено, к оплате, просрочено */
export interface CalendarBucket {
    count: number;
    total: number;
    paid: number;
    paid_count: number;
    pending: number;
    pending_count: number;
    overdue: number;
    overdue_count: number;
}

export interface CalendarDay extends CalendarBucket {
    /** ГГГГ-ММ-ДД */
    date: string;
}

export interface PaymentCalendar {
    date_from: string;
    date_to: string;
    /** Валюта сделок компании: к ней приведены все суммы */
    currency: string;
    /** Только дни, на которые что-то назначено */
    days: CalendarDay[];
    totals: CalendarBucket & { remaining: number; remaining_count: number };
    /** Валюты без курса: их суммы не вошли */
    missing_rates: string[];
    /** Дни с платежами клиента или договора из подсветки; null — подсветки нет */
    highlight_days: string[] | null;
}

export type CalendarStatusGroup = 'paid' | 'pending' | 'overdue' | 'unpaid';

export interface CalendarPaymentRow {
    id: number;
    due_date: string;
    payment_date: string | null;
    amount: string;
    currency: string;
    status: Payment['status'];
    method: string;
    payment_type: string | null;
    client: { id: number; full_name: string; phone: string | null };
    deal: { id: number; contract_number: string | null } | null;
    booking_id: number | null;
    /** «Проект, дом, №кв.» */
    property: string | null;
    responsible: string | null;
}

const cleanParams = (params: object) => Object.fromEntries(
    Object.entries(params).filter(([, v]) => v != null && v !== '')
);

export const saveBlob = (data: BlobPart, filename: string) => {
    const url = window.URL.createObjectURL(new Blob([data]));
    const link = document.createElement('a');
    link.href = url;
    link.setAttribute('download', filename);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(url);
};

export const getPaymentCalendar = async (
    params: FinanceScopeFilters & { date_from: string; date_to: string; highlight?: string },
): Promise<PaymentCalendar> => {
    const response = await apiClient.get('/finances/calendar/', { params: cleanParams(params) });
    return response.data;
};

export interface CalendarPaymentsParams extends FinanceScopeFilters {
    date_from: string;
    date_to: string;
    status?: CalendarStatusGroup;
    /** Клиент, телефон или номер договора */
    search?: string;
}

export const getCalendarPayments = async (
    params: CalendarPaymentsParams,
): Promise<{ results: CalendarPaymentRow[]; truncated: boolean }> => {
    const response = await apiClient.get('/finances/calendar/payments/', { params: cleanParams(params) });
    return response.data;
};

export const downloadCalendarPayments = async (params: CalendarPaymentsParams) => {
    // «export», а не «format»: format DRF принимает за выбор рендерера и отвечает 404
    const response = await apiClient.get('/finances/calendar/payments/', {
        params: { ...cleanParams(params), export: 'excel' },
        responseType: 'blob',
    });
    saveBlob(response.data, `payments_${params.date_from}_${params.date_to}.xlsx`);
};

export interface DebtRow {
    /** «deal-12» или «booking-5» */
    key: string;
    deal: { id: number; contract_number: string | null } | null;
    /** Взнос по брони без сделки */
    booking_id: number | null;
    client: { id: number; full_name: string; phone: string | null };
    property: string | null;
    /** Долг в валюте договора */
    debt: string;
    currency: string;
    /** Долг в валюте сделок компании */
    debt_in_base: number;
    /** Просроченных платежей */
    count: number;
    oldest_due_date: string;
    days_overdue: number;
    responsible: string | null;
    responsible_id: number | null;
}

export interface DebtList {
    results: DebtRow[];
    count: number;
    currency: string;
    total: number;
    missing_rates: string[];
    as_of: string;
}

/** Отбор задолженности: по фильтру на каждый столбец таблицы */
export interface DebtFilters {
    /** Клиент, телефон или договор — быстрый поиск */
    search?: string;
    contract?: string;
    client?: string;
    phone?: string;
    project?: number | '';
    building?: number | '';
    /** Номер объекта, «содержит» */
    unit?: string;
    /** Долг в валюте компании, от и до */
    debt_min?: string;
    debt_max?: string;
    days_min?: string;
    days_max?: string;
    /** Самый ранний просроченный срок, ГГГГ-ММ-ДД */
    since_after?: string;
    since_before?: string;
    count_min?: string;
    count_max?: string;
    /** Ответственные: id через запятую */
    manager?: string;
    /** debt, days, client, oldest_due_date; «-» — по убыванию */
    ordering?: string;
}

export const getDebts = async (filters: DebtFilters): Promise<DebtList> => {
    const response = await apiClient.get('/finances/debts/', { params: cleanParams(filters) });
    return response.data;
};

export const markPaymentAsReturned = async (id: number): Promise<Payment> => {
    const response = await apiClient.post(`/finances/payments/${id}/mark-as-returned/`);
    return response.data;
};