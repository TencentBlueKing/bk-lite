'use client';

import { Input, Select, message } from 'antd';
import { showItsmError } from '@/app/itsm/components/error-feedback';
import { ItsmModal as OperateModal } from '@/app/itsm/components/interaction-surfaces';
import ItsmListTable from '../../components/itsm-list-table';
import { ItsmListToolbar, ItsmCreateButton } from '../../components/list-controls';
import { FieldRow } from '../../components/field-row';
import { useCallback, useEffect, useState } from 'react';
import { useItsmApi } from '../../api/useItsmApi';
import { useTranslation } from '@/utils/i18n';

interface FormItem {
  id: number;
  name: string;
}

interface TemplateItem {
  id: number;
  form_id: number;
  name: string;
  layout: { fields?: string[] };
}

export default function ViewTemplatesPage() {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [open,setOpen] = useState(false);
  const [keyword,setKeyword] = useState('');
  const [saving,setSaving] = useState(false);
  const [forms, setForms] = useState<FormItem[]>([]);
  const [formId, setFormId] = useState<number | undefined>();
  const [items, setItems] = useState<TemplateItem[]>([]);
  const [name, setName] = useState('');
  const [fields, setFields] = useState('title');
  const [matchStatus, setMatchStatus] = useState('');
  const [formError, setFormError] = useState('');
  const [nameError, setNameError] = useState('');

  const load = useCallback(async () => {
    const [formData, templateData] = await Promise.all([
      api.listForms() as Promise<{ items?: FormItem[] }>,
      api.listViewTemplates() as Promise<{ items?: TemplateItem[] }>,
    ]);
    const nextForms = formData.items || [];
    setForms(nextForms);
    setFormId((current) => current || nextForms[0]?.id);
    setItems(templateData.items || []);
  }, [api.listForms, api.listViewTemplates]);

  useEffect(() => {
    if (!api.ready) {
      return;
    }
    void load().catch((error: unknown) => showItsmError(error, t('itsm.form.viewTemplates.loadFailed'), message.error));
  }, [api.ready, load, t]);

  const save = async () => {
    const nextForm = formId ? '' : t('itsm.form.viewTemplates.selectForm');
    const nextName = name.trim() ? '' : t('itsm.form.viewTemplates.enterTemplateName');
    setFormError(nextForm);
    setNameError(nextName);
    if (nextForm || nextName) return;
    setSaving(true);
    try {
      await api.createViewTemplate({ form_id: formId, name: name.trim(), layout: { fields: fields.split(',').map(item => item.trim()).filter(Boolean) }, match_rules: matchStatus.trim() ? {status: matchStatus.trim()} : {} });
      setOpen(false); setName(''); await load(); message.success(t('itsm.form.viewTemplates.templateSaved'));
    } catch (error) { showItsmError(error, t('itsm.common.saveFailed'), message.error); }
    finally { setSaving(false); }
  };
  return <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
    <ItsmListToolbar search={{value:keyword,onChange:setKeyword,label:t('itsm.form.viewTemplates.search'),placeholder:t('itsm.form.viewTemplates.searchPlaceholder')}} actions={<ItsmCreateButton onClick={() => { setFormError(''); setNameError(''); setOpen(true); }}>{t('itsm.form.viewTemplates.newTemplate')}</ItsmCreateButton>} />
    <ItsmListTable fill queryKey={keyword} rowKey="id" dataSource={items.filter(item => item.name.toLowerCase().includes(keyword.trim().toLowerCase()))} columns={[
      {title:t('itsm.form.viewTemplates.name'),dataIndex:'name',key:'name'},
      {title:t('itsm.form.viewTemplates.form'),key:'form',render:(_,item:TemplateItem)=>forms.find(form=>form.id===item.form_id)?.name || item.form_id},
      {title:t('itsm.form.viewTemplates.fieldOrder'),key:'fields',render:(_,item:TemplateItem)=>(item.layout?.fields || []).join(', ') || t('itsm.form.viewTemplates.unspecifiedOrder')},
    ]} />
    <OperateModal formValue={{ formId, name, fields, matchStatus }} title={t('itsm.form.viewTemplates.newTemplate')} open={open} onCancel={() => setOpen(false)} onOk={() => void save()} confirmLoading={saving}>
      <div className="flex flex-col gap-6">
        <FieldRow label={t('itsm.form.viewTemplates.form')} required error={formError}><Select aria-label={t('itsm.form.viewTemplates.form')} className="w-full" status={formError ? 'error' : undefined} showSearch optionFilterProp="label" value={formId} options={forms.map(item=>({value:item.id,label:item.name}))} onChange={value => { setFormId(value); setFormError(''); }} /></FieldRow>
        <FieldRow label={t('itsm.form.viewTemplates.name')} required error={nameError}><Input aria-label={t('itsm.form.viewTemplates.name')} status={nameError ? 'error' : undefined} value={name} onChange={event=>{ setName(event.target.value); setNameError(''); }} /></FieldRow>
        <FieldRow label={t('itsm.form.viewTemplates.fieldOrder')}><Input aria-label={t('itsm.form.viewTemplates.fieldOrder')} placeholder={t('itsm.form.viewTemplates.fieldOrderPlaceholder')} value={fields} onChange={event=>setFields(event.target.value)} /></FieldRow>
        <FieldRow label={t('itsm.form.viewTemplates.matchStatus')}><Input aria-label={t('itsm.form.viewTemplates.matchStatus')} value={matchStatus} onChange={event=>setMatchStatus(event.target.value)} /></FieldRow>
      </div>
    </OperateModal>
  </div>;
}
