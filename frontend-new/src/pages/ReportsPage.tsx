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
const TABS = [
  { id: 'conversion', labelKey: 'conversion.tab' },
  { id: 'calls', labelKey: 'conversion.calls_tab' },
  { id: 'builder', labelKey: 'report_builder.tab' },
  { id: 'exports', labelKey: 'list_exports.tab' },
  { id: 'projects', labelKey: 'pages.reports.project_report' },
  { id: 'employees', labelKey: 'pages.reports.employee_report' },
];

export default function ReportsPage() {
    const { t } = useTranslation();
    const isMobile = useIsMobile();
    const [searchParams, setSearchParams] = useSearchParams();
    const initial = TABS.findIndex((tab) => tab.id === searchParams.get('tab'));
    const [tabValue, setTabValue] = useState(initial >= 0 ? initial : 0);
    const active = TABS[tabValue].id;

    const change = (value: number) => {
        setTabValue(value);
        setSearchParams({ tab: TABS[value].id }, { replace: true });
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
                        {TABS.map((tab) => <Tab key={tab.id} label={t(tab.labelKey)} />)}
                    </Tabs>
                </Box>
                <Box sx={{ p: isMobile ? 1 : 2 }}>
                    <TabPanel active={active === 'conversion'} isMobile={isMobile}><ConversionReport /></TabPanel>
                    <TabPanel active={active === 'calls'} isMobile={isMobile}><CallStatsReport /></TabPanel>
                    <TabPanel active={active === 'builder'} isMobile={isMobile}><ReportBuilder /></TabPanel>
                    <TabPanel active={active === 'exports'} isMobile={isMobile}><ListExports /></TabPanel>
                    <TabPanel active={active === 'projects'} isMobile={isMobile}><ProjectReport /></TabPanel>
                    <TabPanel active={active === 'employees'} isMobile={isMobile}><EmployeeReport /></TabPanel>
                </Box>
            </Paper>
        </Box>
    );
}
