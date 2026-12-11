'use client';

import { App, Button, Input, List, Modal, Popconfirm, Space, Tag } from 'antd';
import { showItsmError } from '@/app/itsm/components/error-feedback';
import type { FormInstance } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import { useItsmApi } from '../api/useItsmApi';
import { itsmTableEmpty } from './itsm-list-table';
import { useTranslation } from '@/utils/i18n';
import type { FormFieldSchema } from '../types';

interface SavedTemplate {
  id: number;
  name: string;
  form_data: Record<string, unknown>;
  changed: boolean;
}

function formKeys(fields: FormFieldSchema[]): string[] {
  return fields.flatMap(field => field.type === 'section' || field.type === 'tab' ? formKeys(field.children || []) : [field.key]);
}

export function TicketFormTemplates({ serviceId, form, fields, disabled }: {
  serviceId: number;
  form: FormInstance;
  fields: FormFieldSchema[];
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  const api = useItsmApi();
  const { message } = App.useApp();
  const [items, setItems] = useState<SavedTemplate[]>([]);
  const [open, setOpen] = useState<'save' | 'choose' | null>(null);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    const data = await api.listFormTemplates(serviceId);
    setItems(data.items);
  }, [api.listFormTemplates, serviceId]);

  useEffect(() => {
    if (!open || !api.ready) return;
    void load().catch(() => setError(t('itsm.ticketTemplates.loadFailed')));
  }, [open, api.ready, load, t]);

  const save = async () => {
    if (!name.trim() || busy) return;
    setBusy(true);
    try {
      await api.saveFormTemplate(serviceId, { name: name.trim(), form_data: form.getFieldsValue(true) });
      message.success(t('itsm.ticketTemplates.saved'));
      setName('');
      setOpen(null);
    } catch (cause) {
      showItsmError(cause, t('itsm.ticketTemplates.saveFailed'), message.error);
    } finally { setBusy(false); }
  };

  const apply = (item: SavedTemplate) => {
    const blank = Object.fromEntries(formKeys(fields).map(key => [key, undefined]));
    form.setFieldsValue({ ...blank, _field_receipts: undefined, ...item.form_data });
    setOpen(null);
    message.info(t(item.changed ? 'itsm.ticketTemplates.appliedWithChanges' : 'itsm.ticketTemplates.applied'));
  };

  const remove = async (item: SavedTemplate) => {
    try {
      await api.deleteFormTemplate(serviceId, item.id);
      setItems(current => current.filter(value => value.id !== item.id));
      message.success(t('itsm.ticketTemplates.deleted'));
    } catch (cause) {
      showItsmError(cause, t('itsm.ticketTemplates.deleteFailed'), message.error);
    }
  };

  return <>
    <Button type="link" className="mr-1 px-0" disabled={disabled} onClick={() => { setError(''); setOpen('choose'); }}>{t('itsm.ticketTemplates.apply')}</Button>
    <Button disabled={disabled} onClick={() => { setError(''); setOpen('save'); }}>{t('itsm.ticketTemplates.saveAs')}</Button>
    <Modal centered title={t('itsm.ticketTemplates.saveTitle')} open={open === 'save'} okText={t('itsm.ticketTemplates.save')} okButtonProps={{ disabled: !name.trim(), loading: busy }} onOk={() => void save()} onCancel={() => setOpen(null)}>
      <p className="text-sm text-[var(--color-text-3)]">{t('itsm.ticketTemplates.saveDescription')}</p>
      <Input aria-label={t('itsm.ticketTemplates.name')} maxLength={100} showCount placeholder={t('itsm.ticketTemplates.namePlaceholder')} value={name} onChange={event => setName(event.target.value)} onPressEnter={() => void save()} />
    </Modal>
    <Modal centered title={t('itsm.ticketTemplates.chooseTitle')} open={open === 'choose'} footer={null} onCancel={() => setOpen(null)}>
      <p className="text-sm text-[var(--color-text-3)]">{t('itsm.ticketTemplates.chooseDescription')}</p>
      {error ? <div role="alert" className="mb-3 text-red-500">{error} <Button size="small" onClick={() => void load()}>{t('itsm.common.retry')}</Button></div> : null}
      <List dataSource={items} locale={{ emptyText: itsmTableEmpty(t('itsm.ticketTemplates.empty')) }} renderItem={item => <List.Item actions={[
        <Button key="apply" type="link" onClick={() => apply(item)}>{t('itsm.ticketTemplates.apply')}</Button>,
        <Popconfirm key="delete" title={t('itsm.ticketTemplates.deleteConfirm')} onConfirm={() => void remove(item)}><Button danger type="link">{t('itsm.ticketTemplates.delete')}</Button></Popconfirm>,
      ]}><Space><span>{item.name}</span>{item.changed ? <Tag color="warning">{t('itsm.ticketTemplates.fieldsChanged')}</Tag> : null}</Space></List.Item>} />
    </Modal>
  </>;
}
