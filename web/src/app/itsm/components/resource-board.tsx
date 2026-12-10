'use client';

import { ItsmListEntry } from '@/app/itsm/components/list-entry';
import { showItsmError } from '@/app/itsm/components/error-feedback';

import { ItsmRowActions, ItsmListToolbar, ItsmCreateButton } from '@/app/itsm/components/list-controls';

import { Input, message } from 'antd';
import { ItsmModal as OperateModal } from '@/app/itsm/components/interaction-surfaces';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { FieldRow } from './field-row';
import CustomTable from '@/app/itsm/components/itsm-list-table';
import { useCallback, useEffect, useState } from 'react';
import { useItsmApi } from '../api/useItsmApi';
import { useTranslation } from '@/utils/i18n';

interface ResourceBoardProps {
  title: string;
  kind: string;
  fields: string[];
  /** 只放 ITSM4 该列表真正有的行操作。 */
  actions?: Array<'edit' | 'delete' | 'enable'>;
  createLabel?: string;
}

const FIELD_LABEL_IDS: Record<string, string> = {
  name: 'itsm.resourceBoard.field.name',
  title: 'itsm.resourceBoard.field.title',
  content: 'itsm.resourceBoard.field.content',
  kind: 'itsm.resourceBoard.field.kind',
  prompt: 'itsm.resourceBoard.field.prompt',
  visitor: 'itsm.resourceBoard.field.visitor',
  key: 'itsm.resourceBoard.field.key',
  from_user: 'itsm.resourceBoard.field.fromUser',
  to_user: 'itsm.resourceBoard.field.toUser',
  body: 'itsm.resourceBoard.field.body',
  event: 'itsm.resourceBoard.field.event',
  action: 'itsm.resourceBoard.field.action',
  cron: 'itsm.resourceBoard.field.cron',
  username: 'itsm.resourceBoard.field.username',
  principal: 'itsm.resourceBoard.field.principal',
  agent: 'itsm.resourceBoard.field.agent',
  status: 'itsm.resourceBoard.field.status',
};

const TITLE_IDS: Record<string, string> = { ai: 'itsm.resourceBoard.aiSettings' };

export function ResourceBoard({ title, kind, fields, actions = [] }: ResourceBoardProps) {
  const { t } = useTranslation();
  const api = useItsmApi();
  const titleLabel = TITLE_IDS[kind] ? t(TITLE_IDS[kind]) : title;
  const labelOf = (field: string) => FIELD_LABEL_IDS[field] ? t(FIELD_LABEL_IDS[field]) : field;
  const [items, setItems] = useState<Array<Record<string, unknown>>>([]);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [editingId, setEditingId] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [keyword, setKeyword] = useState('');
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.listResources(kind) as { items?: Array<Record<string, unknown>> };
      setItems(data.items || []);
    } finally {
      setLoading(false);
    }
  }, [api.listResources, kind]);

  useEffect(() => {
    if (!api.ready) {
      return;
    }
    void load().catch((error: unknown) => showItsmError(error, t('itsm.resourceBoard.loadFailed'), message.error));
  }, [api.ready, load, t]);

  const readDraft = () => {
    const body: Record<string, unknown> = {};
    fields.forEach((field) => {
      const value = (draft[field] || '').trim();
      if (!value) {
        return;
      }
      body[field] = value;
    });
    return body;
  };

  const save = async () => {
    const body = readDraft();
    if (!Object.keys(body).length) {
      message.warning(t('itsm.resourceBoard.fillBeforeSaving'));
      return;
    }
    setSaving(true);
    try {
      if (editingId == null) await api.createResource(kind, body);
      else await api.updateResource(kind, editingId, body);
      setOpen(false);
      setDraft({});
      setEditingId(null);
      message.success(t(editingId == null ? 'itsm.resourceBoard.created' : 'itsm.resourceBoard.saved'));
      await load();
    } catch (error) {
      showItsmError(error, t('itsm.resourceBoard.saveFailed'), message.error);
    } finally {
      setSaving(false);
    }
  };

  const startEdit = (item: Record<string, unknown>) => {
    const next: Record<string, string> = {};
    fields.forEach((field) => {
      const value = item[field];
      next[field] = value == null ? '' : typeof value === 'string' ? value : JSON.stringify(value);
    });
    setOpen(true);
    setDraft(next);
    setEditingId(Number(item.id));
  };

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
      <div className="flex min-h-0 flex-1 flex-col">
        <ItsmListToolbar search={{ value: keyword, onChange: setKeyword, placeholder: t('itsm.resourceBoard.search', undefined, { title: titleLabel }) }}
          actions={<ItsmCreateButton onClick={() => { setDraft({}); setEditingId(null); setOpen(true); }}>{t('itsm.common.create')}</ItsmCreateButton>} />
        <CustomTable fill queryKey={keyword}
          rowKey="id"
          size="middle"
          loading={loading}
          dataSource={items.filter(item => fields.some(field => String(item[field] ?? '').toLowerCase().includes(keyword.trim().toLowerCase())))}
          locale={{ emptyText: t('itsm.resourceBoard.empty') }}
          columns={[
            ...fields.map((field) => ({
              title: labelOf(field),
              dataIndex: field,
              key: field,
              render: (value: unknown, item: Record<string, unknown>) => {
                const text = value == null || value === '' ? '--' : typeof value === 'string' ? value : JSON.stringify(value);
                const body = <EllipsisWithTooltip className="w-full truncate" text={text} />;
                return (field === 'name' || field === 'title') && actions.includes('edit') ? <ItsmListEntry onClick={() => startEdit(item)}>{body}</ItsmListEntry> : body;
              },
            })),
            ...(actions.length ? [{ fixed: 'right' as const, width: 200,
              title: t('itsm.resourceBoard.actions'),
              key: 'actions',

              render: (_value: unknown, item: Record<string, unknown>) => <ItsmRowActions items={[...(actions.includes('edit') ? [{key: 'action-0', label: t('itsm.common.edit'), kind: 'edit' as const, onClick: () => startEdit(item)}] : []),
                ...(actions.includes('enable') ? [{key: 'action-1', label: t(item.is_enabled ? 'itsm.resourceBoard.disable' : 'itsm.resourceBoard.enable'), kind: 'publish' as const, onClick: () => {
                  void api.updateResource(kind, Number(item.id), { is_enabled: !item.is_enabled }).then(() => {
                    message.success(t(item.is_enabled ? 'itsm.resourceBoard.disabled' : 'itsm.resourceBoard.enabled'));
                    return load();
                  }).catch((error: unknown) => showItsmError(error, t('itsm.resourceBoard.actionFailed'), message.error));
                }}] : []),
                ...(actions.includes('delete') ? [{key: 'action-2', label: t('itsm.common.delete'), kind: 'delete' as const, danger: true, confirm: {title: t('itsm.resourceBoard.deleteConfirm'), content: undefined }, onClick: () => {
                  void api.deleteResource(kind, Number(item.id)).then(() => {
                    if (editingId === Number(item.id)) {
                      setEditingId(null);
                      setDraft({});
                    }
                    message.success(t('itsm.resourceBoard.deleted'));
                    return load();
                  }).catch((error: unknown) => showItsmError(error, t('itsm.resourceBoard.deleteFailed'), message.error));
                }}] : [])]} />,
            }] : []),
          ]}
        />
      </div>
      <OperateModal formValue={draft} title={t(editingId == null ? 'itsm.resourceBoard.createTitle' : 'itsm.resourceBoard.editTitle', undefined, { title: titleLabel })} open={open}
        confirmLoading={saving} onCancel={() => setOpen(false)} onOk={save}>
        <div className="flex flex-col gap-6">{fields.map(field => <FieldRow key={field} label={labelOf(field)}>
          {['content', 'body', 'prompt'].includes(field)
            ? <Input.TextArea aria-label={labelOf(field)} rows={4} value={draft[field] || ''} onChange={event => setDraft(current => ({ ...current, [field]: event.target.value }))} />
            : <Input aria-label={labelOf(field)} value={draft[field] || ''} onChange={event => setDraft(current => ({ ...current, [field]: event.target.value }))} />}
        </FieldRow>)}</div>
      </OperateModal>
    </div>
  );
}
