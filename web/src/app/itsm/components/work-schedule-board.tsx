'use client';

import { Alert, Button, Input, message, type TableColumnsType } from 'antd';
import { showItsmError } from '@/app/itsm/components/error-feedback';
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { useTranslation } from '@/utils/i18n';
import { useItsmApi } from '../api/useItsmApi';
import { getItsmInlineError } from './error-feedback';
import { FieldRow } from './field-row';
import { ItsmModal } from './interaction-surfaces';
import ItsmListTable from './itsm-list-table';
import { ItsmCreateButton, ItsmListToolbar, ItsmRowActions } from './list-controls';
import { ItsmListEntry } from './list-entry';

interface ScheduleRow {
  id: number;
  name: string;
}

interface WorkScheduleBoardProps<Row extends ScheduleRow, Draft extends { name: string }> {
  kind: 'changes' | 'duties';
  title: string;
  columns: TableColumnsType<Row>;
  toDraft: (row?: Row) => Draft;
  toPayload: (draft: Draft) => Record<string, unknown>;
  validateFields?: (draft: Draft) => Record<string, string>;
  renderFields: (draft: Draft, setDraft: (draft: Draft) => void, errors: Record<string, string>) => ReactNode;
  searchValues: (row: Row) => string[];
  view?: {
    key: string;
    leading?: ReactNode;
    filters?: ReactNode;
    includes?: (row: Row) => boolean;
    newDraft?: Partial<Draft>;
    render?: (options: {
      rows: Row[];
      loading: boolean;
      create?: () => void;
      edit?: (row: Row) => void;
    }) => ReactNode;
  };
}

type ScheduleState<Row> =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; list: ScheduleList<Row> };

interface ScheduleList<Row> {
  items: Row[];
  can_add?: boolean;
  can_edit?: boolean;
  can_delete?: boolean;
}

export function WorkScheduleBoard<Row extends ScheduleRow, Draft extends { name: string }>({
  kind, title, columns, toDraft, toPayload, validateFields, renderFields, searchValues, view,
}: WorkScheduleBoardProps<Row, Draft>) {
  const api = useItsmApi();
  const { t } = useTranslation();
  const titleLabel = t(kind === 'changes' ? 'itsm.workSchedule.changeWindows' : 'itsm.workSchedule.dutySchedules', title);
  const itemTitle = t(kind === 'changes' ? 'itsm.workSchedule.changeWindow' : 'itsm.workSchedule.dutySchedule', titleLabel);
  const loadFailed = t('itsm.ticket.loadFailed');
  const [state, setState] = useState<ScheduleState<Row>>({ status: 'loading' });
  const list = state.status === 'ready' ? state.list : { items: [] } satisfies ScheduleList<Row>;
  const [keyword, setKeyword] = useState('');
  const [draft, setDraft] = useState<Draft>();
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [editingId, setEditingId] = useState<number>();

  const load = useCallback(async () => {
    setState({ status: 'loading' });
    try {
      const list = await api.listResources(kind) as ScheduleList<Row>;
      setState({ status: 'ready', list });
    } catch (error) {
      setState({ status: 'error', message: getItsmInlineError(error, loadFailed) || loadFailed });
    }
  }, [api.listResources, kind, loadFailed]);

  useEffect(() => {
    if (api.ready) void load();
  }, [api.ready, load]);

  const open = (row?: Row) => {
    setEditingId(row?.id);
    setFieldErrors({});
    setDraft(row ? toDraft(row) : { ...toDraft(), ...view?.newDraft });
  };

  const editDraft = (next: Draft) => {
    setFieldErrors({});
    setDraft(next);
  };

  const save = async () => {
    if (!draft) return;
    const name = draft.name.trim();
    const next = { ...draft, name };
    const errors = {
      ...(name ? {} : { name: t('itsm.workSchedule.nameRequired') }),
      ...validateFields?.(next),
    };
    setFieldErrors(errors);
    if (Object.values(errors).some(Boolean)) return;
    const payload = toPayload(next);
    if (editingId === undefined) {
      await api.createResource(kind, payload);
    } else {
      await api.updateResource(kind, editingId, payload);
    }
    setDraft(undefined);
    message.success(t('itsm.workSchedule.saved'));
    await load();
  };

  const remove = async (id: number) => {
    try {
      await api.deleteResource(kind, id);
      message.success(t('itsm.workSchedule.deleted'));
      await load();
    } catch (error) {
      showItsmError(error, t('itsm.common.operationFailed'), message.error);
    }
  };

  const tableColumns: TableColumnsType<Row> = [
    {
      title: t('itsm.workSchedule.name'), dataIndex: 'name', key: 'name',
      render: (name: string, row: Row) => list.can_edit ? <ItsmListEntry onClick={() => open(row)}>{name}</ItsmListEntry> : name,
    },
    ...columns,
  ];
  if (list.can_edit || list.can_delete) {
    tableColumns.push({
      title: t('itsm.workSchedule.actions'), key: 'actions', width: 160, fixed: 'right',
      render: (_, row) => <ItsmRowActions items={[
        { key: 'edit', kind: 'edit', label: t('itsm.common.edit'), hidden: !list.can_edit, onClick: () => open(row) },
        { key: 'delete', kind: 'delete', label: t('itsm.common.delete'), hidden: !list.can_delete, danger: true,
          confirm: { title: t('itsm.workSchedule.deleteConfirm', undefined, { title: titleLabel, name: row.name }) }, onClick: () => void remove(row.id) },
      ]} />,
    });
  }
  const query = keyword.trim().toLowerCase();
  const filtered = list.items.filter(row => (!view?.includes || view.includes(row))
    && (!query || [row.name, ...searchValues(row)].some(value => value.toLowerCase().includes(query))));
  const create = list.can_add ? () => open() : undefined;
  const loading = state.status === 'loading';
  const content = state.status === 'error'
    ? <Alert type="error" showIcon message={state.message} action={<Button onClick={() => void load()}>{t('itsm.common.retry')}</Button>} />
    : view?.render
      ? view.render({ rows: filtered, loading, create, edit: list.can_edit ? open : undefined })
      : <ItsmListTable<Row> fill rowKey="id" queryKey={view ? `${view.key}:${keyword}` : keyword}
          dataSource={filtered} columns={tableColumns} locale={{ emptyText: loading
            ? <div role="status" aria-label={t('itsm.common.loading')} className="space-y-3 py-2">
              {Array.from({ length: 3 }, (_, row) => <div key={row} className="flex gap-4" aria-hidden="true">
                {tableColumns.map((_, column) => <div key={column} className="h-4 flex-1 animate-neutral-pulse rounded bg-[var(--color-fill-2)]" />)}
              </div>)}
            </div> : t('itsm.workSchedule.empty', undefined, { title: titleLabel }) }} />;

  return <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
    <ItsmListToolbar leading={view?.leading} filters={view?.filters}
      search={{ value: keyword, onChange: setKeyword, placeholder: t('itsm.workSchedule.search', undefined, { title: titleLabel }) }}
      actions={create && <ItsmCreateButton onClick={create}>{t('itsm.workSchedule.create', undefined, { title: itemTitle })}</ItsmCreateButton>} />
    <div className={view?.render ? 'min-h-0 flex-1 overflow-auto' : 'min-h-0 flex-1 overflow-hidden'}>{content}</div>
    <ItsmModal title={t(editingId === undefined ? 'itsm.workSchedule.create' : 'itsm.workSchedule.edit', undefined, { title: itemTitle })} open={!!draft} formValue={draft}
      onOk={save} onCancel={() => setDraft(undefined)}>
      {draft && <div className="flex flex-col gap-6">
        <FieldRow label={t('itsm.workSchedule.name')} required error={fieldErrors.name}><Input aria-label={t('itsm.workSchedule.name')} status={fieldErrors.name ? 'error' : undefined} maxLength={128} value={draft.name}
          onChange={event => editDraft({ ...draft, name: event.target.value })} /></FieldRow>
        {renderFields(draft, editDraft, fieldErrors)}
      </div>}
    </ItsmModal>
  </div>;
}
