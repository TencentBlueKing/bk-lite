'use client';
import { ArrowDownOutlined, ArrowUpOutlined, DeleteOutlined, QuestionCircleOutlined } from '@ant-design/icons';
import { Button, Checkbox, Input, Radio, Select, Table, Tabs, Tag, Tooltip } from 'antd';
import { useEffect, useId, useRef, useState } from 'react';
import { ItsmDrawer as OperateModal } from '@/app/itsm/components/interaction-surfaces';
import type { CanvasNodeData } from '../constants/demo-flow';
import type { FormFieldSchema, NodeActionDisplay } from '../types';
import { NODE_ACTIONS, displayActionLabel, nodeActionLabel, orderedNodeActions, ticketActionLabel } from '../constants/node-catalog';
import { useItsmApi } from '../api/useItsmApi';
import { UserSelector } from './user-selector';
import { FormRenderer } from './form-renderer';
import { useTranslation } from '@/utils/i18n';

export function flattenNodeFields(fields: FormFieldSchema[]): FormFieldSchema[] {
  return fields.flatMap(field => [field, ...flattenNodeFields(field.children || [])]);
}

function HintTip({ label, tip }: { label: string; tip: string }) {
  const { t } = useTranslation();
  return (
    <Tooltip title={tip}>
      <button type="button" aria-label={`${label}${t('itsm.design.nodeSettings.helpSuffix')}`} className="ms-1 inline-flex cursor-help border-0 bg-transparent p-0 text-sm leading-none text-[var(--color-text-3)]" onClick={(event) => event.preventDefault()}>
        <QuestionCircleOutlined />
      </button>
    </Tooltip>
  );
}

function FieldLabel({ label, tip, id, legend = false }: { label: string; tip?: string; id?: string; legend?: boolean }) {
  const Tag = legend ? 'legend' : 'span';
  return (
    <Tag className={`${legend ? 'float-left w-full' : ''} mb-2 inline-flex items-center text-sm leading-[22px] text-[var(--color-text-1)]`}>
      {id ? <span id={id}>{label}</span> : label}
      {tip ? <HintTip label={label} tip={tip} /> : null}
    </Tag>
  );
}
export function NodeSettings({ data: source, fields, onChange: commit }: { data: CanvasNodeData; fields: FormFieldSchema[]; onChange: (patch: Partial<CanvasNodeData>) => void }) {
  const { t, locale } = useTranslation();
  const [draft, setDraft] = useState<CanvasNodeData>();
  const data = draft || source;
  const onChange = (patch: Partial<CanvasNodeData>) => setDraft({ ...data, ...patch });
  const api = useItsmApi();
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState('handler');
  const [keyword, setKeyword] = useState('');
  const [groups, setGroups] = useState<{id:number;name:string}[]>([]);
  const [groupError, setGroupError] = useState('');
  const [groupLoading, setGroupLoading] = useState(false);
  const transferTargetsId = useId();
  const fieldTableSlot = useRef<HTMLDivElement>(null);
  const [fieldTableY, setFieldTableY] = useState(320);
  useEffect(() => {
    if (!open || tab !== 'fields' || typeof ResizeObserver === 'undefined') return;
    let frame = 0;
    const measure = () => {
      const slot = fieldTableSlot.current;
      if (!slot || slot.clientHeight < 80) return;
      const header = slot.querySelector('.ant-table-header')?.getBoundingClientRect().height ?? 39;
      const next = Math.max(160, Math.floor(slot.clientHeight - header));
      setFieldTableY(current => current === next ? current : next);
    };
    const observer = new ResizeObserver(measure);
    const attach = () => {
      const slot = fieldTableSlot.current;
      if (!slot) {
        frame = requestAnimationFrame(attach);
        return;
      }
      observer.observe(slot);
      measure();
    };
    attach();
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
    };
  }, [open, tab]);
  const flat = flattenNodeFields(fields);
  const actionOptions = NODE_ACTIONS.filter(action => !['retry','manual_run','template','respond'].includes(action.value) && (data.nodeType === 'approval' ? action.value !== 'submit' : !['approve','reject'].includes(action.value)) && (data.nodeType !== 'submit' || action.value !== 'return')).map(action => ({ ...action, label: nodeActionLabel(action.value, t) }));
  const actions = data.actions ?? actionOptions.map(action => action.value);
  const opinionOptions = actionOptions.filter(option => actions.includes(option.value));
  const requiredOpinionActions = opinionOptions.filter(option => data.requiredOpinionActions?.includes(option.value)).map(option => option.value);
  const displayActions = orderedNodeActions(actions, data.actionDisplay);
  const editableActions = displayActions.filter(row => opinionOptions.some(option => option.value === row.action));
  const previewLabel = data.actionDisplay?.length ? (action: string) => ticketActionLabel(action, t) : (action: string) => nodeActionLabel(action, t);
  const requiredOpinionLabels = displayActions.filter(row => requiredOpinionActions.includes(row.action))
    .map(row => displayActionLabel(row, previewLabel));
  const renderActionPreview = () => <div role="group" aria-label={t('itsm.design.nodeSettings.actionPreview')} className="flex flex-wrap gap-2">
    {displayActions.map(row => <Button key={row.action}>{displayActionLabel(row, previewLabel)}</Button>)}
  </div>;
  const updateActionDisplay = (actionDisplay: NodeActionDisplay[]) => onChange({ actionDisplay });
  const setEnabledActions = (enabled: string[]) => onChange({
    actions: enabled,
    actionDisplay: data.actionDisplay?.length ? orderedNodeActions(enabled, data.actionDisplay) : data.actionDisplay,
    requiredOpinionActions: data.requiredOpinionActions === undefined ? undefined : requiredOpinionActions.filter(action => enabled.includes(action)),
  });
  const moveAction = (index: number, offset: number) => {
    const reordered = [...editableActions];
    const [row] = reordered.splice(index, 1);
    reordered.splice(index + offset, 0, row);
    updateActionDisplay(reordered);
  };
  const applySettings = () => {
    commit({ ...data, ...(data.actionDisplay && { actionDisplay: data.actionDisplay.map(({ action, label }) => {
      const name = label?.trim();
      return name ? { action, label: name } : { action };
    }) }) });
    setOpen(false);
    setDraft(undefined);
  };
  const transferEnabled = actions.includes('transfer');
  const transferScope = data.transferScope;
  const transferUsers = transferScope?.type === 'users' && Array.isArray(transferScope.users) &&
    transferScope.users.every(user => typeof user === 'string' && user.trim()) ? transferScope.users : [];
  const transferGroupIds = transferScope?.type === 'handler_groups' && Array.isArray(transferScope.group_ids) &&
    transferScope.group_ids.every(id => Number.isSafeInteger(id) && id > 0) ? transferScope.group_ids : [];
  const transferScopeMissing = (transferScope?.type === 'users' && !transferUsers.length)
    || (transferScope?.type === 'handler_groups' && !transferGroupIds.length);
  const transferScopeError = transferScope != null && !['users', 'handler_groups'].includes(transferScope.type)
    ? t('itsm.design.nodeSettings.invalidTransferScope')
    : '';
  const needsGroups = open && (
    (tab === 'handler' && data.assigneeSource === 'handler_group') ||
    (tab === 'actions' && transferEnabled && transferScope?.type === 'handler_groups')
  );
  useEffect(() => {
    if (!needsGroups || !api.ready) return;
    let active = true;
    setGroupLoading(true);
    setGroupError('');
    void api.listWorkflowHandlerGroupOptions().then(result => {
      if (active) setGroups(result.items);
    }).catch(() => {
      if (active) {
        setGroups([]);
        setGroupError(t('itsm.design.nodeSettings.handlerGroupLoadFailed'));
      }
    }).finally(() => {
      if (active) setGroupLoading(false);
    });
    return () => { active = false; };
  }, [needsGroups, api.ready, api.listWorkflowHandlerGroupOptions, t]);
  const groupOptions = groups.map(group => ({ value: group.id, label: group.name }));
  const inherited = new Map<string, string>();
  const inherit = (items: FormFieldSchema[], mode?: string) => items.forEach(field => {
    if (mode) inherited.set(field.key, mode);
    const own = mode || (['hidden','readonly','disabled'].includes(field.state || '') ? (field.state === 'hidden' ? 'hidden' : 'read') : data.fieldPerm?.[field.key]);
    inherit(field.children || [], ['read','readonly','hidden'].includes(own || '') ? own : undefined);
  });
  inherit(fields);
  const setPerm = (field: FormFieldSchema, mode: string) => onChange({fieldPerm:{...data.fieldPerm,...Object.fromEntries(flattenNodeFields([field]).map(child => [child.key,mode]))}});
  const tree = (items: FormFieldSchema[]): FormFieldSchema[] => items.flatMap(item => {
    const children = tree(item.children || []);
    return !keyword || `${item.label} ${item.key}`.toLowerCase().includes(keyword.toLowerCase()) || children.length ? [{...item,children:children.length ? children : undefined}] : [];
  });
  const previewSchema = { version: 1, fields };
  const previewForm = <FormRenderer key={JSON.stringify(data.fieldPerm)} schema={previewSchema} fetchContext={{ preview: true, schema: previewSchema }} fieldPerm={data.fieldPerm as Parameters<typeof FormRenderer>[0]['fieldPerm']} hideSubmit onSubmit={() => undefined} />;
  const sourceTip = data.assigneeSource === 'service_group'
    ? t('itsm.design.nodeSettings.serviceGroupAssigneeHint')
    : data.assigneeSource === 'variable'
      ? t('itsm.design.nodeSettings.variableAssigneeHint')
      : '';
  return <>
    <div className="flex shrink-0 items-center gap-3">
      <button type="button" className="cursor-pointer whitespace-nowrap border-0 bg-transparent p-0 text-sm text-[var(--color-primary)] hover:underline" onClick={() => { setDraft(source); setTab('handler'); setOpen(true); }}>{t('itsm.design.nodeSettings.configureNode')}</button>
      <button type="button" className="cursor-pointer whitespace-nowrap border-0 bg-transparent p-0 text-sm text-[var(--color-primary)] hover:underline" onClick={() => { setDraft(source); setTab('preview'); setOpen(true); }}>{t('itsm.design.nodeSettings.previewNode')}</button>
    </div>
    <OperateModal title={t('itsm.design.nodeSettings.nodeConfiguration', undefined, { name: data.label })} open={open} formValue={data} onCancel={() => { setOpen(false); setDraft(undefined); }} width={920} styles={{ body: { display: 'flex', flexDirection: 'column', overflow: 'hidden', minHeight: 0, padding: '10px 24px 24px' }, footer: { padding: 24 } }} onOk={applySettings} okText={t('itsm.design.nodeSettings.applyToDraft')} okButtonProps={{ disabled: transferEnabled && (transferScopeMissing || Boolean(transferScopeError)) }}>
      <Tabs className="flex min-h-0 flex-1 flex-col [&_.ant-tabs-content-holder]:min-h-0 [&_.ant-tabs-content-holder]:flex-1 [&_.ant-tabs-content-holder]:overflow-hidden [&_.ant-tabs-content]:h-full [&_.ant-tabs-nav]:shrink-0 [&_.ant-tabs-tabpane]:h-full [&_.ant-tabs-tabpane]:overflow-y-auto" activeKey={tab} onChange={setTab} items={[
        {key:"preview", label:t('itsm.design.nodeSettings.preview'), children:<div className="flex flex-col gap-6">
          {previewForm}
          <div className="flex flex-col gap-2">
            {renderActionPreview()}
            {requiredOpinionLabels.length > 0 && <p className="m-0 text-xs leading-5 text-[var(--color-text-3)]">
              {t('itsm.design.nodeSettings.requiredOpinionBefore', undefined, { actions: requiredOpinionLabels.join(locale === 'en' ? ', ' : '、') })}
            </p>}
          </div>
        </div>},
        {key:'handler',label:t('itsm.design.nodeSettings.handler'),children:<div className="flex flex-col gap-6">
          <div className="flex flex-col">
            <FieldLabel label={t('itsm.design.nodeSettings.assigneeSource')} />
            <Select aria-label={t('itsm.design.nodeSettings.assigneeSource')} value={data.assigneeSource || 'users'} options={[{value:'users',label:t('itsm.design.nodeSettings.specifiedUsers')},{value:'handler_group',label:t('itsm.design.nodeSettings.specifiedHandlerGroup')},{value:'service_group',label:t('itsm.design.nodeSettings.useServiceHandlerGroup')},{value:'variable',label:t('itsm.design.nodeSettings.referenceUserField')}]} onChange={source => onChange({assigneeSource:source,assignees:[],assigneeValue:undefined})} />
            {sourceTip ? <p className="m-0 mt-2 text-xs leading-5 text-[var(--color-text-3)]">{sourceTip}</p> : null}
          </div>
          {(!data.assigneeSource || data.assigneeSource === 'users') && <div className="flex flex-col"><FieldLabel label={t('itsm.design.nodeSettings.handler')} /><UserSelector value={data.assignees} onChange={assignees => onChange({assignees})} /></div>}
          {data.assigneeSource === 'handler_group' && <div className="flex flex-col"><FieldLabel label={t('itsm.design.nodeSettings.handlerGroup')} /><Select aria-label={t('itsm.design.nodeSettings.handlerGroup')} showSearch loading={groupLoading} optionFilterProp="label" value={data.assigneeValue} options={groupOptions} onChange={assigneeValue=>onChange({assigneeValue})} />{groupError && <span role="alert">{groupError}</span>}</div>}
          {data.assigneeSource === 'variable' && <div className="flex flex-col"><FieldLabel label={t('itsm.design.nodeSettings.referenceUserField')} /><Select aria-label={t('itsm.design.nodeSettings.referenceUserField')} showSearch optionFilterProp="label" value={data.assigneeValue} options={[{value:'initiator',label:t('itsm.ticket.creator')},...flat.filter(field=>['user','singleUser','multiUser'].includes(field.type)).map(field=>({value:`form.${field.key}`,label:field.label}))]} onChange={assigneeValue=>onChange({assigneeValue})} /></div>}
          {data.assigneeSource !== 'service_group' && <div className="flex flex-col">
            <FieldLabel label={t('itsm.design.nodeSettings.whenNoAssignee')} tip={t('itsm.design.nodeSettings.noAssigneeHint')} />
            <Select aria-label={t('itsm.design.nodeSettings.whenNoAssignee')} value={data.original?.fallback || 'block'} options={[{value:'block',label:t('itsm.design.nodeSettings.blockUntilFixed')},...(data.original?.fallback && data.original.fallback !== 'block' ? [{value:data.original.fallback,label:t('itsm.design.nodeSettings.currentFallback', undefined, { fallback: data.original.fallback })}] : [])]} onChange={fallback=>onChange({original:{...data.original,id:data.original?.id || '',type:data.nodeType,name:data.label,fallback}})} />
          </div>}
          <div className="flex flex-col">
            <FieldLabel label={t('itsm.design.nodeSettings.multiAssigneeMode')} />
            <Select aria-label={t('itsm.design.nodeSettings.multiAssigneeMode')} value={data.multiMode || (data.orSign ? 'any' : 'single')} options={[{value:'single',label:t('itsm.design.nodeSettings.singleAssignee')},{value:'serial',label:t('itsm.design.nodeSettings.serialApproval')},{value:'any',label:t('itsm.design.nodeSettings.anyApproval')},{value:'all',label:t('itsm.design.nodeSettings.allApproval')}]} onChange={mode=>onChange({orSign:mode==='any',multiMode:mode})} />
          </div>
        </div>},
        {key:'actions',label:t('itsm.design.nodeSettings.actionButtons'),children:<div className="flex flex-col gap-6">
          <div className="flex flex-col">
            <FieldLabel label={t('itsm.design.nodeSettings.buttonPreview')} />
            {renderActionPreview()}
          </div>
          <div className="flex flex-col">
            <FieldLabel label={t('itsm.design.nodeSettings.allowedActions')} tip={t('itsm.design.nodeSettings.allowedActionsHint')} />
            <Checkbox.Group className="grid! grid-cols-4 gap-x-4 gap-y-2 [&_.ant-checkbox-wrapper]:m-0!" options={actionOptions} value={actions} onChange={value => setEnabledActions(value.map(String))} />
          </div>
          {editableActions.length > 0 && <fieldset aria-labelledby={`${transferTargetsId}-order`} className="flex flex-col">
            <FieldLabel legend id={`${transferTargetsId}-order`} label={t('itsm.design.nodeSettings.actionNameAndOrder')} tip={t('itsm.design.nodeSettings.actionNameAndOrderHint')} />
            <Table<NodeActionDisplay> size="small" bordered pagination={false} rowKey="action" dataSource={editableActions} columns={[
              { title: t('itsm.design.nodeSettings.defaultButtonName'), dataIndex: 'action', width: 180, render: action => nodeActionLabel(action, t) },
              { title: t('itsm.design.nodeSettings.displayNameEditable'), render: (_, row) => {
                const original = nodeActionLabel(row.action, t);
                return <Input id={`${transferTargetsId}-action-${row.action}`} aria-label={t('itsm.design.nodeSettings.actionDisplayName', undefined, { action: original })} value={row.label ?? ''} placeholder={ticketActionLabel(row.action, t)} maxLength={24}
                  onChange={event => updateActionDisplay(editableActions.map(item => item.action === row.action ? { ...item, label: event.target.value } : item))} />;
              } },
              { title: t('itsm.common.action'), width: 160, render: (_, row, index) => {
                const original = nodeActionLabel(row.action, t);
                return <div className="flex items-center gap-1">
                  <Tooltip title={t('itsm.design.nodeSettings.moveActionUp', undefined, { action: original })}>
                    <Button type="text" size="small" aria-label={t('itsm.design.nodeSettings.moveActionUp', undefined, { action: original })} icon={<ArrowUpOutlined aria-hidden="true" />} disabled={index === 0} onClick={() => moveAction(index, -1)} />
                  </Tooltip>
                  <Tooltip title={t('itsm.design.nodeSettings.moveActionDown', undefined, { action: original })}>
                    <Button type="text" size="small" aria-label={t('itsm.design.nodeSettings.moveActionDown', undefined, { action: original })} icon={<ArrowDownOutlined aria-hidden="true" />} disabled={index === editableActions.length - 1} onClick={() => moveAction(index, 1)} />
                  </Tooltip>
                  <Tooltip title={t('itsm.design.nodeSettings.deleteAction', undefined, { action: original })}>
                    <Button type="text" size="small" aria-label={t('itsm.design.nodeSettings.deleteAction', undefined, { action: original })} icon={<DeleteOutlined aria-hidden="true" />} onClick={() => setEnabledActions(actions.filter(action => action !== row.action))} />
                  </Tooltip>
                </div>;
              } },
            ]} />
          </fieldset>}
          {opinionOptions.length > 0 && <fieldset aria-labelledby={`${transferTargetsId}-opinion`} className="flex flex-col">
            <FieldLabel legend id={`${transferTargetsId}-opinion`} label={t('itsm.design.nodeSettings.opinionRequired')} tip={t('itsm.design.nodeSettings.opinionRequiredHint')} />
            <Checkbox.Group className="grid! grid-cols-4 gap-x-4 gap-y-2 [&_.ant-checkbox-wrapper]:m-0!" value={requiredOpinionActions} onChange={value => onChange({ requiredOpinionActions: value.map(String) })}>
              {opinionOptions.map(option => <Checkbox key={option.value} value={option.value} aria-label={t('itsm.design.nodeSettings.actionOpinionRequired', undefined, { action: option.label })}>
                {option.label}
              </Checkbox>)}
            </Checkbox.Group>
          </fieldset>}
          {transferEnabled && <fieldset className="flex flex-col">
            <FieldLabel legend label={t('itsm.design.nodeSettings.transferScope')} />
            <div className="flex flex-col gap-2">
            <Radio.Group
              value={transferScope == null ? 'all' : transferScope.type}
              options={[
                { value: 'all', label: t('itsm.design.nodeSettings.unrestrictedWithinOrg') },
                { value: 'users', label: t('itsm.design.nodeSettings.specifiedUsers') },
                { value: 'handler_groups', label: t('itsm.design.nodeSettings.specifiedHandlerGroup') },
              ]}
              onChange={event => {
                const mode = event.target.value;
                if (mode === 'users') {
                  onChange({ transferScope: { type: 'users', users: [] } });
                } else if (mode === 'handler_groups') {
                  onChange({ transferScope: { type: 'handler_groups', group_ids: [] } });
                } else {
                  onChange({ transferScope: null });
                }
              }}
            />
            {transferScope?.type === 'users' && <>
              <label htmlFor={transferTargetsId}><span className="mr-1 text-[var(--color-fail)]" aria-hidden="true" title={t('itsm.design.nodeSettings.required')}>*</span>{t('itsm.design.nodeSettings.transferUsers')}</label>
              <UserSelector id={transferTargetsId} ariaLabel={t('itsm.design.nodeSettings.transferUsers')}
                placeholder={t('itsm.design.nodeSettings.chooseUsers')} value={transferUsers}
                onChange={users => onChange({ transferScope: { type: 'users', users } })} />
            </>}
            {transferScope?.type === 'handler_groups' && <>
              <label htmlFor={transferTargetsId}><span className="mr-1 text-[var(--color-fail)]" aria-hidden="true" title={t('itsm.design.nodeSettings.required')}>*</span>{t('itsm.design.nodeSettings.transferHandlerGroups')}</label>
              <Select id={transferTargetsId} aria-label={t('itsm.design.nodeSettings.transferHandlerGroups')} placeholder={t('itsm.design.nodeSettings.chooseHandlerGroups')}
                mode="multiple" showSearch optionFilterProp="label" loading={groupLoading}
                notFoundContent={groupLoading ? t('itsm.design.nodeSettings.loadingHandlerGroups') : t('itsm.design.nodeSettings.noHandlerGroups')}
                value={transferGroupIds} options={groupOptions}
                onChange={group_ids => onChange({ transferScope: { type: 'handler_groups', group_ids } })} />
              {groupError && <span role="alert">{groupError}</span>}
            </>}
            {transferScopeError && <span className="text-xs text-[var(--color-text-3)]">{transferScopeError}</span>}
            </div>
          </fieldset>}
          {actions.length === 0 && <span className="text-xs text-[var(--color-text-3)]">{t('itsm.design.nodeSettings.noActionsHint')}</span>}
        </div>},
        {key:'fields',label:t('itsm.design.nodeSettings.fieldSettings'),children:<div className="flex h-full min-h-0 flex-col gap-4 overflow-hidden">
          <div className="flex items-center justify-between gap-3">
            <div className="flex shrink-0 items-center text-sm text-[var(--color-text-3)]">
              <span className="mr-2">{t('itsm.design.nodeSettings.setAllTo')}</span>
              {([
                ['edit', t('itsm.design.nodeSettings.editable')],
                ['read', t('itsm.design.form.stateReadonly')],
                ['hidden', t('itsm.design.form.stateHidden')],
              ] as const).map(([mode, label], index) => (
                <span key={mode} className="inline-flex items-center">
                  {index > 0 ? <span className="px-1.5" aria-hidden="true">/</span> : null}
                  <button
                    type="button"
                    className="cursor-pointer border-0 bg-transparent p-0 text-sm text-[var(--color-primary)] hover:underline"
                    onClick={() => onChange({ fieldPerm: Object.fromEntries(flat.map(field => [field.key, mode])) })}
                  >
                    {label}
                  </button>
                </span>
              ))}
            </div>
            <div className="flex items-center gap-3">
              <button type="button" className="cursor-pointer whitespace-nowrap border-0 bg-transparent p-0 text-sm text-[var(--color-primary)] hover:underline" onClick={() => setTab('preview')}>{t('itsm.design.nodeSettings.previewNode')}</button>
              <Input className="w-60" aria-label={t('itsm.design.nodeSettings.searchNodeFields')} placeholder={t('itsm.design.nodeSettings.searchFieldLabelOrKey')} value={keyword} onChange={event => setKeyword(event.target.value)} allowClear />
            </div>
          </div>
          <div ref={fieldTableSlot} className="min-h-0 flex-1 overflow-hidden">
          <Table<FormFieldSchema> rowKey="key" size="small" pagination={false} dataSource={tree(fields)} scroll={{ y: fieldTableY }} columns={[
            {title:t('itsm.design.form.fieldName'),dataIndex:'label',render:(label,field)=><span className="flex min-w-0 flex-col"><span>{label}{field.state && field.state !== 'default' && <Tag bordered={false} className="ml-1">{field.state === 'hidden' ? t('itsm.design.form.stateHidden') : field.state === 'readonly' ? t('itsm.design.form.stateReadonly') : t('itsm.design.form.stateDisabled')}</Tag>}</span><span className="text-xs text-[var(--color-text-3)] [overflow-wrap:anywhere]">{field.key}</span></span>},
            {title:<span className="inline-flex items-center text-sm leading-[22px]">{t('itsm.design.nodeSettings.currentNodeState')}<HintTip label={t('itsm.design.nodeSettings.currentNodeState')} tip={t('itsm.design.nodeSettings.currentNodeStateHint')} /></span>,render:(_,field)=><Select className="w-28" aria-label={t('itsm.design.nodeSettings.fieldState', undefined, { field: field.label })} value={inherited.get(field.key) || (data.fieldPerm?.[field.key]==='required'?'edit':data.fieldPerm?.[field.key] || 'edit')} disabled={inherited.has(field.key) || ['readonly','disabled','hidden'].includes(field.state || '')} options={[{value:'edit',label:t('itsm.design.nodeSettings.editable')},{value:'read',label:t('itsm.design.form.stateReadonly')},{value:'hidden',label:t('itsm.design.form.stateHidden')}]} onChange={mode=>setPerm(field,mode)} />},
            {title:t('itsm.design.nodeSettings.required'),render:(_,field)=><Checkbox aria-label={t('itsm.design.nodeSettings.fieldRequired', undefined, { field: field.label })} checked={Boolean(field.required || data.fieldPerm?.[field.key]==='required')} disabled={Boolean(inherited.has(field.key) || field.required || field.children?.length || ['read','readonly','hidden'].includes(data.fieldPerm?.[field.key] || '') || ['readonly','disabled','hidden'].includes(field.state || ''))} onChange={event=>onChange({fieldPerm:{...data.fieldPerm,[field.key]:event.target.checked?'required':'edit'}})} />},
          ]} />
          </div>
        </div>},
      ]} />
    </OperateModal>
  </>;
}
