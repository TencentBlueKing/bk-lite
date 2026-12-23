'use client';
import { ItsmDrawer as Modal } from '@/app/itsm/components/interaction-surfaces';

import { Button, Form, Select, message } from 'antd';
import Link from 'next/link';
import { useEffect, useState } from 'react';
import { useItsmApi } from '../api/useItsmApi';
import type { FormFieldSchema, FormSchema, WorkflowListItem } from '../types';
import { FormRenderer } from './form-renderer';
import { useTranslation } from '@/utils/i18n';

interface SubRow { ticket_id?: number; sn?: string; form_data: Record<string, unknown> }

export function SubProcessBinding({ value, onChange }: { value?: number; onChange: (value: number) => void }) {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [items, setItems] = useState<WorkflowListItem[]>([]);
  useEffect(() => {
    if (!api.ready) return;
    void api.listWorkflows().then((data) => setItems((data as { items: WorkflowListItem[] }).items.filter((item) => item.current_version_id))).catch(() => message.error(t('itsm.subprocess.loadWorkflowsFailed')));
  }, [api.ready, api.listWorkflows, t]);
  return <Select aria-label={t('itsm.subprocess.bind')} placeholder={t('itsm.subprocess.selectPublished')} value={value} options={items.map((item) => ({ label: item.name, value: item.current_version_id as number }))} onChange={onChange} />;
}

export function SubProcessField({ field, value = [], onChange, disabled = false }: {
  field: FormFieldSchema; value?: SubRow[]; onChange?: (value: SubRow[]) => void; disabled?: boolean;
}) {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [form] = Form.useForm();
  const [open, setOpen] = useState(false);
  const formValues = Form.useWatch([], form);
  const [schema, setSchema] = useState<FormSchema>({ version: 1, fields: [] });
  const [fieldPerm, setFieldPerm] = useState<Record<string, 'hidden' | 'read' | 'edit'>>({});
  const versionId = Number(field.props?.workflow_version_id || 0);
  const rows = Array.isArray(value) ? value : [];
  const add = async () => {
    try {
      const result = await api.ticketForm(versionId) as { schema: FormSchema; field_perm: typeof fieldPerm };
      setSchema(result.schema);
      setFieldPerm(result.field_perm);
      form.resetFields();
      setOpen(true);
    } catch { message.error(t('itsm.subprocess.loadFormFailed')); }
  };
  return <div className="flex flex-col gap-2 rounded border border-[var(--color-border)] p-3">
    {rows.map((row, index) => <div key={row.ticket_id || index} className="flex items-center justify-between gap-2">
      {row.ticket_id ? <Link href={`/itsp/tickets/${row.ticket_id}`}>{row.sn} · {String(row.form_data?.title || t('itsm.subprocess.childTicket'))}</Link> : <span>{String(row.form_data?.title || t('itsm.subprocess.childRequest', undefined, { number: index + 1 }))} · {t('itsm.subprocess.pending')}</span>}
      {!disabled && !row.ticket_id && <Button type="link" danger onClick={() => onChange?.(rows.filter((_, i) => i !== index))}>{t('itsm.subprocess.remove')}</Button>}
    </div>)}
    {!disabled && <Button disabled={!versionId || rows.length >= 20} onClick={() => { void add(); }}>{t('itsm.subprocess.new')}</Button>}
    {!versionId && <span className="text-xs text-[var(--color-text-3)]">{t('itsm.subprocess.bindFirst')}</span>}
    <Modal formValue={formValues || {}} title={t('itsm.subprocess.fill')} okText={t('itsm.subprocess.add')} open={open} onCancel={() => setOpen(false)} onOk={() => {
      return form.validateFields().then((values) => { onChange?.([...rows, { form_data: values }]); setOpen(false); }).catch(() => undefined);
    }}>
      <FormRenderer form={form} schema={schema} fieldPerm={fieldPerm} hideSubmit onSubmit={() => undefined} />
    </Modal>
  </div>;
}
