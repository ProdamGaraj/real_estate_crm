// Документы раздела: ГОСТ, техническая документация, материалы проекта.
// PDF и описания читаются на странице, Word — скачивается.

import { useMemo } from 'react';
import {
  Alert, Box, Button, CircularProgress, List, ListItemButton, ListItemText, ListSubheader, Paper, Stack, Typography,
} from '@mui/material';
import DownloadIcon from '@mui/icons-material/Download';
import OpenInNewIcon from '@mui/icons-material/OpenInNew';
import { useQuery } from '@tanstack/react-query';
import { marked } from 'marked';
import { useTranslation } from 'react-i18next';

import { documentUrl, getDocumentText } from '../../api/handbook';
import type { HandbookDocument, HandbookFile } from '../../api/handbook';
import { useIsTablet } from '../../hooks/useMobile';
import { contentStyles } from './contentStyles';

const GROUPS: HandbookDocument['group'][] = ['gost', 'tech', 'project'];

/** Описание приходит из репозитория; ссылки на соседние файлы там ведут в код и здесь не открылись бы */
function renderMarkdown(text: string): string {
  const page = new DOMParser().parseFromString(marked.parse(text, { async: false }), 'text/html');
  page.querySelectorAll('a').forEach((link) => {
    if (/^https?:/.test(link.getAttribute('href') ?? '')) {
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
    } else {
      link.replaceWith(...link.childNodes);
    }
  });
  page.querySelectorAll('table').forEach((table) => {
    const box = page.createElement('div');
    box.className = 'scroll';
    table.replaceWith(box);
    box.append(table);
  });
  return page.body.innerHTML;
}

function TextDocument({ id, file }: { id: string; file: HandbookFile }) {
  const { t } = useTranslation();
  const { data, isError } = useQuery({
    queryKey: ['handbook', 'document', id], queryFn: async () => renderMarkdown(await getDocumentText(file)),
  });
  if (isError) return <Alert severity="error">{t('handbook.load_error')}</Alert>;
  if (data === undefined) return <CircularProgress size={28} />;
  return <Box sx={(theme) => contentStyles(theme)} dangerouslySetInnerHTML={{ __html: data }} />;
}

function Reader({ document, isTablet }: { document: HandbookDocument; isTablet: boolean }) {
  const { t } = useTranslation();
  const [main] = document.files;
  const size = (bytes: number) => (bytes < 1024 * 1024
    ? t('handbook.kilobytes', { size: Math.max(1, Math.round(bytes / 1024)) })
    : t('handbook.megabytes', { size: (bytes / 1024 / 1024).toFixed(1) }));
  return (
    <Paper variant="outlined" sx={{ p: 2, flex: 1, minWidth: 0 }}>
      <Typography variant="h6">{document.title}</Typography>
      <Typography variant="body2" color="text.secondary">{document.note}</Typography>
      <Stack direction="row" useFlexGap spacing={1} sx={{ flexWrap: 'wrap', my: 2 }}>
        {main.type === 'pdf' && (
          <Button size="small" variant="outlined" startIcon={<OpenInNewIcon />} href={documentUrl(main)} target="_blank" rel="noopener">
            {t('handbook.new_tab')}
          </Button>
        )}
        {document.files.map((file) => (
          <Button key={file.type} size="small" startIcon={<DownloadIcon />} href={documentUrl(file, true)}>
            {t('handbook.download_as', { type: file.type.toUpperCase(), size: size(file.size) })}
          </Button>
        ))}
      </Stack>
      {/* Телефоны не показывают PDF внутри страницы — там его открывают кнопкой */}
      {main.type === 'pdf' && !isTablet && (
        <Box component="iframe" src={documentUrl(main)} title={document.title}
          sx={{ width: '100%', height: 'calc(100vh - 290px)', minHeight: 480, border: 1, borderColor: 'divider', borderRadius: 1 }} />
      )}
      {main.type === 'md' && <TextDocument id={document.id} file={main} />}
      {main.type === 'docx' && <Alert severity="info">{t('handbook.word_only')}</Alert>}
    </Paper>
  );
}

interface Props {
  documents: HandbookDocument[];
  selected: string | null;
  onSelect: (id: string) => void;
}

export default function DocumentsView({ documents, selected, onSelect }: Props) {
  const { t } = useTranslation();
  const isTablet = useIsTablet();
  const current = useMemo(
    () => documents.find((row) => row.id === selected) ?? (isTablet ? undefined : documents[0]),
    [documents, selected, isTablet],
  );
  if (documents.length === 0) return <Alert severity="info">{t('handbook.no_documents')}</Alert>;
  return (
    <Box sx={{ display: 'flex', flexDirection: { xs: 'column', md: 'row' }, gap: 2, alignItems: 'stretch' }}>
      <Paper variant="outlined" sx={{ width: { md: 320 }, flexShrink: 0, alignSelf: 'flex-start' }}>
        <List dense>
          {GROUPS.map((group) => {
            const rows = documents.filter((row) => row.group === group);
            return rows.length > 0 && (
              <Box key={group}>
                <ListSubheader disableSticky>{t(`handbook.groups.${group}`)}</ListSubheader>
                {rows.map((row) => (
                  <ListItemButton key={row.id} selected={row.id === current?.id} onClick={() => onSelect(row.id)}>
                    <ListItemText primary={row.title} secondary={row.note} />
                  </ListItemButton>
                ))}
              </Box>
            );
          })}
        </List>
      </Paper>
      {current && <Reader key={current.id} document={current} isTablet={isTablet} />}
    </Box>
  );
}
