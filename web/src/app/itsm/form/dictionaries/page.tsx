'use client';

import { ItsmListEntry } from '@/app/itsm/components/list-entry';
import { ItsmInputError, showItsmError } from '@/app/itsm/components/error-feedback';

import { ImportDialog } from '../../components/import-dialog';
import { ExportOutlined } from '@ant-design/icons';

import { ItsmRowActions, ItsmListToolbar, ItsmCreateButton } from '@/app/itsm/components/list-controls';

import { Alert, Button, Input, InputNumber, Switch, Tag, message } from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ItsmModal as OperateModal, ItsmDrawer, confirmLeave } from '@/app/itsm/components/interaction-surfaces';
import CustomTable from '@/app/itsm/components/itsm-list-table';
import { useItsmApi } from '../../api/useItsmApi';
import { FieldRow } from '../../components/field-row';
import { useTranslation } from '@/utils/i18n';

interface DictionaryItem {
  id: number;
  key: string;
  name: string;
}

interface EntryItem {
  id: number;
  key: string;
  label: string;
  order?: number;
  is_enabled?: boolean;
  parent_id?: number | null;
}

export default function DictionariesPage() {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [items, setItems] = useState<DictionaryItem[]>([]);
  const [name, setName] = useState('');
  const [keyword, setKeyword] = useState('');
  const [dictKey, setDictKey] = useState('');
  const [current, setCurrent] = useState<DictionaryItem | null>(null);
  const [entries, setEntries] = useState<EntryItem[]>([]);
  const [entryKey, setEntryKey] = useState('');
  const [entryLabel, setEntryLabel] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [editing, setEditing] = useState<DictionaryItem | null>(null);
  const [nameError, setNameError] = useState('');
  const [keyError, setKeyError] = useState('');
  const [entryNameError, setEntryNameError] = useState('');
  const [entryKeyError, setEntryKeyError] = useState('');

  const [canEdit, setCanEdit] = useState(false);
  const [canImport, setCanImport] = useState(false);
  const [canEditEntries, setCanEditEntries] = useState(false);
  const [entryOpen, setEntryOpen] = useState(false);
  const [entryBaseline,setEntryBaseline]=useState('');
  const [editingEntry, setEditingEntry] = useState<EntryItem | null>(null);
  const [order, setOrder] = useState(0);
  const [enabled, setEnabled] = useState(true);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [, setImporting] = useState(false);
  const [error, setError] = useState('');
  const sequence = useRef(0);
  const showError = (error: unknown) => showItsmError(error, t('itsm.common.operationFailed'), message.error);
  const editEntry = (entry: EntryItem | null) => {
    setEntryBaseline(JSON.stringify([entry?.key || '',entry?.label || '',entry?.order || 0,entry?.is_enabled ?? true]));
    setEditingEntry(entry); setEntryKey(entry?.key || ''); setEntryLabel(entry?.label || '');
    setOrder(entry?.order || 0); setEnabled(entry?.is_enabled ?? true); setEntryNameError(''); setEntryKeyError(''); setEntryOpen(true);
  };
  const saveEntry = async () => {
    const nextName = entryLabel.trim() ? '' : t('itsm.form.dictionaries.nameRequired');
    const nextKey = entryKey.trim() ? '' : t('itsm.form.dictionaries.keyRequired');
    setEntryNameError(nextName);
    setEntryKeyError(nextKey);
    if (!current || nextName || nextKey) return;
    setBusy(true);
    try {
      await api.createDictionaryItem(current.id, { id: editingEntry?.id, key: entryKey.trim(), label: entryLabel.trim(), order, is_enabled: enabled });
      setEntryOpen(false); await openItems(current); message.success(t('itsm.form.dictionaries.itemSaved'));
    } catch (error) { showError(error); } finally { setBusy(false); }
  };

  const load = useCallback(async () => {
    const data = await api.listDictionaries() as { items?: DictionaryItem[]; can_edit?: boolean; can_add?: boolean };
    setItems(data.items || []);
    setCanEdit(Boolean(data.can_edit)); setCanImport(Boolean(data.can_add));
  }, [api.listDictionaries]);

  useEffect(() => {
    if (!api.ready) {
      return;
    }
    void load().catch((error: unknown) => showItsmError(error, t('itsm.ticket.loadFailed'), message.error));
  }, [api.ready, load, t]);

  const openItems = async (item: DictionaryItem) => {
    const seq = ++sequence.current;
    setCurrent(item); setLoading(true); setEntries([]); setCanEditEntries(false); setError('');
    try {
      const data = await api.listDictionaryItems(item.id) as { items?: EntryItem[]; can_edit?: boolean };
      if (seq !== sequence.current) return;
      setEntries(data.items || []); setCanEditEntries(Boolean(data.can_edit));
    } catch (error) {
      if (seq === sequence.current) setError(error instanceof Error ? error.message : t('itsm.common.operationFailed'));
    } finally { if (seq === sequence.current) setLoading(false); }
  };

  const exportFile = async () => {
    const rows = await api.exportDictionaries();
    const blob = new Blob([JSON.stringify(rows, null, 2)], { type: 'application/json' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'dictionaries.json';
    link.click();
    URL.revokeObjectURL(link.href);
  };

  const create = async () => {
    const nextName = name.trim() ? '' : t('itsm.form.dictionaries.dictionaryNameRequired');
    const nextKey = editing || dictKey.trim() ? '' : t('itsm.form.dictionaries.keyRequired');
    setNameError(nextName);
    setKeyError(nextKey);
    if (nextName || nextKey) return;
    if (editing) {
      await api.createDictionary({ id: editing.id, name: name.trim() });
    } else {
      await api.createDictionary({ key: dictKey.trim(), name: name.trim() });
    }
    setName('');
    setDictKey('');
    setEditing(null);
    setCreateOpen(false);
    await load();
  };

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
      <div className="flex min-h-0 flex-1 flex-col">
        <ItsmListToolbar search={{value: keyword, onChange: setKeyword, label: t('itsm.form.dictionaries.searchDictionaries'), placeholder: t('itsm.admin.searchName')}} actions={<>
<Button icon={<ExportOutlined />} onClick={() => { void exportFile().catch(showError); }}>{t('itsm.admin.exportAll')}</Button>
{canImport && <ImportDialog accept=".json,application/json" onImport={async (file) => {
  if (file.size > 10 * 1024 * 1024) { message.error(t('itsm.form.dictionaries.fileTooLarge')); return false; }
  setImporting(true);
  try {
    const rows: unknown = JSON.parse(await file.text());
    if (!Array.isArray(rows)) throw new ItsmInputError(t('itsm.form.dictionaries.selectExportedJson'));
    const result = await api.importDictionaries(rows) as { created: number };
    await load(); message.success(t('itsm.form.dictionaries.dictionariesImported', undefined, { count: result.created }));return true;
  } catch (error) { showError(error); } finally { setImporting(false); }
  return false;
}} />}
{canEdit && <ItsmCreateButton onClick={() => { setEditing(null); setName(''); setDictKey(''); setNameError(''); setKeyError(''); setCreateOpen(true); }}>{t('itsm.common.create')}</ItsmCreateButton>}
</>} />
        <CustomTable fill queryKey={keyword}
          rowKey="id"
          dataSource={items.filter(item => `${item.name} ${item.key}`.toLowerCase().includes(keyword.trim().toLowerCase()))}
          locale={{ emptyText: t('itsm.admin.emptyDictionary') }}
          columns={[
            { title: t('itsm.portal.name'), dataIndex: 'name', key: 'name', render: (value: string, item: DictionaryItem) => <ItsmListEntry onClick={() => { void openItems(item); }}>{value}</ItsmListEntry> },
            { title: t('itsm.admin.key'), dataIndex: 'key', key: 'key' },
            { fixed: 'right' as const, width: 160,
              title: t('itsm.ticket.action'),
              key: 'actions',
              render: (_value: unknown, item: DictionaryItem) => <ItsmRowActions items={[...(canEdit ? [{key: 'action-0', label: t('itsm.common.edit'), kind: 'edit' as const, onClick: () => { setEditing(item); setName(item.name); setDictKey(item.key); setNameError(''); setKeyError(''); setCreateOpen(true); }}] : []),
                {key: 'action-1', label: t('itsm.admin.items'), kind: 'data' as const, onClick: () => { void openItems(item); }}]} />,
            },
          ]}
        />
      </div>
      <OperateModal formValue={{name,dictKey}} title={editing ? t('itsm.admin.editDictionary') : t('itsm.admin.newDictionaryTitle')} open={createOpen} onCancel={() => setCreateOpen(false)} onOk={create}>
        <div className="flex flex-col gap-6 text-sm">
          <FieldRow label={t('itsm.admin.dictName')} required error={nameError}>
            <Input status={nameError ? 'error' : undefined} value={name} onChange={(event) => { setName(event.target.value); setNameError(''); }} />
          </FieldRow>
          <FieldRow label={t('itsm.admin.dictKey')} required={!editing} error={keyError}>
            <Input status={keyError ? 'error' : undefined} value={dictKey} disabled={Boolean(editing)} onChange={(event) => { setDictKey(event.target.value); setKeyError(''); }} />
          </FieldRow>
        </div>
      </OperateModal>
      <ItsmDrawer fill={!entryOpen} title={entryOpen ? `${editingEntry ? t('itsm.common.edit') : t('itsm.common.create')} ${t('itsm.form.dictionaries.dictionaryItem')}` : `${t('itsm.form.dictionaries.dictionaryItems')} · ${current?.name || ''}`} open={Boolean(current)} width={900}
        confirmLoading={busy} footer={entryOpen ? <><Button disabled={busy} onClick={()=>confirmLeave(entryBaseline!==JSON.stringify([entryKey,entryLabel,order,enabled]),()=>setEntryOpen(false), t)}>{t('itsm.form.dictionaries.backToItems')}</Button><Button type="primary" loading={busy} onClick={()=>void saveEntry()}>{t('itsm.common.save')}</Button></> : null}
        onCancel={() => confirmLeave(entryOpen && entryBaseline!==JSON.stringify([entryKey,entryLabel,order,enabled]),()=>{ sequence.current++; setCurrent(null); setEntries([]); setEntryOpen(false); }, t)}>
        {!entryOpen && <>
        {canEditEntries && <div className="shrink-0"><ItsmListToolbar actions={<ItsmCreateButton onClick={() => editEntry(null)}>{t('itsm.form.dictionaries.addItem')}</ItsmCreateButton>} /></div>}
        {error ? <Alert type="error" message={error} action={<Button onClick={() => { if (current) void openItems(current); }}>{t('itsm.common.tryAgain')}</Button>} /> :
          <div className="min-h-0 flex-1"><CustomTable fill queryKey={keyword} rowKey="id" loading={loading} dataSource={entries} columns={[
            { title: t('itsm.form.dictionaries.name'), dataIndex: 'label', key: 'label' },
            { title: t('itsm.admin.key'), dataIndex: 'key', key: 'key' },
            { title: t('itsm.form.dictionaries.parentItem'), key: 'parent', render: (_: unknown, item: EntryItem) => entries.find(parent => parent.id === item.parent_id)?.label || '—' },
            { title: t('itsm.form.dictionaries.order'), dataIndex: 'order', key: 'order' },
            { title: t('itsm.admin.state'), key: 'status', render: (_: unknown, item: EntryItem) => <Tag bordered={false} color={item.is_enabled === false ? 'default' : 'green'}>{item.is_enabled === false ? t('itsm.integration.disabled') : t('itsm.admin.enabled')}</Tag> },
            ...(canEditEntries ? [{ fixed: 'right' as const, width: 160, title: t('itsm.common.action'), key: 'actions', render: (_: unknown, item: EntryItem) => <ItsmRowActions items={[{key: 'action-2', label: t('itsm.common.edit'), kind: 'edit' as const, onClick: () => editEntry(item)},
              {key: 'action-3', label: t('itsm.common.delete'), kind: 'delete' as const, disabled: entries.some(child => child.parent_id === item.id), danger: true, confirm: {title: t('itsm.form.dictionaries.deleteItemConfirm'), content: undefined }, onClick: async () => {
                if (!current) return;
                try { await api.deleteDictionaryItem(current.id, item.id); await openItems(current); } catch (error) { showError(error); }
              }}]} /> }] : []),
          ]} /></div>}
        </>}
      {entryOpen && <>
        <div className="flex flex-col gap-6">
          <FieldRow label={t('itsm.form.dictionaries.name')} required error={entryNameError}><Input aria-label={t('itsm.form.dictionaries.itemName')} status={entryNameError ? 'error' : undefined} maxLength={128} value={entryLabel} onChange={event => { setEntryLabel(event.target.value); setEntryNameError(''); }} /></FieldRow>
          <FieldRow label={t('itsm.admin.key')} required={!editingEntry} error={entryKeyError} tip={t('itsm.form.dictionaries.itemKeyHint')}><Input aria-label={t('itsm.form.dictionaries.itemKey')} status={entryKeyError ? 'error' : undefined} maxLength={64} disabled={Boolean(editingEntry)} value={entryKey} onChange={event => { setEntryKey(event.target.value); setEntryKeyError(''); }} /></FieldRow>
          <FieldRow label={t('itsm.form.dictionaries.order')}><InputNumber aria-label={t('itsm.form.dictionaries.order')} min={0} max={2147483647} precision={0} value={order} onChange={value => setOrder(value ?? 0)} /></FieldRow>
          <FieldRow label={t('itsm.admin.enabled')}><Switch aria-label={t('itsm.admin.enabled')} checked={enabled} onChange={setEnabled} /></FieldRow>
        </div>
      </>}
      </ItsmDrawer>
    </div>
  );
}
