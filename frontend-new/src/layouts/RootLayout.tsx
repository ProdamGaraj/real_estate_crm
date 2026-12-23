import {
  Box,
  Drawer,
  List,
  ListItem,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  Toolbar,
  AppBar,
  Typography,
  IconButton,
  Menu,
  MenuItem,
  Avatar,
  Divider,
  BottomNavigation,
  BottomNavigationAction,
  Paper,
  SwipeableDrawer,
  CircularProgress,
  Collapse,
} from '@mui/material';
import { Link, Outlet, useNavigate, useLocation } from 'react-router-dom';
import { useState, useMemo, Suspense } from 'react';
import { useTranslation } from 'react-i18next';
import MenuIcon from '@mui/icons-material/Menu';
import MoreHorizIcon from '@mui/icons-material/MoreHoriz';
import ExpandLessIcon from '@mui/icons-material/ExpandLess';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
// Иконки
import LogoutIcon from '@mui/icons-material/Logout';
import AccountCircleIcon from '@mui/icons-material/AccountCircle';
import ManageAccountsIcon from '@mui/icons-material/ManageAccounts';
import { useAuthStore } from '../store/authStore';
import MyProfileDialog from '../components/permissions/MyProfileDialog';
import HelpButton from '../components/handbook/HelpButton';
import HelpPanel from '../components/handbook/HelpPanel';
import LiveCallWindow from '../components/calls/LiveCallWindow';
import { canOpenNavItem, NAV_GROUPS, navItems } from './navItems';
import type { NavItem } from './navItems';
import LanguageSwitcher from '../components/LanguageSwitcher';
import ShiftButton from '../components/distribution/ShiftButton';
import ThemeSwitcher from '../components/ThemeSwitcher';
import { useIsMobile, DRAWER_WIDTH, BOTTOM_NAV_HEIGHT } from '../hooks/useMobile';

const drawerWidth = DRAWER_WIDTH;

const COLLAPSED_GROUPS_KEY = 'nav:collapsedGroups';

export default function RootLayout() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const location = useLocation();
  const { user, logout } = useAuthStore();
  const [anchorEl, setAnchorEl] = useState<null | HTMLElement>(null);
  const [mobileDrawerOpen, setMobileDrawerOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const isMobile = useIsMobile();
  const [collapsedGroups, setCollapsedGroups] = useState<string[]>(() => {
    try {
      return JSON.parse(localStorage.getItem(COLLAPSED_GROUPS_KEY) || '[]');
    } catch {
      return [];
    }
  });
  const toggleGroup = (group: string) => {
    setCollapsedGroups((current) => {
      const next = current.includes(group) ? current.filter((g) => g !== group) : [...current, group];
      localStorage.setItem(COLLAPSED_GROUPS_KEY, JSON.stringify(next));
      return next;
    });
  };

  // Фильтруем пункты меню на основе прав доступа
  const visibleNavItems = useMemo(() => navItems.filter((item) => canOpenNavItem(user, item)), [user]);

  // Пункты для Bottom Navigation (первые 4 + "Ещё")
  const bottomNavItems = useMemo(() => {
    return visibleNavItems.slice(0, 4);
  }, [visibleNavItems]);

  // Определяем текущий активный пункт для bottom nav
  const getCurrentBottomNavValue = () => {
    const currentPath = location.pathname;
    const index = bottomNavItems.findIndex(item => currentPath.startsWith(item.path.split('?')[0]));
    if (index !== -1) return index;
    // Если текущий путь не в первых 4, возвращаем "Ещё" (индекс 4)
    const isInMoreMenu = visibleNavItems.slice(4).some(item => 
      currentPath.startsWith(item.path.split('?')[0])
    );
    return isInMoreMenu ? 4 : 0;
  };

  const handleMenuOpen = (event: React.MouseEvent<HTMLElement>) => {
    setAnchorEl(event.currentTarget);
  };

  const handleMenuClose = () => {
    setAnchorEl(null);
  };

  const handleLogout = async () => {
    await logout();
    navigate('/login');
  };

  const handleMobileDrawerToggle = () => {
    setMobileDrawerOpen(!mobileDrawerOpen);
  };

  const handleMobileDrawerClose = () => {
    setMobileDrawerOpen(false);
  };

  const handleMobileDrawerOpen = () => {
    setMobileDrawerOpen(true);
  };

  const handleBottomNavChange = (_event: React.SyntheticEvent, newValue: number) => {
    if (newValue === 4) {
      // "Ещё" - открываем drawer
      setMobileDrawerOpen(true);
    } else {
      navigate(bottomNavItems[newValue].path);
    }
  };

  const getUserDisplayName = () => {
    if (user?.user_full_name) {
      return user.user_full_name;
    }
    return user?.user_username || t('common.user');
  };

  const getUserInitials = () => {
    if (user?.user_full_name) {
      const parts = user.user_full_name.split(' ');
      if (parts.length >= 2) {
        return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
      }
      return user.user_full_name.substring(0, 2).toUpperCase();
    }
    if (user?.user_username) {
      return user.user_username.substring(0, 2).toUpperCase();
    }
    return 'UN';
  };

  // Текущий раздел — подпись в шапке («— ЗАЯВКИ»)
  const currentItem = visibleNavItems.find((item) => location.pathname.startsWith(item.path.split('?')[0]));

  const renderNavItem = (item: NavItem) => {
    const itemPath = item.path.split('?')[0];
    const isActive = location.pathname.startsWith(itemPath);
    return (
      <ListItem key={item.textKey} disablePadding sx={{ px: 1 }}>
        <ListItemButton
          component={Link}
          to={item.path}
          selected={isActive}
          onClick={isMobile ? handleMobileDrawerClose : undefined}
          sx={{ borderRadius: 2, py: 0.75, '&.Mui-selected .MuiListItemText-primary': { fontWeight: 700 } }}
        >
          <ListItemIcon sx={{ minWidth: 36, '& svg': { fontSize: 20 } }}>{item.icon}</ListItemIcon>
          <ListItemText primary={t(item.textKey)} slotProps={{ primary: { variant: 'body2' } }} />
        </ListItemButton>
      </ListItem>
    );
  };

  // Контент drawer (общий для desktop и mobile): разделы сгруппированы,
  // группу можно свернуть — выбор запоминается
  const drawerContent = (
    <Box sx={{ overflow: 'auto', py: 1 }}>
      {NAV_GROUPS.map((group) => {
        const items = visibleNavItems.filter((item) => item.group === group);
        if (items.length === 0) return null;
        const collapsed = collapsedGroups.includes(group);
        const hasActive = items.some((item) => location.pathname.startsWith(item.path.split('?')[0]));
        return (
          <Box key={group} sx={{ mb: 0.5 }}>
            <ListItemButton onClick={() => toggleGroup(group)} sx={{ py: 0.5, px: 2.5, minHeight: 32 }}>
              <Typography
                variant="overline"
                sx={{ flex: 1, fontSize: '0.68rem', lineHeight: 2, color: hasActive ? 'primary.main' : 'text.secondary' }}
              >
                {t(`nav.groups.${group}`)}
              </Typography>
              {collapsed ? <ExpandMoreIcon sx={{ fontSize: 18, color: 'text.secondary' }} />
                : <ExpandLessIcon sx={{ fontSize: 18, color: 'text.secondary' }} />}
            </ListItemButton>
            <Collapse in={!collapsed || hasActive}>
              <List disablePadding dense>{items.map(renderNavItem)}</List>
            </Collapse>
          </Box>
        );
      })}
      <List disablePadding dense sx={{ mt: 1 }}>
        {visibleNavItems.filter((item) => item.group === null).map(renderNavItem)}
      </List>
    </Box>
  );

  return (
    <Box sx={{ display: 'flex', bgcolor: 'background.default', height: '100vh', overflow: 'hidden' }}>
      {/* AppBar с информацией о пользователе */}
      <AppBar
        position="fixed"
        sx={{
          zIndex: (theme) => theme.zIndex.drawer + 1,
          bgcolor: 'background.paper',
          color: 'text.primary',
          boxShadow: 1,
        }}
      >
        <Toolbar>
          {/* Hamburger menu для mobile */}
          {isMobile && (
            <IconButton
              color="inherit"
              aria-label="open drawer"
              edge="start"
              onClick={handleMobileDrawerToggle}
              sx={{ mr: 2 }}
            >
              <MenuIcon />
            </IconButton>
          )}

          <Typography 
            variant="h6" 
            noWrap 
            component="div" 
            sx={{ 
              flexGrow: 1, 
              fontWeight: 'bold',
              fontSize: isMobile ? '1rem' : '1.25rem'
            }}
          >
            {t('nav.app_title')}
            {/* Раздел, в котором находимся: подсказка, где ты, при открытой панели */}
            {!isMobile && currentItem && (
              <Typography
                component="span"
                variant="overline"
                sx={{ ml: 3, color: 'text.secondary', fontSize: '0.75rem', verticalAlign: 'middle',
                  '&::before': { content: '""', display: 'inline-block', width: 22, height: 2, bgcolor: 'primary.main',
                    mr: 1.25, verticalAlign: 'middle' } }}
              >
                {t(currentItem.textKey)}
              </Typography>
            )}
          </Typography>

          {/* «На смене» — только участникам очереди заявок */}
          <ShiftButton />

          {/* «?» — глава учебника о текущем разделе, рядом со страницей */}
          <HelpButton />

          {/* Theme Switcher - скрыт на очень маленьких экранах */}
          <Box sx={{ display: { xs: 'none', sm: 'block' } }}>
            <ThemeSwitcher />
          </Box>

          {/* Language Switcher */}
          <LanguageSwitcher />

          {/* Информация о пользователе */}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            {/* Имя пользователя скрыто на mobile */}
            <Typography 
              variant="body2" 
              sx={{ 
                mr: 1,
                display: { xs: 'none', sm: 'block' }
              }}
            >
              {getUserDisplayName()}
            </Typography>
            <IconButton onClick={handleMenuOpen} size="small">
              <Avatar sx={{ width: 32, height: 32, bgcolor: 'primary.main' }}>
                {getUserInitials()}
              </Avatar>
            </IconButton>
          </Box>

          {/* Меню пользователя */}
          <Menu
            anchorEl={anchorEl}
            open={Boolean(anchorEl)}
            onClose={handleMenuClose}
            anchorOrigin={{
              vertical: 'bottom',
              horizontal: 'right',
            }}
            transformOrigin={{
              vertical: 'top',
              horizontal: 'right',
            }}
          >
            <MenuItem disabled>
              <AccountCircleIcon sx={{ mr: 1 }} />
              {user?.email || t('nav.no_email')}
            </MenuItem>
            {user?.company_name && (
              <MenuItem disabled>
                <Typography variant="body2" color="text.secondary">
                  {t('nav.company_label')} {user.company_name}
                </Typography>
              </MenuItem>
            )}
            {user?.department_name && (
              <MenuItem disabled>
                <Typography variant="body2" color="text.secondary">
                  {t('nav.department_label')} {user.department_name}
                </Typography>
              </MenuItem>
            )}
            {/* Theme switcher в меню для mobile */}
            {isMobile && (
              <>
                <Divider />
                <MenuItem>
                  <ThemeSwitcher />
                </MenuItem>
              </>
            )}
            <Divider />
            <MenuItem onClick={() => { handleMenuClose(); setProfileOpen(true); }}>
              <ManageAccountsIcon sx={{ mr: 1 }} />
              {t('nav.my_profile')}
            </MenuItem>
            <MenuItem onClick={handleLogout}>
              <LogoutIcon sx={{ mr: 1 }} />
              {t('nav.logout')}
            </MenuItem>
          </Menu>
          <MyProfileDialog open={profileOpen} onClose={() => setProfileOpen(false)} />
        </Toolbar>
      </AppBar>

      {/* Боковое меню - Desktop (permanent) */}
      {!isMobile && (
        <Drawer
          variant="permanent"
          sx={{
            width: drawerWidth,
            flexShrink: 0,
            '& .MuiDrawer-paper': {
              width: drawerWidth,
              boxSizing: 'border-box',
            },
          }}
        >
          <Toolbar />
          {drawerContent}
        </Drawer>
      )}

      {/* Боковое меню - Mobile (swipeable) */}
      {isMobile && (
        <SwipeableDrawer
          variant="temporary"
          open={mobileDrawerOpen}
          onOpen={handleMobileDrawerOpen}
          onClose={handleMobileDrawerClose}
          ModalProps={{
            keepMounted: true, // Better performance on mobile
          }}
          sx={{
            '& .MuiDrawer-paper': {
              width: drawerWidth,
              boxSizing: 'border-box',
            },
          }}
        >
          <Toolbar />
          {drawerContent}
        </SwipeableDrawer>
      )}

      {/* Основной контент */}
      <Box 
        component="main" 
        sx={{
          flexGrow: 1,
          // Сверху и по бокам плотнее: на ноутбуке календари и доски
          // должны помещаться без прокрутки страницы
          px: isMobile ? 2 : 3,
          pt: isMobile ? 2 : 2,
          pb: isMobile ? `${BOTTOM_NAV_HEIGHT + 16}px` : 3,
          bgcolor: 'background.default',
          overflow: 'auto',
          display: 'flex',
          flexDirection: 'column',
          width: '100%',
        }}
      >
        <Toolbar />
        {/*
          Разделы загружаются отдельными файлами (см. App.tsx): пока файл
          раздела скачивается, на его месте показывается индикатор
        */}
        <Suspense
          fallback={
            <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center',
                       flexGrow: 1, minHeight: 200 }}>
              <CircularProgress />
            </Box>
          }
        >
          <Outlet />
        </Suspense>
      </Box>

      <HelpPanel />

      {/* Входящий звонок — поверх любого раздела */}
      <LiveCallWindow />

      {/* Bottom Navigation для mobile */}
      {isMobile && (
        <Paper 
          sx={{ 
            position: 'fixed', 
            bottom: 0, 
            left: 0, 
            right: 0,
            zIndex: (theme) => theme.zIndex.drawer + 1,
          }} 
          elevation={3}
        >
          <BottomNavigation
            showLabels
            value={getCurrentBottomNavValue()}
            onChange={handleBottomNavChange}
            sx={{
              height: BOTTOM_NAV_HEIGHT,
              '& .MuiBottomNavigationAction-root': {
                minWidth: 'auto',
                px: 1,
              },
              '& .MuiBottomNavigationAction-label': {
                fontSize: '0.65rem',
                '&.Mui-selected': {
                  fontSize: '0.7rem',
                },
              },
            }}
          >
            {bottomNavItems.map((item) => (
              <BottomNavigationAction
                key={item.textKey}
                label={t(item.textKey)}
                icon={item.icon}
              />
            ))}
            {visibleNavItems.length > 4 && (
              <BottomNavigationAction
                label={t('nav.more')}
                icon={<MoreHorizIcon />}
              />
            )}
          </BottomNavigation>
        </Paper>
      )}
    </Box>
  );
}