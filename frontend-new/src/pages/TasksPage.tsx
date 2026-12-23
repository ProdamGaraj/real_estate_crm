import React, { useState, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Box,
  Tabs,
  Tab,
  Typography,
  Button,
  Chip,
  IconButton,
  Tooltip,
  Alert,
  Stack,
  TextField,
} from '@mui/material';
import {
  Add as AddIcon,
  Refresh as RefreshIcon,
} from '@mui/icons-material';
import { useQuery, keepPreviousData } from '@tanstack/react-query';
import { useDebouncedValue } from '../hooks/useDebounce';
import { getTasks, getKanbanData, getTaskStats, getTaskById } from '../api/tasks';
import TaskListView from '../components/tasks/TaskListView';
import TaskKanbanView from '../components/tasks/TaskKanbanView';
import TaskCalendarView from '../components/tasks/TaskCalendarView';
import TaskFilterForm from '../components/tasks/TaskFilterForm';
import PeopleFilter from '../components/common/PeopleFilter';
import { joinPeople, peopleNames, splitPeople, usePeopleOptions } from '../hooks/usePeopleOptions';
import { TaskFormDialog } from '../components/tasks/TaskFormDialog';
import FilterBar from '../components/common/FilterBar';
import ExportButton from '../components/common/ExportButton';
import { asDate, buildChips, byId } from '../utils/filterChips';
import { getCompanies } from '../api/permissions';
import type { Task, TaskFilters } from '../api/tasks';
import { extractApiError } from '../utils/apiError';
import { hasAnyViewPermission, isSystemAdmin } from '../utils/permissions';
import { useAuthStore } from '../store/authStore';
import { useIsMobile } from '../hooks/useMobile';
import DetailPanel from '../components/common/DetailPanel';
import { useDetailOutlet } from '../hooks/useDetailOutlet';

interface TabPanelProps {
  children?: React.ReactNode;
  index: number;
  value: number;
  isMobile?: boolean;
}

function TabPanel(props: TabPanelProps) {
  const { children, value, index, isMobile = false, ...other } = props;

  return (
    <div
      role="tabpanel"
      hidden={value !== index}
      id={`tasks-tabpanel-${index}`}
      aria-labelledby={`tasks-tab-${index}`}
      {...other}
    >
      {value === index && <Box sx={{ pt: isMobile ? 1 : 1.5 }}>{children}</Box>}
    </div>
  );
}

// Какой вид задач открывать: 0 — список, 1 — канбан, 2 — календарь
const TASKS_VIEW_KEY = 'tasks:view';

const TasksPage: React.FC = () => {
  const { t } = useTranslation();
  const isMobile = useIsMobile();
  // Карточка открывается панелью поверх списка (дочерний маршрут)
  const panel = useDetailOutlet('/tasks');
  // Вид по умолчанию — канбан (вкладка 1). Выбранный вручную вид
  // запоминается; на телефоне список не показывается, там тоже канбан
  const [tabValue, setTabValue] = useState(() => {
    const saved = localStorage.getItem(TASKS_VIEW_KEY);
    const view = saved === null ? 1 : Number(saved);
    return [0, 1, 2].includes(view) && !(isMobile && view === 0) ? view : 1;
  });
  const [filters, setFilters] = useState<TaskFilters>({});
  const [createDialogOpen, setCreateDialogOpen] = useState(false);
  const [editDialogOpen, setEditDialogOpen] = useState(false);
  const [editingTask, setEditingTask] = useState<Task | null>(null);

  // Экран стал узким — со списка переходим на канбан. Только в этот момент:
  // открыть список на телефоне вручную по-прежнему можно
  useEffect(() => {
    if (isMobile) setTabValue((current) => (current === 0 ? 1 : current));
  }, [isMobile]);

  const { user } = useAuthStore();

  // Проверка прав
  const canView = hasAnyViewPermission(user, 'TASK');

  // В запрос фильтры уходят с задержкой, на экране меняются сразу
  const debouncedFilters = useDebouncedValue(filters);

  // Запросы данных
  const {
    data: tasks,
    isLoading: tasksLoading,
    error: tasksError,
    refetch: refetchTasks,
  } = useQuery({
    // Все запросы задач начинаются с 'tasks': одно сброшенное ['tasks']
    // обновляет и список, и доску, и календарь, и счётчики
    queryKey: ['tasks', 'list', debouncedFilters],
    queryFn: () => getTasks(debouncedFilters),
    enabled: canView && tabValue === 0,
    // Смена фильтра — новый ключ запроса: без этого список на миг пустел
    placeholderData: keepPreviousData,
  });

  const {
    data: kanbanData,
    isLoading: kanbanLoading,
    error: kanbanError,
    refetch: refetchKanban,
  } = useQuery({
    queryKey: ['tasks', 'kanban', debouncedFilters],
    queryFn: () => getKanbanData(debouncedFilters),
    enabled: canView && tabValue === 1,
    placeholderData: keepPreviousData,
  });

  const {
    data: stats,
    error: statsError,
    refetch: refetchStats,
  } = useQuery({
    queryKey: ['tasks', 'stats'],
    queryFn: getTaskStats,
    enabled: canView,
  });

  const handleTabChange = (_event: React.SyntheticEvent, newValue: number) => {
    setTabValue(newValue);
    localStorage.setItem(TASKS_VIEW_KEY, String(newValue));
  };

  const handleRefresh = () => {
    if (tabValue === 0) {
      refetchTasks();
    } else if (tabValue === 1) {
      refetchKanban();
    }
    refetchStats();
  };

  // Поле окна фильтров меняет отбор сразу; пустое значение снимает его
  const handleFilterChange = (patch: Partial<TaskFilters>) => setFilters((current) => {
    const next = { ...current, ...patch } as Record<string, unknown>;
    Object.keys(patch).forEach((key) => { if (next[key] === undefined) delete next[key]; });
    return next as TaskFilters;
  });

  // Метки включённых отборов
  const clearTaskFilter = (key: string) => setFilters((current) => {
    const next = { ...current } as Record<string, unknown>;
    delete next[key];
    return next as TaskFilters;
  });
  const people = usePeopleOptions('/tasks/', canView);
  const creators = usePeopleOptions('/tasks/', canView, 'creator');
  // Тот же запрос, что в окне фильтров: метка показывает название компании, а не номер
  const { data: companies } = useQuery({ queryKey: ['companies'], queryFn: () => getCompanies(), enabled: isSystemAdmin(user) });
  const taskChips = buildChips(filters as Record<string, unknown>, [
    { key: 'assignee', label: t('kanban.assignees'), format: (value) => peopleNames(people, value) },
    { key: 'status', label: t('common.status'), format: (value) => (value as string[]).map((code) => t(`statuses.task.${code}`)).join(', ') },
    { key: 'priority', label: t('pages.tasks.priority'),
      format: (value) => (value as string[]).map((code) => t(`statuses.task_priority.${code}`)).join(', ') },
    { key: 'deadline_from', label: t('pages.tasks.deadline_from'), format: asDate },
    { key: 'deadline_to', label: t('pages.tasks.deadline_to'), format: asDate },
    { key: 'tags', label: t('pages.tasks.tags', { defaultValue: 'Теги' }) },
    { key: 'is_overdue', label: t('pages.tasks.overdue'), format: () => '' },
    { key: 'creator', label: t('pages.tasks.author'), format: (value) => peopleNames(creators, value) },
    { key: 'created_at_after', label: t('list_filters.created_from'), format: asDate },
    { key: 'created_at_before', label: t('list_filters.created_to'), format: asDate },
    { key: 'link', label: t('task_link.linked_to') },
    { key: 'company', label: t('common.company'), format: byId(companies, (row) => row.name) },
  ], clearTaskFilter);

  // «Сбросить все» не трогает отбор по сотрудникам: его снимают в меню кнопки («Все»)
  const handleResetFilters = () => {
    setFilters((current) => (current.assignee ? { assignee: current.assignee } : {}));
  };

  if (!canView) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">
          {t('pages.tasks.no_view_permission')}
        </Alert>
      </Box>
    );
  }

  // Показываем ошибки если есть
  if (tasksError || kanbanError || statsError) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">
          {t('errors.error_prefix')} {(tasksError as Error)?.message || (kanbanError as Error)?.message || (statsError as Error)?.message}
        </Alert>
      </Box>
    );
  }

  return (
    <Box sx={{ p: isMobile ? 1 : 0 }}>
      {/* Заголовок: счётчики в одну строку с названием, чтобы доска начиналась выше */}
      <Stack 
        direction={isMobile ? 'column' : 'row'} 
        justifyContent="space-between" 
        alignItems={isMobile ? 'stretch' : 'center'} 
        spacing={2}
        sx={{ mb: 1.5 }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, flexWrap: 'wrap' }}>
          <Typography variant={isMobile ? 'h5' : 'h4'}>
            {t('pages.tasks.title')}
          </Typography>
          {stats && (
            <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
              <Chip label={`${t('pages.tasks.total_count')} ${stats.total}`} color="default" size="small" />
              <Chip label={`${t('pages.tasks.my_tasks')} ${stats.my_tasks}`} color="primary" size="small" />
              {stats.overdue > 0 && (
                <Chip label={`${t('pages.tasks.overdue_count')} ${stats.overdue}`} color="error" size="small" />
              )}
            </Box>
          )}
        </Box>
        <Stack direction="row" spacing={1} justifyContent={isMobile ? 'flex-end' : 'flex-start'}>
          <Tooltip title={t('common.refresh')}>
            <IconButton onClick={handleRefresh} size={isMobile ? 'small' : 'medium'}>
              <RefreshIcon />
            </IconButton>
          </Tooltip>
          <Button
            variant="contained"
            startIcon={!isMobile && <AddIcon />}
            onClick={() => setCreateDialogOpen(true)}
            size={isMobile ? 'small' : 'medium'}
          >
            {isMobile ? <AddIcon /> : t('pages.tasks.create_task')}
          </Button>
        </Stack>
      </Stack>

      {/* Вкладки; поиск, «Фильтры», исполнители и Excel — строкой ниже */}
      <Box sx={{ borderBottom: 1, borderColor: 'divider', mb: 1.5, display: 'flex', alignItems: 'center',
        columnGap: 2, rowGap: 1, flexWrap: 'wrap' }}>
        <Tabs 
          value={tabValue} 
          onChange={handleTabChange}
          variant={isMobile ? 'fullWidth' : 'standard'}
          sx={isMobile ? { width: '100%' } : undefined}
        >
          <Tab label={t('pages.tasks.list_view')} />
          <Tab label={t('pages.tasks.kanban_view')} />
          {!isMobile && <Tab label={t('pages.tasks.calendar_view')} />}
        </Tabs>
      </Box>

      {/* Фильтры одной строкой: поиск на виду, остальное — окном */}
      <FilterBar
        quick={(
          <TextField
            fullWidth size="small" label={t('pages.tasks.search_placeholder', { defaultValue: t('common.search') })}
            value={filters.search || ''}
            onChange={(event) => setFilters((current) => ({ ...current, search: event.target.value || undefined }))}
          />
        )}
        // Кто выбран — видно на кнопке сотрудников; метка остаётся только в окне выгрузки
        chips={taskChips.filter((chip) => chip.key !== 'assignee')}
        people={<PeopleFilter label={t('kanban.assignees')} options={people} value={splitPeople(filters.assignee)}
            onChange={(keys) => handleFilterChange({ assignee: joinPeople(keys) })} storageKey="tasks" />}
        onReset={handleResetFilters}
        title={t('pages.tasks.filters_title')}
        actions={<ExportButton resource="TASK" endpoint="/tasks/" filters={debouncedFilters} storageKey="tasks"
          chips={taskChips} search={debouncedFilters.search} />}
      >
        <TaskFilterForm filters={filters} onChange={handleFilterChange} />
      </FilterBar>

      {/* Содержимое вкладок */}
      <TabPanel value={tabValue} index={0} isMobile={isMobile}>
        <TaskListView
          tasks={tasks || []}
          loading={tasksLoading}
          onRefresh={refetchTasks}
          onEdit={async (item) => {
            // В списке приходит краткая запись: форма редактирования нужна полная,
            // иначе при сохранении потеряются описание, наблюдатели и прочие поля
            try {
              setEditingTask(await getTaskById(item.id));
              setEditDialogOpen(true);
            } catch (error) {
              alert(extractApiError(error, t('errors.error_occurred')));
            }
          }}
        />
      </TabPanel>

      <TabPanel value={tabValue} index={1} isMobile={isMobile}>
        <TaskKanbanView
          columns={kanbanData || []}
          loading={kanbanLoading}
          onRefresh={refetchKanban}
        />
      </TabPanel>

      {!isMobile && (
        <TabPanel value={tabValue} index={2} isMobile={isMobile}>
          <TaskCalendarView filters={filters} />
        </TabPanel>
      )}

      {/* Диалог создания задачи */}
      <TaskFormDialog
        open={createDialogOpen}
        onClose={() => setCreateDialogOpen(false)}
      />

      {/* Диалог редактирования задачи */}
      <TaskFormDialog
        open={editDialogOpen}
        task={editingTask}
        onClose={() => {
          setEditDialogOpen(false);
          setEditingTask(null);
        }}
      />
      <DetailPanel open={panel.open} onClose={panel.close}>{panel.outlet}</DetailPanel>
    </Box>
  );
};

export default TasksPage;
