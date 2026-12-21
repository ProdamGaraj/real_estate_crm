/* eslint-disable react-refresh/only-export-components -- хук перехода этапа и компонент диалога живут вместе: хук используют доска и карточка */
// Перевод заявки на другой этап — общий для доски и карточки.
//
// У этапа могут быть обязательные поля («Настройки → Заявки»). Чего не
// хватает, видно ещё до запроса: вместо отказа сервера открывается окно, где
// эти поля заполняют, и заявка переходит одним действием.

import { useState, type ReactNode } from 'react';
import {
  Alert, Autocomplete, Button, Dialog, DialogActions, DialogContent, DialogTitle, Stack, TextField, Typography,
} from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { getRejectionReasons, updateApplication, type ApplicationPayload, type RejectionReason } from '../../api/applications';
import { getApplicationStatuses } from '../../api/settings';
import { LEAD_FIELDS, type LeadField, type LeadValues, type RequirableField } from '../../api/leadOptions';
import { missingFields } from '../../hooks/useLeadOptions';
import { useAuthStore } from '../../store/authStore';
import { extractApiError } from '../../utils/apiError';
import { hasPermission } from '../../utils/permissions';
import AssigneeSelect from './AssigneeSelect';
import LeadFields from './LeadFields';

/** Что нужно знать о заявке, чтобы понять, готова ли она к этапу */
export type StageApplication = LeadValues & { id: number; status: string; created_by_id?: number | null };

interface Request {
  application: StageApplication;
  status: string;
  missing: RequirableField[];
  reason: boolean;
  /** Выбрано в карточке, но ещё не сохранено: уходит вместе с этапом */
  unsaved: LeadValues;
}

// Эти этапы сервер не примет без указанной причины
const REASON_REQUIRED = ['JUNK', 'REJECTED'];

interface Options {
  onMove?: (id: number, status: string) => void;
  onDone?: (id: number) => void;
  onFail?: (id: number, message: string) => void;
}

export function useStageChange({ onMove, onDone, onFail }: Options): {
  changeStage: (application: StageApplication, status: string, unsaved?: LeadValues) => void;
  dialog: ReactNode;
  isPending: boolean;
} {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [request, setRequest] = useState<Request | null>(null);
  const { data: statuses } = useQuery({
    queryKey: ['applicationStatuses', true], queryFn: () => getApplicationStatuses(true),
  });

  const mutation = useMutation({
    mutationFn: updateApplication,
    onMutate: ({ id, payload }) => onMove?.(id, String(payload.status)),
    onSuccess: async (_, { id }) => {
      setRequest(null);
      // Этап меняет и задачи: «Недозвон» ставит звонок, уход с него — снимает
      for (const key of ['application', 'feed', 'tasks']) queryClient.invalidateQueries({ queryKey: [key] });
      await queryClient.invalidateQueries({ queryKey: ['applications'] });
      onDone?.(id);
    },
    onError: (error: unknown, { id }) =>
      onFail?.(id, extractApiError(error, t('pages.applications.kanban.status_change_error'))),
  });

  const changeStage = (application: StageApplication, status: string, unsaved: LeadValues = {}) => {
    const target = statuses?.find((row) => row.code === status);
    const missing = missingFields(target?.required_fields, { ...application, ...unsaved }, application.created_by_id);
    const reason = REASON_REQUIRED.includes(status);
    mutation.reset();
    if (missing.length || reason) setRequest({ application, status, missing, reason, unsaved });
    else mutation.mutate({ id: application.id, payload: { ...unsaved, status } });
  };

  const dialog = request && (
    <StageDialog
      key={`${request.application.id}-${request.status}`} request={request}
      stageName={statuses?.find((row) => row.code === request.status)?.name ?? request.status}
      isPending={mutation.isPending}
      error={mutation.isError ? extractApiError(mutation.error, t('common.error')) : null}
      onClose={() => setRequest(null)}
      onSubmit={(payload) => mutation.mutate({ id: request.application.id, payload: { ...request.unsaved, ...payload, status: request.status } })}
    />
  );
  return { changeStage, dialog, isPending: mutation.isPending };
}

interface StageDialogProps {
  request: Request;
  stageName: string;
  isPending: boolean;
  error: string | null;
  onClose: () => void;
  onSubmit: (payload: ApplicationPayload) => void;
}

function StageDialog({ request, stageName, isPending, error, onClose, onSubmit }: StageDialogProps) {
  const { t } = useTranslation();
  const { user } = useAuthStore();
  const [values, setValues] = useState<LeadValues>({});
  const [responsible, setResponsible] = useState<number | null>(null);
  const [reason, setReason] = useState<RejectionReason | null>(null);

  const fields = LEAD_FIELDS.filter((field) => request.missing.includes(field));
  const needsResponsible = request.missing.includes('responsible');
  const canAssign = hasPermission(user, 'ASSIGN', 'APPLICATION');

  const { data: reasons, isLoading } = useQuery({
    queryKey: ['rejectionReasons'], queryFn: getRejectionReasons, enabled: request.reason,
  });
  // Причины своего вида; если таких не завели — все, иначе этап не закрыть
  const ownReasons = (reasons ?? []).filter((row) => row.reason_type === request.status);
  const reasonOptions = ownReasons.length ? ownReasons : reasons ?? [];

  const complete = fields.every((field) => values[field]) && (!needsResponsible || responsible) && (!request.reason || reason);

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth={fields.length > 2 ? 'sm' : 'xs'}>
      <form onSubmit={(event) => {
        event.preventDefault();
        if (!complete) return;
        onSubmit({
          ...values,
          ...(needsResponsible ? { responsible_id: responsible as number } : {}),
          ...(reason ? { rejection_reason_id: reason.id } : {}),
        });
      }}>
        <DialogTitle>{t('stage_dialog.title', { stage: stageName })}</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {error && <Alert severity="error">{error}</Alert>}
            {request.missing.length > 0 && (
              <Typography variant="body2" color="text.secondary">{t('stage_dialog.hint')}</Typography>
            )}
            {needsResponsible && (canAssign
              ? <AssigneeSelect applicationId={request.application.id} value={responsible} onChange={setResponsible} />
              : <Alert severity="warning">{t('stage_dialog.no_responsible')}</Alert>)}
            {fields.length > 0 && (
              <LeadFields fields={fields} values={values} required columns={fields.length > 2 ? 2 : 1}
                onChange={(field: LeadField, value) => setValues((current) => ({ ...current, [field]: value }))} />
            )}
            {request.reason && (
              <Autocomplete<RejectionReason>
                options={reasonOptions} loading={isLoading} size="small" value={reason}
                onChange={(_, row) => setReason(row)}
                getOptionLabel={(row) => row.name}
                getOptionKey={(row) => row.id}
                isOptionEqualToValue={(a, b) => a.id === b.id}
                renderInput={(params) => <TextField {...params} label={t('pages.applications.reason')} required />}
              />
            )}
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" variant="contained" disabled={!complete || isPending}>
            {isPending ? t('common.saving') : t('stage_dialog.submit')}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
