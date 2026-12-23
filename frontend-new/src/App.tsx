import { lazy } from 'react';
import { createBrowserRouter, RouterProvider, Navigate, Outlet } from 'react-router-dom';
// Импорт макетов и страниц
import RootLayout from './layouts/RootLayout';
import ErrorPage from './pages/ErrorPage';
import LoginPage from './pages/auth/LoginPage';
import PasswordResetRequestPage from './pages/auth/PasswordResetRequestPage';
import PasswordResetConfirmPage from './pages/auth/PasswordResetConfirmPage';

// Страницы разделов загружаются по требованию.
//
// Раньше здесь были обычные импорты, и сборка складывала все экраны в один
// файл на 2,5 МБ: при входе браузер скачивал и разбирал весь CRM целиком,
// включая таблицы, графики и календари тех разделов, куда сотрудник в этот
// день не заходил. Теперь на каждый раздел приходится свой файл, который
// подгружается при первом открытии. Экран входа и каркас остаются обычными
// импортами: без них страницу всё равно не показать.
// Ожидание загрузки показывает RootLayout (Suspense вокруг Outlet).
const DashboardPage = lazy(() => import('./pages/DashboardPage'));
const ClientsPage = lazy(() => import('./pages/ClientsPage'));
const ClientDetailPage = lazy(() => import('./pages/ClientDetailPage'));
const ApplicationsPage = lazy(() => import('./pages/ApplicationsPage'));
const ApplicationDetailPage = lazy(() => import('./pages/ApplicationDetailPage'));
const DealsPage = lazy(() => import('./pages/DealsPage'));
const DealDetailPage = lazy(() => import('./pages/DealDetailPage'));
const BookingsPage = lazy(() => import('./pages/BookingsPage'));
const BookingDetailPage = lazy(() => import('./pages/BookingDetailPage'));
const ProjectsPage = lazy(() => import('./pages/ProjectsPage'));
const ProjectDetailPage = lazy(() => import('./pages/ProjectDetailPage'));
const BuildingDetailPage = lazy(() => import('./pages/BuildingDetailPage'));
const SettingsPage = lazy(() => import('./pages/SettingsPage'));
const DiscountsPage = lazy(() => import('./pages/DiscountsPage'));
const DiscountDetailPage = lazy(() => import('./pages/DiscountDetailPage'));
const MeetingsPage = lazy(() => import('./pages/MeetingsPage'));
const TasksPage = lazy(() => import('./pages/TasksPage'));
const CallsPage = lazy(() => import('./pages/CallsPage'));
const TaskDetailPage = lazy(() => import('./pages/TaskDetailPage'));
const FinancesPage = lazy(() => import('./pages/FinancesPage'));
const PaymentDetailPage = lazy(() => import('./pages/PaymentDetailPage'));
const ReportsPage = lazy(() => import('./pages/ReportsPage'));
const HandbookPage = lazy(() => import('./pages/HandbookPage'));
// Permissions pages
const CompanyDetailPage = lazy(() => import('./pages/permissions/CompanyDetailPage'));
const RoleDetailPage = lazy(() => import('./pages/permissions/RoleDetailPage'));
// Auth
import ProtectedRoute from './components/ProtectedRoute';
import PermissionRoute from './components/PermissionRoute';
import SmartRedirect from './components/SmartRedirect';
import { canAccessSettings } from './utils/settingsTabs';

// Компонент-обертка для защиты маршрутов (используя новую систему авторизации)
const ProtectedRouteWrapper = () => {
  return (
    <ProtectedRoute>
      <Outlet />
    </ProtectedRoute>
  );
};

// Определяем все маршруты приложения
const router = createBrowserRouter([
  {
    path: '/login',
    element: <LoginPage />,
    errorElement: <ErrorPage />,
  },
  {
    path: '/forgot-password',
    element: <PasswordResetRequestPage />,
    errorElement: <ErrorPage />,
  },
  {
    path: '/reset-password/:uid/:token',
    element: <PasswordResetConfirmPage />,
    errorElement: <ErrorPage />,
  },
  {
    path: '/',
    element: <RootLayout />,
    errorElement: <ErrorPage />,
    children: [
      {
        element: <ProtectedRouteWrapper />,
        // Сбой одного раздела не убирает меню: из него можно уйти в другой
        errorElement: <ErrorPage />,
        children: [
          { index: true, element: <SmartRedirect /> },
          {
            path: 'dashboard',
            element: (
              <PermissionRoute resource="DASHBOARD" action="VIEW">
                <DashboardPage />
              </PermissionRoute>
            )
          },
          {
            // Карточка — дочерний маршрут: открывается панелью поверх списка
            path: 'clients',
            element: (
              <PermissionRoute resource="CLIENT" action="VIEW">
                <ClientsPage />
              </PermissionRoute>
            ),
            children: [{ path: ':clientId', element: <ClientDetailPage /> }],
          },
          {
            // Карточка — дочерний маршрут: открывается панелью поверх списка
            path: 'applications',
            element: (
              <PermissionRoute resource="APPLICATION" action="VIEW">
                <ApplicationsPage />
              </PermissionRoute>
            ),
            children: [{ path: ':applicationId', element: <ApplicationDetailPage /> }],
          },
          {
            path: 'meetings',
            element: (
              <PermissionRoute resource="MEETING" action="VIEW">
                <MeetingsPage />
              </PermissionRoute>
            )
          },
          {
            // Карточка — дочерний маршрут: открывается панелью поверх списка
            path: 'tasks',
            element: (
              <PermissionRoute resource="TASK" action="VIEW">
                <TasksPage />
              </PermissionRoute>
            ),
            children: [{ path: ':id', element: <TaskDetailPage /> }],
          },
          {
            path: 'calls',
            element: (
              <PermissionRoute resource="CALL" action="VIEW">
                <CallsPage />
              </PermissionRoute>
            )
          },
          {
            // Карточка — дочерний маршрут: открывается панелью поверх списка
            path: 'bookings',
            element: (
              <PermissionRoute resource="BOOKING" action="VIEW">
                <BookingsPage />
              </PermissionRoute>
            ),
            children: [{ path: ':bookingId', element: <BookingDetailPage /> }],
          },
          {
            // Карточка — дочерний маршрут: открывается панелью поверх списка
            path: 'deals',
            element: (
              <PermissionRoute resource="DEAL" action="VIEW">
                <DealsPage />
              </PermissionRoute>
            ),
            children: [{ path: ':dealId', element: <DealDetailPage /> }],
          },
          {
            path: 'projects',
            element: (
              <PermissionRoute resource="PROJECT" action="VIEW">
                <ProjectsPage />
              </PermissionRoute>
            )
          },
          {
            path: 'projects/:projectId',
            element: (
              <PermissionRoute resource="PROJECT" action="VIEW">
                <ProjectDetailPage />
              </PermissionRoute>
            )
          },
          {
            path: 'projects/:projectId/buildings/:buildingId',
            element: (
              <PermissionRoute resource="BUILDING" action="VIEW">
                <BuildingDetailPage />
              </PermissionRoute>
            )
          },
          {
            path: 'finances',
            element: (
              <PermissionRoute resource="PAYMENT" action="VIEW">
                <FinancesPage />
              </PermissionRoute>
            )
          },
          {
            path: 'finances/:paymentId',
            element: (
              <PermissionRoute resource="PAYMENT" action="VIEW">
                <PaymentDetailPage />
              </PermissionRoute>
            )
          },
          {
            path: 'reports',
            element: (
              <PermissionRoute resource="REPORT" action="VIEW">
                <ReportsPage />
              </PermissionRoute>
            )
          },
          {
            // Учебники открыты всем; документы внутри — по праву «Документация»
            path: 'handbook',
            element: <HandbookPage />,
          },
          {
            path: 'settings',
            element: (
              // Раздел открыт тем, кто ведёт хотя бы одну настройку;
              // прав, выданных ради форм, для этого недостаточно
              <PermissionRoute canAccess={canAccessSettings}>
                <SettingsPage />
              </PermissionRoute>
            )
          },
          {
            path: 'discounts',
            element: (
              <PermissionRoute resource="DISCOUNT" action="VIEW">
                <DiscountsPage />
              </PermissionRoute>
            )
          },
          {
            path: 'discounts/:discountId',
            element: (
              <PermissionRoute resource="DISCOUNT" action="VIEW">
                <DiscountDetailPage />
              </PermissionRoute>
            )
          },
          // Permissions routes
          {
            path: 'permissions/companies/:id',
            element: (
              <PermissionRoute requireAdmin>
                <CompanyDetailPage />
              </PermissionRoute>
            )
          },
          {
            path: 'permissions/roles/:id',
            element: (
              <PermissionRoute requireAdmin>
                <RoleDetailPage />
              </PermissionRoute>
            )
          },
        ],
      },
    ],
  },
  {
    path: '*',
    element: <Navigate to="/" replace />,
  },
]);

function App() {
  return <RouterProvider router={router} />;
}

export default App;