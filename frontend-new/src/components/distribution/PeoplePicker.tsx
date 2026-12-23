// src/components/distribution/PeoplePicker.tsx
//
// Список людей для группы распределения (и для «кому сообщать»).
//
// Кнопки «Все сотрудники компании» и «Все с ролью…» раскрываются в обычный
// список людей: дальше любого можно убрать крестиком или добавить по одному.
// Правилом список не становится — новый сотрудник с той же ролью сам в
// очередь не попадёт, его добавляют так же. Зелёная точка — сейчас на смене.

import { useMemo, useState, type Key } from 'react';
import { Autocomplete, Box, Button, Chip, Menu, MenuItem, Stack, TextField, Typography } from '@mui/material';
import { ArrowDropDown as ArrowDropDownIcon } from '@mui/icons-material';
import { useTranslation } from 'react-i18next';

import type { DistributionPerson } from '../../api/distribution';

interface PeoplePickerProps {
  employees: DistributionPerson[] | undefined;
  value: DistributionPerson[];
  onChange: (value: DistributionPerson[]) => void;
  label: string;
  helperText?: string;
  disabled?: boolean;
  /** Кнопки «добавить разом» — для участников группы; для «кому сообщать» не нужны */
  bulk?: boolean;
}

function ShiftDot({ on }: { on?: boolean }) {
  return (
    <Box component="span" sx={{
      display: 'inline-block', width: 8, height: 8, borderRadius: '50%', mr: 0.75, flexShrink: 0,
      bgcolor: on ? 'success.main' : 'action.disabled',
    }} />
  );
}

export default function PeoplePicker({ employees, value, onChange, label, helperText, disabled, bulk = true }: PeoplePickerProps) {
  const { t } = useTranslation();
  const [roleMenu, setRoleMenu] = useState<HTMLElement | null>(null);
  const all = useMemo(() => employees ?? [], [employees]);
  const shift = useMemo(() => new Map(all.map((person) => [person.id, person.on_shift])), [all]);

  const roles = useMemo(() => {
    const byId = new Map<number, { id: number; name: string; users: DistributionPerson[] }>();
    for (const person of all) {
      for (const role of person.roles ?? []) {
        const entry = byId.get(role.id) ?? { ...role, users: [] };
        entry.users.push(person);
        byId.set(role.id, entry);
      }
    }
    return [...byId.values()].sort((a, b) => a.name.localeCompare(b.name));
  }, [all]);

  const chosen = new Set(value.map((person) => person.id));
  const missing = (users: DistributionPerson[]) => users.filter((user) => !chosen.has(user.id));
  // Добавленные встают в конец: порядок уже выбранных не меняется
  const add = (users: DistributionPerson[]) => onChange([...value, ...missing(users)]);

  return (
    <Box>
      {bulk && (
        <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap sx={{ mb: 1 }}>
          <Typography variant="body2" color="text.secondary">{t('distribution.bulk_add')}</Typography>
          <Button size="small" variant="outlined" disabled={disabled || missing(all).length === 0} onClick={() => add(all)}>
            {t('distribution.add_all_company', { count: all.length })}
          </Button>
          <Button
            size="small" variant="outlined" endIcon={<ArrowDropDownIcon />}
            disabled={disabled || roles.length === 0} onClick={(event) => setRoleMenu(event.currentTarget)}
          >
            {t('distribution.add_by_role')}
          </Button>
          <Menu anchorEl={roleMenu} open={Boolean(roleMenu)} onClose={() => setRoleMenu(null)}>
            {roles.map((role) => (
              <MenuItem
                key={role.id} disabled={missing(role.users).length === 0}
                onClick={() => { add(role.users); setRoleMenu(null); }}
              >
                {t('distribution.role_option', { role: role.name, count: role.users.length })}
              </MenuItem>
            ))}
          </Menu>
          {value.length > 0 && (
            <Button size="small" color="inherit" disabled={disabled} onClick={() => onChange([])}>
              {t('distribution.clear')}
            </Button>
          )}
        </Stack>
      )}
      <Autocomplete
        multiple
        disableCloseOnSelect
        options={all}
        value={value}
        onChange={(_, next) => onChange(next)}
        getOptionLabel={(person) => person.name}
        getOptionKey={(person) => person.id}
        isOptionEqualToValue={(a, b) => a.id === b.id}
        disabled={disabled}
        renderTags={(selected, getTagProps) => selected.map((person, index) => {
          const { key, ...tagProps } = getTagProps({ index }) as ReturnType<typeof getTagProps> & { key: Key };
          return (
            <Chip
              key={key} {...tagProps} size="small" label={person.name}
              icon={<ShiftDot on={shift.get(person.id) ?? person.on_shift} />}
            />
          );
        })}
        renderOption={(props, option) => {
          const { key, ...rest } = props as typeof props & { key: Key };
          return (
            <li key={key} {...rest}>
              <ShiftDot on={option.on_shift} />
              <Box>
                <Typography variant="body2">{option.name}</Typography>
                {Boolean(option.roles?.length) && (
                  <Typography variant="caption" color="text.secondary">
                    {option.roles!.map((role) => role.name).join(', ')}
                  </Typography>
                )}
              </Box>
            </li>
          );
        }}
        renderInput={(params) => (
          <TextField
            {...params} label={label}
            helperText={[helperText, bulk ? t('distribution.selected_count', { count: value.length }) : '']
              .filter(Boolean).join(' ')}
          />
        )}
      />
    </Box>
  );
}
