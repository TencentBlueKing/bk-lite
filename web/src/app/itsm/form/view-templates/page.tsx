'use client';

import { Input, Select, message } from 'antd';
import { showItsmError } from '@/app/itsm/components/error-feedback';
import { ItsmModal as OperateModal } from '@/app/itsm/components/interaction-surfaces';
import ItsmListTable from '../../components/itsm-list-table';
import { ItsmListToolbar, ItsmCreateButton } from '../../components/list-controls';
import { FieldRow } from '../../components/field-row';
import { useCallback, useEffect, useState } from 'react';
import { useItsmApi } from '../../api/useItsmApi';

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
    void load().catch((error: unknown) => showItsmError(error, '加载失败', message.error));
  }, [api.ready, load]);

  const save = async () => {
    const nextForm = formId ? '' : '请选择表单';
    const nextName = name.trim() ? '' : '请填写模板名称';
    setFormError(nextForm);
    setNameError(nextName);
    if (nextForm || nextName) return;
    setSaving(true);
    try {
      await api.createViewTemplate({ form_id: formId, name: name.trim(), layout: { fields: fields.split(',').map(item => item.trim()).filter(Boolean) }, match_rules: matchStatus.trim() ? {status: matchStatus.trim()} : {} });
      setOpen(false); setName(''); await load();
    } catch (error) { showItsmError(error, '保存失败', message.error); }
    finally { setSaving(false); }
  };
  return <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
    <ItsmListToolbar search={{value:keyword,onChange:setKeyword,placeholder:'搜索模板名称'}} actions={<ItsmCreateButton onClick={() => { setFormError(''); setNameError(''); setOpen(true); }} />} />
    <ItsmListTable fill queryKey={keyword} rowKey="id" dataSource={items.filter(item => item.name.toLowerCase().includes(keyword.trim().toLowerCase()))} columns={[
      {title:'名称',dataIndex:'name',key:'name'},
      {title:'表单',key:'form',render:(_,item:TemplateItem)=>forms.find(form=>form.id===item.form_id)?.name || item.form_id},
      {title:'字段顺序',key:'fields',render:(_,item:TemplateItem)=>(item.layout?.fields || []).join('、') || '未指定顺序'},
    ]} />
    <OperateModal formValue={{ formId, name, fields, matchStatus }} title="新建视图模板" open={open} onCancel={() => setOpen(false)} onOk={() => void save()} confirmLoading={saving}>
      <div className="flex flex-col gap-6">
        <FieldRow label="表单" required error={formError}><Select className="w-full" status={formError ? 'error' : undefined} showSearch optionFilterProp="label" value={formId} options={forms.map(item=>({value:item.id,label:item.name}))} onChange={value => { setFormId(value); setFormError(''); }} /></FieldRow>
        <FieldRow label="名称" required error={nameError}><Input status={nameError ? 'error' : undefined} value={name} onChange={event=>{ setName(event.target.value); setNameError(''); }} /></FieldRow>
        <FieldRow label="字段顺序"><Input placeholder="字段标识，逗号分隔" value={fields} onChange={event=>setFields(event.target.value)} /></FieldRow>
        <FieldRow label="匹配状态"><Input value={matchStatus} onChange={event=>setMatchStatus(event.target.value)} /></FieldRow>
      </div>
    </OperateModal>
  </div>;
}
