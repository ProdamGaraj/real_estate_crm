// real_estate_crm/frontend-new/src/api/dashboard.ts

import apiClient from './axios';

export interface KpiData {
    newClientsToday: number;
    newApplicationsToday: number;
    /** Клиенты, у которых сейчас есть сделка «В работе» */
    clientsInProgress: number;
    /** Контрактация за месяц: сделки «В работе» и «Успешно закрыта» по дате договора */
    monthlyContracting: number;
    /**
     * Поступления за месяц: оплаченные платежи по дате оплаты. Взносы по
     * броням сюда не входят — бронь не договор, и в план-факте их нет
     */
    monthlyReceipts: number;
    /** Оплаченные взносы по броням за месяц — отдельной строкой */
    bookingFees?: number;
    overduePayments: number;
    /** Валюта сумм: валюта сделок компании */
    currency?: string;
    /** Валюты без курса — их суммы в итоги не вошли */
    missingRates?: string[];
}

export interface ChartData {
    status: string;
    count: number;
    /** Только в applicationSources: тип и, если он определён, сам источник */
    source?: string;
    lead_source_name?: string | null;
}

export interface TopManager {
    first_name: string;
    last_name: string;
    total_sales: number;
}

export interface UpcomingMeeting {
    client: string;
    time: string;
}

export interface DashboardData {
    kpi: KpiData;
    charts: {
        applicationStatuses: ChartData[];
        applicationSources: ChartData[];
        /** Заявки по дням за последнюю неделю: дата в формате ГГГГ-ММ-ДД */
        applicationsPerDay?: { date: string; count: number }[];
    };
    topManagers: TopManager[];
    upcomingMeetings: UpcomingMeeting[];
}

export const getDashboardData = async (): Promise<DashboardData> => {
    const response = await apiClient.get('/dashboard/analytics/');
    return response.data;
};