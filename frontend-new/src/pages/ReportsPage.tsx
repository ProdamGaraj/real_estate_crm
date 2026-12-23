import { useState } from 'react';
import { Box, Typography, Paper, Tabs, Tab } from '@mui/material';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router-dom';
import ProjectReport from '../components/reports/ProjectReport';
import EmployeeReport from '../components/reports/EmployeeReport';
import ReportBuilder from '../components/reports/ReportBuilder';
import ListExports from '../components/reports/ListExports';
import ConversionReport from '../components/reports/ConversionReport';
import CallStatsReport from '../components/reports/CallStatsReport';
import PaymentsReport from '../components/reports/PaymentsReport';
import { useAuthStore } from '../store/authStore';
import { hasPermission } from '../utils/permissions';
import { useIsMobile } from '../hooks/useMobile';

interface TabPanelProps {
  children?: React.ReactNode;
  active: boolean;
  isMobile?: boolean;
}

function TabPanel({ children, active, isMobile = false }: TabPanelProps) {
  return (
    <div role="tabpanel" hidden={!active}>
      {active && (
        <Box sx={{ pt: isMobile ? 1 : 3 }}>
          {children}
        </Box>
      )}
    </div>
  );
}

// Сначала — конверсия и звонки (их просил заказчик), затем отчёты на данных
// дашборда и выгрузки списков; план-факт — следом. Вкладка — в адресе (?tab=),
// чтобы на отчёт можно было дать ссылку
const TABS: { id: string; labelKey: string; resource?: 'PAYMENT' }[] = [
  { id: 'conversion', labelKey: 'conversion.tab' },
  { id: 'calls', labelKey: 'conversion.calls_tab' },
  // Список платежей — только тем, кто видит платежи
  { id: 'payments', labelKey: 'payments_report.tab', resource: 'PAYMENT' },
  { id: 'builder', labelKey: 'report_builder.tab' },
  { id: 'exports', labelKey: 'list_exports.tab' },
  { id: 'projects', labelKey: 'pages.reports.project_report' },
  { id: 'employees', labelKey: 'pages.reports.employee_report' },
];

export default function ReportsPage() {
    const { t } = useTranslation();
    const isMobile = useIsMobile();
    const [searchParams, setSearchParams] = useSearchParams();
    const { user } = useAuthStore();
    const tabs = TABS.filter((tab) => !tab.resource || hasPermission(user, 'VIEW', tab.resource));
    const initial = tabs.findIndex((tab) => tab.id === searchParams.get('tab'));
    const [tabValue, setTabValue] = useState(initial >= 0 ? initial : 0);
    const active = tabs[Math.min(tabValue, tabs.length - 1)].id;

    const change = (value: number) => {
        setTabValue(value);
        setSearchParams({ tab: tabs[value].id }, { replace: true });
    };

    return (
        <Box>
            <Typography variant={isMobile ? 'h5' : 'h4'} sx={{ mb: isMobile ? 1 : 2 }}>{t('pages.reports.title')}</Typography>
            <Paper>
                <Box sx={{ borderBottom: 1, borderColor: 'divider' }}>
                    <Tabs
                        value={tabValue}
                        onChange={(_e, newValue) => change(newValue)}
                        variant="scrollable"
                        allowScrollButtonsMobile
                    >
                        {tabs.map((tab) => <Tab key={tab.id} label={t(tab.labelKey)} />)}
                    </Tabs>
                </Box>
                <Box sx={{ p: isMobile ? 1 : 2 }}>
                    <TabPanel active={active === 'conversion'} isMobile={isMobile}><ConversionReport /></TabPanel>
                    <TabPanel active={active === 'calls'} isMobile={isMobile}><CallStatsReport /></TabPanel>
                    <TabPanel active={active === 'payments'} isMobile={isMobile}><PaymentsReport /></TabPanel>
                    <TabPanel active={active === 'builder'} isMobile={isMobile}><ReportBuilder /></TabPanel>
                    <TabPanel active={active === 'exports'} isMobile={isMobile}><ListExports /></TabPanel>
                    <TabPanel active={active === 'projects'} isMobile={isMobile}><ProjectReport /></TabPanel>
                    <TabPanel active={active === 'employees'} isMobile={isMobile}><EmployeeReport /></TabPanel>
                </Box>
            </Paper>
        </Box>
    );
}
