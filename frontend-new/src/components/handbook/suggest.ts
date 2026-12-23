// Какой учебник предложить первым. Роли каждая компания называет по-своему,
// поэтому смотрим на права, а не на название роли. Выбор можно сменить.

import { hasPermission, isSystemAdmin } from '../../utils/permissions';
import type { UserWithRoles } from '../../utils/permissions';

export function suggestTutorial(user: UserWithRoles | null): string {
  if (isSystemAdmin(user) || hasPermission(user, 'EDIT', 'USER') || hasPermission(user, 'EDIT', 'ROLE')) return 'admin';
  if (hasPermission(user, 'ADD', 'PLAN') || hasPermission(user, 'EDIT', 'DEAL', 'DEPARTMENT') && hasPermission(user, 'ADD', 'DEAL')) {
    return 'head';
  }
  if (hasPermission(user, 'ADD', 'DEAL') || hasPermission(user, 'ADD', 'CLIENT')) return 'manager';
  if (hasPermission(user, 'EDIT', 'PAYMENT')) return 'finance';
  if (hasPermission(user, 'EDIT', 'DEAL')) return 'docs';
  return 'viewer';
}
