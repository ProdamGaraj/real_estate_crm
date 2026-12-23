// src/utils/dealTotals.ts
//
// Итоги сделки по её графику платежей: для плиток карточки сделки.

import type { Deal } from '../api/deals';
import type { Payment } from '../api/finances';

const UNPAID = ['PENDING', 'OVERDUE'];

export interface DealTotals {
  schedule: Payment[];
  contractPrice: number;
  first: Payment | null;
  paid: number;
  paidCount: number;
  remaining: number;
  remainingCount: number;
  overdue: number;
  overdueCount: number;
  next: Payment | null;
  months: number | null;
}

/** Итоги по графику сделки. Отменённые и возвращённые строки не считаются */
export function dealTotals(deal: Deal): DealTotals {
  const schedule = [...(deal.payments ?? [])].sort((a, b) => a.due_date.localeCompare(b.due_date) || a.id - b.id);
  const live = schedule.filter((row) => !['CANCELLED', 'RETURNED', 'TO_BE_RETURNED'].includes(row.status));
  const sum = (rows: Payment[]) => rows.reduce((total, row) => total + Number(row.amount), 0);
  const paidRows = live.filter((row) => row.status === 'PAID');
  const unpaidRows = live.filter((row) => UNPAID.includes(row.status));
  const overdueRows = live.filter((row) => row.status === 'OVERDUE');
  // Частичная оплата делит строку графика, а взнос — это вся строка
  const first = live[0] ? {
    ...live[0],
    amount: String(sum(live.filter((row) => row.id === live[0].id
      || (live[0].plan_line && row.plan_line === live[0].plan_line && row.due_date === live[0].due_date)))),
  } : null;
  let months: number | null = null;
  if (live.length > 1) {
    const start = new Date(live[0].due_date);
    const last = new Date(live[live.length - 1].due_date);
    months = (last.getFullYear() - start.getFullYear()) * 12 + (last.getMonth() - start.getMonth());
  }
  return {
    schedule,
    contractPrice: Number(deal.contract_price || deal.initial_price || 0),
    first,
    paid: sum(paidRows),
    paidCount: paidRows.length,
    remaining: sum(unpaidRows),
    remainingCount: unpaidRows.length,
    overdue: sum(overdueRows),
    overdueCount: overdueRows.length,
    next: unpaidRows[0] ?? null,
    months,
  };
}

