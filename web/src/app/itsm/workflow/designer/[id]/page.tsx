'use client';

import { Alert, Button, Popconfirm, Select, Tabs, message } from 'antd';
import { showItsmError } from '@/app/itsm/components/error-feedback';
import { EditableDesignerName } from '../../../components/editable-designer-name';
import { DesignerLoadStatus, useDesignerLoad } from '../../../components/designer-load';
import { ItsmBackButton } from '@/app/itsm/components/back-button';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useCallback, useRef, useState } from 'react';
import { useItsmApi } from '../../../api/useItsmApi';
import { useTranslation } from '@/utils/i18n';
import { ItsmModal as OperateModal, usePageLeave } from '@/app/itsm/components/interaction-surfaces';
import { flattenNodeFields } from '../../../components/node-settings';
import { FlowDesigner } from '../../../components/flow-designer';
import { publishDesignedWorkflow } from '../../../components/publish-designed-workflow';
import { FormDesigner } from '../../../components/form-designer';
import { WorkflowPreview } from '../../../components/workflow-preview';
import { FormRenderer } from '../../../components/form-renderer';
import { DEMO_FLOW, type FlowDesign } from '../../../constants/demo-flow';
import type { FormFieldSchema, FormSchema } from '../../../types';

interface DesignPayload extends FlowDesign {
  locked?: boolean;
  can_publish: boolean;
  can_copy?: boolean;
  form_schema?: FormSchema;
  form_id?: number | null;
  workflow_name?: string;
  version_no?: number;
  version_id?: number | null;
}

const missing = (design: FlowDesign) => {
  const incoming = new Set(design.edges.map((edge) => edge.to));
  return design.nodes.filter((node) => node.type !== 'start' && !incoming.has(node.id)).map((node) => node.id)
    .concat(design.nodes.some((node) => node.type === 'end') ? [] : ['end'])
    .concat((design.settings?.pending_branches || []).map(branch => branch.gateway_id));
};

export default function WorkflowDesignerPage() {
  return <Suspense fallback={null}><WorkflowDesignerRoute /></Suspense>;
}

function WorkflowDesignerRoute() {
  const params = useParams<{ id: string }>();
  const version = useSearchParams().get('version');
  const viewedVersion = version && /^\d+$/.test(version) ? Number(version) : undefined;
  return <WorkflowEditor key={`${params.id}:${viewedVersion || ''}`} workflowId={Number(params.id)} viewedVersion={viewedVersion} />;
}

function WorkflowEditor({ workflowId, viewedVersion }: { workflowId: number; viewedVersion?: number }) {
  const { t } = useTranslation();
  const router = useRouter();
  const api = useItsmApi();
  const [name, setName] = useState('');
  const [versionNo, setVersionNo] = useState(0);
  const [versionId, setVersionId] = useState<number | null>(null);
  const [locked, setLocked] = useState(false);
  const [canPublish, setCanPublish] = useState(false);
  const [canCopy, setCanCopy] = useState(false);
  const [formId, setFormId] = useState<number | null>(null);
  const [fields, setFields] = useState<FormFieldSchema[]>([]);
  const [design, setDesign] = useState<FlowDesign>(DEMO_FLOW);
  const [baseline,setBaseline]=useState('');
  const dirty = !!baseline && JSON.stringify({design,fields}) !== baseline;
  usePageLeave(!locked && !viewedVersion && dirty);
  const [invalid, setInvalid] = useState<string[]>([]);
  const [tab, setTab] = useState('form');
  const [preview, setPreview] = useState(false);
  const [busy, setBusy] = useState(false);
  const [templateOpen, setTemplateOpen] = useState(false);
  const [templates, setTemplates] = useState<{id:number;name:string}[]>([]);
  const [templateId, setTemplateId] = useState<number>();
  const [templateSchema, setTemplateSchema] = useState<FormSchema>();
  const [formBase, setFormBase] = useState<Partial<FormSchema>>({});
  const [templateLoading, setTemplateLoading] = useState(false);
  const templateRequest = useRef(0);
  const openTemplates = async () => {
    templateRequest.current++; setTemplateOpen(true); setTemplateSchema(undefined); setTemplateId(undefined); setTemplateLoading(true);
    try { const result = await api.listForms() as {items:{id:number;name:string}[]}; setTemplates(result.items || []); }
    catch (error) { showItsmError(error, t('itsm.ticket.loadFailed'), message.error); }
    finally { setTemplateLoading(false); }
  };
  const selectTemplate = async (id:number) => {
    const request = ++templateRequest.current;
    setTemplateId(id); setTemplateSchema(undefined); setTemplateLoading(true);
    try { const result = await api.getForm(id) as {schema:FormSchema}; if (request === templateRequest.current) setTemplateSchema(result.schema); }
    catch (error) { if (request === templateRequest.current) showItsmError(error, t('itsm.ticket.loadFailed'), message.error); }
    finally { if (request === templateRequest.current) setTemplateLoading(false); }
  };

  const read = useCallback(async () => {
    const data = await api.getDesign(workflowId, viewedVersion) as DesignPayload;
    if (data.form_schema) return { data, schema: data.form_schema };
    const form = data.form_id ? await api.getForm(data.form_id) as { schema?: FormSchema } : null;
    return { data, schema: form?.schema };
  }, [api.getDesign, api.getForm, workflowId, viewedVersion]);
  const apply = useCallback(({ data, schema }: Awaited<ReturnType<typeof read>>) => {
    setName(data.workflow_name || '');
    setVersionNo(data.version_no || 0);
    setVersionId(data.version_id ?? null);
    setLocked(Boolean(data.locked));
    setCanPublish(data.can_publish);
    setCanCopy(Boolean(data.can_copy));
    setFormId(data.form_id ?? null);
    const nextDesign = data.nodes?.length ? { nodes: data.nodes, edges: data.edges || [], settings: data.settings } : DEMO_FLOW;
    const nextFields = schema?.fields || [];
    setDesign(nextDesign);
    setFormBase(schema || {});
    setFields(nextFields);
    setBaseline(JSON.stringify({ design: nextDesign, fields: nextFields }));
  }, []);
  const { ready, error, load } = useDesignerLoad(api.ready && Boolean(workflowId), read, apply);

  const updateDesign = useCallback((next: FlowDesign) => {
    if (!viewedVersion) setDesign((current) => ({ ...current, ...next }));
  }, [viewedVersion]);

  const schema: FormSchema = { ...formBase, version: 1, fields };

  const ensureForm = async () => {
    if (formId) {
      return formId;
    }
    const created = await api.createForm({ name: t('itsm.design.formSuffix', undefined, { name }), key: `form_${workflowId}_${Date.now()}` }) as { id: number };
    await api.saveDesign(workflowId, { ...design, form_id: created.id } as FlowDesign & { form_id: number });
    setFormId(created.id);
    return created.id;
  };

  const save = async () => {
    setBusy(true);
    try {
      const id = await ensureForm();
      if (id) {
        await api.saveForm(id, schema);
      }
      if (!locked) {
        await api.saveDesign(workflowId, { ...design, form_schema: schema });
      }
      message.success(locked ? t('itsm.design.lockedSave') : t('itsm.design.saved'));
      await load();
    } catch (error) {
      showItsmError(error, t('itsm.design.saveFailed'), message.error);
    } finally {
      setBusy(false);
    }
  };

  const createDraft = async () => {
    setBusy(true);
    try {
      await api.saveDesign(workflowId, { draft_from_version: versionNo });
      message.success('已打开草稿');
      await load();
    } catch (error) {
      showItsmError(error, t('itsm.design.copyFailed'), message.error);
    } finally {
      setBusy(false);
    }
  };

  const copyFlow = async () => {
    if (dirty && !locked) { message.warning('请先保存草稿，再复制为新流程'); return; }
    setBusy(true);
    try {
      const copied = await api.duplicateWorkflow(workflowId, versionNo) as { id: number };
      router.push(`/itsp/workflow/designer/${copied.id}`);
    } catch (error) { showItsmError(error, '复制流程失败', message.error); }
    finally { setBusy(false); }
  };

  const discardDraft = async () => {
    if (!versionId) return;
    setBusy(true);
    try {
      await api.discardWorkflowDraft(workflowId, versionId);
      message.success(`V${versionNo} 草稿已丢弃`);
      await load();
    } catch (error) { showItsmError(error, '丢弃草稿失败', message.error); }
    finally { setBusy(false); }
  };

  const publish = async () => {
    const ids = missing(design);
    setInvalid(ids);
    const pending = design.settings?.pending_branches || [];
    if (pending.length) {
      message.warning(`分支 ${pending[0].name || pending[0].id} 尚未连接节点`);
      setTab('flow');
      return;
    }
    if (ids.length) {
      message.warning(t('itsm.design.unlinked'));
      setTab('flow');
      return;
    }
    setBusy(true);
    try {
      const id = await ensureForm();
      await publishDesignedWorkflow(api, workflowId, id, schema, design);
      message.success(t('itsm.design.published'));
      await load();
    } catch (error) {
      showItsmError(error, t('itsm.design.publishFailed'), message.error);
    } finally {
      setBusy(false);
    }
  };

  if (!ready) return <DesignerLoadStatus error={error} retry={load} href="/itsp/workflow" label="返回流程列表" />;

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-lg bg-[var(--color-bg)]">
      <div className="sticky top-0 z-30 flex shrink-0 flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-2">
        <div className="flex items-center gap-2">
          <ItsmBackButton href="/itsp/workflow" label="返回流程列表" />
          <div className="flex items-center gap-2.5">
            <EditableDesignerName name={name} label="流程名称" fallback={t('itsm.design.flowFallback')} disabled={busy || Boolean(viewedVersion)}
              onSave={async next => { await api.renameWorkflow(workflowId, next); setName(next); }} />
            <span className="rounded bg-[var(--color-fill-1)] px-2 py-0.5 text-xs font-medium text-[var(--color-text-2)]">
              V{versionNo || 1}
            </span>
            <span
              className={`rounded px-2 py-0.5 text-xs font-medium ${
                locked
                  ? 'bg-[var(--color-primary-bg-active)] text-[var(--color-primary)]'
                  : 'bg-[var(--color-fill-1)] text-[var(--color-text-3)]'
              }`}
            >
              {viewedVersion ? '已发布 · 只读' : locked ? t('itsm.design.active') : t('itsm.design.draft')}
            </span>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="link" disabled={locked} className="px-0 mr-1" onClick={()=>void openTemplates()}>选择表单模板</Button>
          <Button onClick={() => setPreview((current) => !current)}>{preview ? t('itsm.design.backDesign') : t('itsm.design.preview')}</Button>
          <div className="mx-1 h-4 w-px bg-[var(--color-border)]" />
          <Button loading={busy} disabled={locked} onClick={() => { void save(); }}>{t('itsm.common.save')}</Button>
          {locked && !viewedVersion && <Button loading={busy} onClick={() => { void createDraft(); }}>新建草稿</Button>}
          {canCopy && versionNo > 0 && <Button loading={busy} disabled={busy} onClick={() => { void copyFlow(); }}>复制为新流程</Button>}
          {!locked && versionId && <Popconfirm title={`丢弃 V${versionNo} 草稿？`} description="草稿设计将删除，无法恢复；已发布版本和已有工单不受影响。" okText="确认丢弃" cancelText="取消" onConfirm={() => void discardDraft()}><Button danger loading={busy}>丢弃草稿</Button></Popconfirm>}
          {canPublish && <Button type="primary" loading={busy} disabled={locked} onClick={() => { void publish(); }}>{t('itsm.design.publish')}</Button>}
        </div>
      </div>
      <OperateModal title="从表单模板创建" open={templateOpen} width={800} onCancel={()=>{ templateRequest.current++; setTemplateOpen(false); }} confirmLoading={templateLoading} okButtonProps={{disabled:!templateSchema || templateLoading}} onOk={()=>{
        if (!templateSchema) return;
        setFormId(null); setFormBase(structuredClone(templateSchema)); setFields(structuredClone(templateSchema.fields));
        setDesign(current=>({...current,nodes:current.nodes.map(node=>({...node,field_perm:{}})),settings:{...current.settings,template_source_id:templateId}}));
        setTemplateOpen(false); message.success('已复制模板，请保存流程');
      }}>
        <div className="flex flex-col gap-6">
          <div>
            <Select className="w-full" aria-label="选择表单模板" placeholder="请选择表单模板" showSearch optionFilterProp="label" loading={templateLoading} value={templateId} options={templates.map(item=>({value:item.id,label:item.name}))} onChange={id=>void selectTemplate(id)} />
            <p className="m-0 mt-1 text-xs text-[var(--color-text-3)]">复制后独立维护，不影响原模板。应用将替换当前表单并清空节点字段权限，请重新检查节点配置。</p>
          </div>
          {templateSchema && <FormRenderer key={templateId} schema={templateSchema} readOnly hideSubmit onSubmit={()=>undefined} />}
        </div>
      </OperateModal>
      {locked ? (
        <Alert
          type="warning"
          showIcon
          message={viewedVersion ? `正在查看 V${viewedVersion} 已发布版本，草稿内容不会改变。` : t('itsm.design.lockedHint')}
        />
      ) : null}
      {preview ? (
        <WorkflowPreview schema={schema} design={design} />
      ) : (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-[var(--color-bg)] px-3">
          <Tabs
            className="flex min-h-0 flex-1 flex-col [&_.ant-tabs-content]:h-full [&_.ant-tabs-content-holder]:min-h-0 [&_.ant-tabs-content-holder]:flex-1 [&_.ant-tabs-nav]:sticky [&_.ant-tabs-nav]:top-0 [&_.ant-tabs-nav]:z-20 [&_.ant-tabs-nav]:mb-2 [&_.ant-tabs-nav]:bg-[var(--color-bg)] [&_.ant-tabs-tabpane]:h-full"
            activeKey={tab}
            onChange={setTab}
            items={[
              {
                key: 'form',
                label: t('itsm.design.formTab'),
                children: (
                  <div className={`h-full min-h-0 overflow-hidden ${locked ? 'pointer-events-none opacity-60' : ''}`}>
                    <FormDesigner fields={fields} onChange={setFields} />
                  </div>
                ),
              },
              {
                key: 'flow',
                label: t('itsm.design.flowTab'),
                children: (
                  <div className={`h-full ${locked ? 'pointer-events-none opacity-60' : ''}`}>
                    <FlowDesigner
                      design={design}
                      fields={flattenNodeFields(fields).map((field) => field.key)}
                      formFields={fields}
                      invalidNodeIds={invalid}
                      onChange={updateDesign}
                    />
                  </div>
                ),
              },
            ]}
          />
        </div>
      )}
    </div>
  );
}
