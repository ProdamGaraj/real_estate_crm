// Передача заявок другому менеджеру — одной из карточки или пачкой из таблицы

import { useState } from 'react';
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle, Stack, Typography } from '@mui/material';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { transferApplications } from '../../api/leadOptions';
import { extractApiError } from '../../utils/apiError';
import AssigneeSelect from './AssigneeSelect';

interface TransferDialogProps {
  ids: number[];
  /** Кто ведёт сейчас, если заявка одна */
  currentId?: number | null;
  onClose: () => void;
  onDone: (moved: number, denied: number) => void;
}

export default function TransferDialog({ ids, currentId, onClose, onDone }: TransferDialogProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [user, setUser] = useState<number | null>(null);

  const mutation = useMutation({
    mutationFn: transferApplications,
    onSuccess: ({ moved, denied }) => {
      for (const key of ['applications', 'application', 'feed', 'tasks', 'meetings', 'people-options']) {
        queryClient.invalidateQueries({ queryKey: [key] });
      }
      onDone(moved, denied.length);
    },
  });

  return (
    <Dialog open onClose={onClose} maxWidth="xs" fullWidth>
      <form onSubmit={(event) => { event.preventDefault(); if (user) mutation.mutate({ ids, user }); }}>
        <DialogTitle>
          {ids.length === 1 ? t('transfer.title_one', { id: ids[0] }) : t('transfer.title_many', { count: ids.length })}
        </DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {mutation.isError && <Alert severity="error">{extractApiError(mutation.error, t('common.error'))}</Alert>}
            <AssigneeSelect applicationId={ids[0]} value={user} onChange={setUser} exclude={currentId} autoFocus />
            <Typography variant="body2" color="text.secondary">{t('transfer.hint')}</Typography>
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" variant="contained" disabled={!user || mutation.isPending}>{t('transfer.submit')}</Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
