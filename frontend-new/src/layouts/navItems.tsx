// Разделы меню. Вынесены из RootLayout: учебник по ним понимает, куда ведёт
// «Настройки › Роли» и открыт ли этот раздел пользователю.

import EventIcon from '@mui/icons-material/Event';
import ChecklistIcon from '@mui/icons-material/Checklist';
import PhoneInTalkIcon from '@mui/icons-material/PhoneInTalk';
import DashboardIcon from '@mui/icons-material/Dashboard';
import PeopleIcon from '@mui/icons-material/People';
import BusinessCenterIcon from '@mui/icons-material/BusinessCenter';
import BookmarkIcon from '@mui/icons-material/Bookmark';
import AccountBalanceIcon from '@mui/icons-material/AccountBalance';
import AssignmentIcon from '@mui/icons-material/Assignment';
import SettingsIcon from '@mui/icons-material/Settings';
import LocalOfferIcon from '@mui/icons-material/LocalOffer';
import PaymentsIcon from '@mui/icons-material/Payments';
import AssessmentIcon from '@mui/icons-material/Assessment';
import MenuBookIcon from '@mui/icons-material/MenuBook';
import { hasAnyViewPermission, isSystemAdmin } from '../utils/permissions';
import { canAccessSettings } from '../utils/settingsTabs';
import type { ResourceType, UserWithRoles } from '../utils/permissions';

// Группы бокового меню: разделы по смыслу, а не одним длинным списком
export type NavGroup = 'sales' | 'money' | 'objects' | 'analytics' | null;
export const NAV_GROUPS: Exclude<NavGroup, null>[] = ['sales', 'money', 'objects', 'analytics'];

export interface NavItem {
  textKey: string; // i18n key for translation
  group: NavGroup;
  icon: React.ReactElement;
  path: string;
  resource?: ResourceType; // Ресурс для проверки прав
  requireAdmin?: boolean; // Требуется ли админ
  /**
   * Собственная проверка доступа — для разделов, где одного права VIEW
   * на ресурс недостаточно (см. «Настройки» в utils/settingsTabs.ts)
   */
  canAccess?: (user: UserWithRoles | null) => boolean;
}

export const navItems: NavItem[] = [
  { textKey: 'nav.dashboard', group: 'sales', icon: <DashboardIcon />, path: '/dashboard', resource: 'DASHBOARD' },
  { textKey: 'nav.clients', group: 'sales', icon: <PeopleIcon />, path: '/clients', resource: 'CLIENT' },
  { textKey: 'nav.applications', group: 'sales', icon: <AssignmentIcon />, path: '/applications', resource: 'APPLICATION' },
  { textKey: 'nav.meetings', group: 'sales', icon: <EventIcon />, path: '/meetings', resource: 'MEETING' },
  { textKey: 'nav.calls', group: 'sales', icon: <PhoneInTalkIcon />, path: '/calls', resource: 'CALL' },
  { textKey: 'nav.tasks', group: 'sales', icon: <ChecklistIcon />, path: '/tasks', resource: 'TASK' },
  { textKey: 'nav.bookings', group: 'money', icon: <BookmarkIcon />, path: '/bookings', resource: 'BOOKING' },
  { textKey: 'nav.deals', group: 'money', icon: <BusinessCenterIcon />, path: '/deals', resource: 'DEAL' },
  { textKey: 'nav.finances', group: 'money', icon: <PaymentsIcon />, path: '/finances', resource: 'PAYMENT' },
  { textKey: 'nav.projects', group: 'objects', icon: <AccountBalanceIcon />, path: '/projects', resource: 'PROJECT' },
  { textKey: 'nav.discounts', group: 'objects', icon: <LocalOfferIcon />, path: '/discounts', resource: 'DISCOUNT' },
  { textKey: 'nav.reports', group: 'analytics', icon: <AssessmentIcon />, path: '/reports', resource: 'REPORT' },
  { textKey: 'nav.settings', group: null, icon: <SettingsIcon />, path: '/settings', canAccess: canAccessSettings },
  // Учебники открыты всем; документы внутри раздела — по праву «Документация»
  { textKey: 'nav.handbook', group: null, icon: <MenuBookIcon />, path: '/handbook', canAccess: (user) => user !== null },
];

/** Показывать ли раздел пользователю. Пункт без проверки доступа не показывается */
export function canOpenNavItem(user: UserWithRoles | null, item: NavItem): boolean {
  // Раздел со своей логикой доступа («Настройки»): пункт меню появляется
  // ровно тогда, когда внутри есть хотя бы одна вкладка
  if (item.canAccess) return isSystemAdmin(user) || item.canAccess(user);
  if (item.requireAdmin) return isSystemAdmin(user);
  if (item.resource) return hasAnyViewPermission(user, item.resource);
  return false;
}
