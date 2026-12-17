'use client';

import { ClearOutlined, CloseOutlined, CopyOutlined, LinkOutlined, PlusOutlined } from '@ant-design/icons';
import { Alert, App, Button, Form, Input, InputNumber, Radio, Select, Tooltip } from 'antd';
import { useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from 'react';

import useJobApi from '@/app/job/api';
import ScriptEditor, { type ScriptLang } from '@/components/script-editor';
import { useTranslation } from '@/utils/i18n';
import type { DataReferenceOption } from '../lib/data-references';
import {
  isJobExecutionParamExpression,
  isJobExecutionParamReference,
  MASKED_TEMPLATE_DEFAULT,
  MAX_JOB_EXECUTION_PARAMS,
  readJobExecutionParamBindings,
  templateBindingForParam,
  type JobExecutionParamBinding,
} from '../lib/job-execution-params';
import type { JsonSchema, NodeTarget } from '../lib/types';
import { fallbackTargetLabel, targetSourceOf, useResolvedTargets } from './job-selected-targets';
import { isWorkflowReferenceDrag, ReferenceDropGuard } from './reference-drop-guard';
import { ReportContractGuideDrawer } from './report-contract-guide-drawer';
import { SchemaNodeField } from './schema-node-form';
import { WorkflowNodeTitleField } from './workflow-node-title-field';
import { WORKFLOW_REFERENCE_MIME } from './workflow-template-text-field';

const SCRIPT_LANGS: ScriptLang[] = ['shell', 'bat', 'python', 'powershell'];
type ContentMode = 'temporary' | 'script' | 'playbook';

interface TemplateParamDefinition {
  name: string;
  description?: string;
  default?: string;
  is_encrypted?: boolean;
  is_required?: boolean;
}

interface TemplateOption {
  id: number;
  name: string;
}

function contentModeOf(value: Record<string, unknown>): ContentMode {
  if (typeof value.playbook_id === 'number') return 'playbook';
  if (typeof value.script_id === 'number') return 'script';
  return 'temporary';
}

function targetsIncludeNode(value: unknown): boolean {
  return fixedTargetIds(value).some((item) => item.startsWith('node:'));
}

function withoutTemporaryScript(value: Record<string, unknown>): Record<string, unknown> {
  const next = { ...value };
  delete next.script_type;
  delete next.script_content;
  delete next.execution_params;
  return next;
}

function scriptLang(value: unknown): ScriptLang {
  return SCRIPT_LANGS.find((lang) => lang === value) ?? 'shell';
}

function scriptTemplates(t: (id: string, defaultMessage?: string) => string): Record<ScriptLang, string> {
  return {
    shell: t('job.scriptTemplateShell', '#!/bin/bash\n# 仅支持位置参数，按填写顺序传入。\n# 示例：依次填写 prod 和 7，脚本中这样读取：\n# env_name="$1"\n# days="$2"\n\n# 任务正常结束\njob_success() {\n    echo "[INFO] Job completed successfully"\n    exit 0\n}\n\n# 任务异常结束\njob_fail() {\n    echo "[ERROR] Job failed"\n    exit 1\n}\n\n# ---------- 在此处编写脚本逻辑 ----------\n\n\n\n# ---------- 结束 ----------\njob_success'),
    bat: t('job.scriptTemplateBat', '@echo off\nREM 作业服务和 Windows 执行器均支持 Bat 传参时，仅支持按填写顺序传入位置参数。\nREM 示例：依次填写 prod 和 7，用 %~1 读取 prod，用 %~2 读取 7。\nREM 在此处编写批处理脚本\n'),
    python: t('job.scriptTemplatePython', '#!/usr/bin/env python3\n# 仅支持位置参数，按填写顺序传入。\n# 示例：依次填写 prod 和 7，脚本中这样读取：\n# import sys\n# env_name, days = sys.argv[1], sys.argv[2]\n# 在此处编写 Python 脚本\n'),
    powershell: t('job.scriptTemplatePowershell', '# 仅支持位置参数，按填写顺序传入。\n# 示例：依次填写 prod 和 7，脚本中这样读取：\n# $envName = $args[0]\n# $days = $args[1]\n# 在此处编写 PowerShell 脚本\n'),
  };
}

function fixedTargetIds(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.map(String).filter((item) => Boolean(targetSourceOf(item)));
}

function scriptParamReference(lang: ScriptLang, position: number): string | undefined {
  switch (lang) {
    case 'shell': return position < 10 ? `$${position}` : `\${${position}}`;
    case 'bat': return position < 10 ? `%~${position}` : undefined;
    case 'python': return `__import__('sys').argv[${position}]`;
    case 'powershell': return `$args[${position - 1}]`;
  }
}

function scriptParamToken(lang: ScriptLang, position: number): string | undefined {
  const reference = scriptParamReference(lang, position);
  return reference && (lang === 'shell' || lang === 'bat') ? `"${reference}"` : reference;
}

function ExecutionParamsField({
  bindings,
  references,
  lang,
  disabled,
  canRemove,
  onChange,
  onAddReference,
}: {
  bindings: JobExecutionParamBinding[];
  references: DataReferenceOption[];
  lang: ScriptLang;
  disabled: boolean;
  canRemove: (index: number) => boolean;
  onChange: (next: JobExecutionParamBinding[]) => void;
  onAddReference: (expression: string) => void;
}) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [draggedOver, setDraggedOver] = useState(false);
  const full = bindings.length >= MAX_JOB_EXECUTION_PARAMS;
  const emptyParam: JobExecutionParamBinding = { kind: 'literal', value: '' };
  const copyParam = async (reference: string) => {
    try {
      await navigator.clipboard.writeText(reference);
      message.success(t('common.copySuccess'));
    } catch {
      message.error(t('common.copyFailed'));
    }
  };
  const updateParam = (index: number, binding: JobExecutionParamBinding) => {
    onChange(bindings.map((current, position) => position === index ? binding : current));
  };
  const allowDrop = (event: DragEvent<HTMLDivElement>) => {
    if (!isWorkflowReferenceDrag(event)) return;
    event.preventDefault();
    event.stopPropagation();
    event.dataTransfer.dropEffect = disabled || full ? 'none' : 'copy';
    setDraggedOver(!disabled && !full);
  };
  const dropReference = (event: DragEvent<HTMLDivElement>) => {
    setDraggedOver(false);
    if (!isWorkflowReferenceDrag(event)) return;
    event.preventDefault();
    event.stopPropagation();
    if (!disabled) onAddReference(event.dataTransfer.getData(WORKFLOW_REFERENCE_MIME));
  };

  return (
    <div
      role="group"
      aria-label={t('workflowOrchestration.editor.executionParams', '执行参数')}
      className={`flex flex-col gap-2 rounded-md ${draggedOver ? 'ring-2 ring-[var(--color-primary)]/35' : ''}`}
      onDragOverCapture={allowDrop}
      onDragLeave={(event) => {
        if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDraggedOver(false);
      }}
      onDropCapture={dropReference}
    >
      {bindings.map((binding, index) => {
        const position = index + 1;
        const label = t('workflowOrchestration.editor.executionParamPosition', '参数 {position}', { position });
        const reference = scriptParamReference(lang, position);
        const copyLabel = t('workflowOrchestration.editor.copyExecutionParam', '复制参数 {position} 的取值表达式', { position });
        const remove = canRemove(index);
        const actionLabel = remove
          ? t('workflowOrchestration.editor.removeExecutionParam', '删除参数 {position}', { position })
          : t('workflowOrchestration.editor.clearExecutionParam', '清空参数 {position}，保留位置', { position });
        return <div key={position} className="flex min-w-0 items-start gap-2">
          <span className="min-w-5 pt-1.5 text-right text-xs tabular-nums text-[var(--color-text-2)]" aria-hidden="true">{position}</span>
          <div className="min-w-0 flex-1">
            {binding.kind === 'literal' ? <Input.TextArea
              aria-label={label}
              autoSize={{ minRows: 1, maxRows: 4 }}
              readOnly={disabled}
              value={typeof binding.value === 'string' ? binding.value : JSON.stringify(binding.value)}
              onChange={(event) => updateParam(index, { kind: 'literal', value: event.target.value })}
            /> : <Input
              aria-label={label}
              prefix={<LinkOutlined aria-hidden="true" />}
              readOnly
              value={binding.expression}
              title={references.find((reference) => reference.value === binding.expression)?.label || binding.expression}
            />}
          </div>
          <Tooltip title={reference ?? t('workflowOrchestration.editor.batCopyPositionLimit', 'Bat 从第 10 个参数起需用 SHIFT 读取。')}>
            <Button
              type="text"
              className="shrink-0"
              aria-label={copyLabel}
              icon={<CopyOutlined aria-hidden="true" />}
              disabled={!reference}
              onClick={() => { if (reference) void copyParam(reference); }}
            />
          </Tooltip>
          {!disabled && <Button
            type="text"
            className="shrink-0"
            aria-label={actionLabel}
            title={actionLabel}
            icon={remove ? <CloseOutlined /> : <ClearOutlined />}
            disabled={!remove && binding.kind === 'literal' && binding.value === ''}
            onClick={() => remove ? onChange(bindings.slice(0, -1)) : updateParam(index, emptyParam)}
          />}
        </div>;
      })}
      {!disabled && <div className="flex flex-wrap items-center gap-2">
        <Button icon={<PlusOutlined aria-hidden="true" />} disabled={full} onClick={() => onChange([...bindings, emptyParam])}>
          {t('workflowOrchestration.editor.addExecutionParam', '添加参数')}
        </Button>
        {references.length > 0 && <Select<string | null>
          className="min-w-40 max-w-full flex-1"
          disabled={full}
          showSearch
          optionFilterProp="label"
          aria-label={t('workflowOrchestration.editor.addExecutionParamReference', '添加上游字段')}
          placeholder={t('workflowOrchestration.editor.addExecutionParamReference', '添加上游字段')}
          value={null}
          options={references.map((reference) => ({ value: reference.value, label: reference.label }))}
          onChange={(expression) => { if (expression) onAddReference(expression); }}
        />}
      </div>}
      {disabled && bindings.length === 0 && <span className="text-[var(--color-text-2)]">—</span>}
    </div>
  );
}

function TemplateParamsField({
  definitions,
  bindings,
  references,
  disabled,
  onChange,
}: {
  definitions: TemplateParamDefinition[];
  bindings: JobExecutionParamBinding[];
  references: DataReferenceOption[];
  disabled: boolean;
  onChange: (next: JobExecutionParamBinding[]) => void;
}) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const stored = new Map(bindings.filter((binding) => binding.name).map((binding) => [binding.name, binding]));
  const save = (name: string, binding: JobExecutionParamBinding | null) => {
    const next = templateBindingForParam(name, binding);
    const rest = bindings.filter((item) => item.name !== name);
    onChange(next ? [...rest, next] : rest);
  };
  const bindReference = (name: string, expression: string) => {
    const reference = references.find((item) => item.value === expression);
    if (!reference) {
      message.warning(t('workflowOrchestration.editor.unknownReferenceDrop', '无法识别拖入的上游字段'));
      return;
    }
    if (!isJobExecutionParamExpression(reference.value) || !isJobExecutionParamReference(reference)) {
      message.warning(t('workflowOrchestration.editor.incompatibleExecutionParamReference', '执行参数只支持类型已声明的非敏感上游字段'));
      return;
    }
    save(name, { kind: 'reference', expression });
  };

  if (definitions.length === 0) return <span className="text-[var(--color-text-2)]">—</span>;
  return <div className="flex flex-col gap-2">
    {definitions.map((definition) => {
      const binding = stored.get(definition.name);
      const label = definition.description ? `${definition.name} ${definition.description}` : definition.name;
      const placeholder = definition.is_encrypted
        ? t('workflowOrchestration.editor.useTemplateDefault', '使用模板当前默认值')
        : definition.default || t('workflowOrchestration.editor.useTemplateDefault', '使用模板当前默认值');
      return <div key={definition.name} className="flex min-w-0 items-start gap-2">
        <span className="w-28 shrink-0 truncate pt-1.5 text-xs text-[var(--color-text-2)]" title={label}>
          {definition.is_required ? <span className="mr-1 text-[var(--color-error)]">*</span> : null}
          {definition.name}
        </span>
        <div className="min-w-0 flex-1">
          {binding?.kind === 'reference' ? <Input
            aria-label={definition.name}
            prefix={<LinkOutlined aria-hidden="true" />}
            readOnly
            value={binding.expression}
          /> : <Input.TextArea
            aria-label={definition.name}
            autoSize={{ minRows: 1, maxRows: 4 }}
            readOnly={disabled}
            placeholder={placeholder}
            value={binding?.kind === 'literal' && binding.value !== MASKED_TEMPLATE_DEFAULT ? String(binding.value) : ''}
            onChange={(event) => save(definition.name, event.target.value === '' ? null : { kind: 'literal', value: event.target.value })}
          />}
        </div>
        {!disabled && binding ? <Button
          type="text"
          className="shrink-0"
          aria-label={t('workflowOrchestration.editor.revertTemplateParam', '恢复参数 {name} 的模板默认值', { name: definition.name })}
          icon={<ClearOutlined />}
          onClick={() => save(definition.name, null)}
        /> : null}
        {!disabled && <Select<string | null>
          className="w-40 shrink-0"
          disabled={disabled}
          showSearch
          optionFilterProp="label"
          aria-label={t('workflowOrchestration.editor.addExecutionParamReference', '添加上游字段')}
          placeholder={t('workflowOrchestration.editor.addExecutionParamReference', '添加上游字段')}
          value={null}
          options={references.map((reference) => ({ value: reference.value, label: reference.label }))}
          onChange={(expression) => { if (expression) bindReference(definition.name, expression); }}
        />}
      </div>;
    })}
  </div>;
}

export function JobExecuteForm({
  schema,
  value,
  references,
  nodeTitle,
  readOnly,
  fieldActions = {},
  targetRecords,
  onChange,
  onNodeTitleChange,
}: {
  schema?: JsonSchema;
  value: Record<string, unknown>;
  references: DataReferenceOption[];
  nodeTitle?: string;
  readOnly: boolean;
  fieldActions?: Record<string, ReactNode>;
  targetRecords?: Record<string, NodeTarget>;
  onChange: (value: Record<string, unknown>) => void;
  onNodeTitleChange?: (value: string) => void;
}) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const jobApi = useJobApi();
  const jobApiRef = useRef(jobApi);
  jobApiRef.current = jobApi;
  const messageRef = useRef(message);
  messageRef.current = message;
  const tRef = useRef(t);
  tRef.current = t;
  const [contentMode, setContentMode] = useState<ContentMode>(() => contentModeOf(value));
  const [templateOptions, setTemplateOptions] = useState<TemplateOption[]>([]);
  const [templateParams, setTemplateParams] = useState<TemplateParamDefinition[]>([]);
  const nodeTargets = targetsIncludeNode(value.targets);
  const lang = scriptLang(value.script_type);
  const templates = useMemo(() => scriptTemplates(t), [t]);
  const [drafts, setDrafts] = useState<Record<ScriptLang, string>>(() => {
    const current = scriptLang(value.script_type);
    const content = String(value.script_content || '');
    const initial = readOnly ? { shell: '', bat: '', python: '', powershell: '' } : scriptTemplates(t);
    return { ...initial, [current]: content || initial[current] };
  });
  const targetIds = fixedTargetIds(value.targets);
  const { records, mergeRecords } = useResolvedTargets(targetIds);

  useEffect(() => {
    const content = String(value.script_content || '');
    if (!content) return;
    setDrafts((prev) => (prev[lang] === content ? prev : { ...prev, [lang]: content }));
  }, [lang, value.script_content]);

  const seededScript = useRef(Boolean(String(value.script_content || '')) || contentMode !== 'temporary');
  useEffect(() => {
    if (readOnly || contentMode !== 'temporary' || seededScript.current) return;
    seededScript.current = true;
    onChange({ ...value, script_type: lang, script_content: templates[lang] });
  }, [contentMode, lang, onChange, readOnly, templates, value]);

  useEffect(() => {
    if (contentMode === 'temporary') return undefined;
    let cancelled = false;
    const load = contentMode === 'script'
      ? jobApiRef.current.getScriptList({ page: 1, page_size: 100 })
      : jobApiRef.current.getPlaybookList({ page: 1, page_size: 100 });
    load
      .then((response) => {
        if (cancelled) return;
        const next = (response.items || []).map((item) => ({ id: item.id, name: item.name }));
        setTemplateOptions((current) => (
          current.length === next.length && current.every((item, index) => item.id === next[index]?.id && item.name === next[index]?.name)
            ? current
            : next
        ));
      })
      .catch(() => {
        if (!cancelled) {
          setTemplateOptions([]);
          messageRef.current.error(tRef.current('workflowOrchestration.editor.templateLoadFailed', '作业模板加载失败'));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [contentMode]);

  const selectedTemplateId = contentMode === 'script'
    ? (typeof value.script_id === 'number' ? value.script_id : undefined)
    : contentMode === 'playbook' && typeof value.playbook_id === 'number'
      ? value.playbook_id
      : undefined;

  useEffect(() => {
    if (!selectedTemplateId || contentMode === 'temporary') {
      setTemplateParams([]);
      return undefined;
    }
    let cancelled = false;
    const load = contentMode === 'script'
      ? jobApiRef.current.getScriptDetail(selectedTemplateId)
      : jobApiRef.current.getPlaybookDetail(selectedTemplateId);
    load
      .then((detail) => {
        if (cancelled) return;
        setTemplateOptions((current) => current.some((item) => item.id === detail.id) ? current : [{ id: detail.id, name: detail.name }, ...current]);
        setTemplateParams((detail.params || []).flatMap((item) => {
          if (!item?.name) return [];
          const encrypted = 'is_encrypted' in item && Boolean(item.is_encrypted);
          const required = 'is_required' in item && Boolean(item.is_required);
          return [{
            name: item.name,
            description: item.description,
            default: encrypted ? undefined : item.default,
            is_encrypted: encrypted,
            is_required: required,
          }];
        }));
      })
      .catch(() => {
        if (!cancelled) {
          setTemplateParams([]);
          messageRef.current.error(tRef.current('workflowOrchestration.editor.templateLoadFailed', '作业模板加载失败'));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [contentMode, selectedTemplateId]);

  useEffect(() => {
    if (!targetRecords) return;
    mergeRecords(Object.values(targetRecords));
  }, [mergeRecords, targetRecords]);

  const targetValueLabels = useMemo(() => Object.fromEntries(targetIds.map((id) => {
    const target = targetRecords?.[id] || records[id];
    return [id, target?.name || fallbackTargetLabel(id, t)];
  })), [records, t, targetIds, targetRecords]);

  const setField = (key: string, next: unknown) => onChange({ ...value, [key]: next });
  const bindings = readJobExecutionParamBindings(value);
  const parameterReferences = references.filter(isJobExecutionParamReference);
  const saveBindings = (next: JobExecutionParamBinding[], nextScript?: string) => {
    if (next.length > MAX_JOB_EXECUTION_PARAMS) {
      const legacy = value.execution_params;
      const removingLast = next.length === bindings.length - 1 && next.every((binding, index) => binding === bindings[index]);
      if (typeof legacy === 'string' && removingLast) {
        setField('execution_params', legacy.trim().split(/\s+/).slice(0, -1).join(' '));
      } else {
        message.warning(t('workflowOrchestration.editor.reduceExecutionParams', '请先从末尾删除参数，保留最多 {max} 项后再编辑。', { max: MAX_JOB_EXECUTION_PARAMS }));
      }
      return;
    }
    const updated: Record<string, unknown> = { ...value, execution_param_bindings: next };
    delete updated.execution_params;
    if (nextScript !== undefined) {
      updated.script_type = lang;
      updated.script_content = nextScript;
    }
    onChange(updated);
  };

  const bindingFromReference = (expression: string): JobExecutionParamBinding | undefined => {
    const reference = references.find((item) => item.value === expression);
    if (!reference) {
      message.warning(t('workflowOrchestration.editor.unknownReferenceDrop', '无法识别拖入的上游字段'));
    } else if (!isJobExecutionParamExpression(reference.value)) {
      message.warning(t('workflowOrchestration.editor.unsupportedExecutionParamPath', '执行参数只接受用点分隔的字段路径'));
    } else if (!isJobExecutionParamReference(reference)) {
      message.warning(t('workflowOrchestration.editor.incompatibleExecutionParamReference', '执行参数只支持类型已声明的非敏感上游字段'));
    } else {
      return { kind: 'reference', expression };
    }
  };
  const canAddParam = () => {
    if (bindings.length < MAX_JOB_EXECUTION_PARAMS) return true;
    message.warning(t('workflowOrchestration.editor.executionParamsLimit', '最多添加 {max} 个执行参数', { max: MAX_JOB_EXECUTION_PARAMS }));
    return false;
  };
  const addReference = (expression: string) => {
    const binding = bindingFromReference(expression);
    if (binding && canAddParam()) saveBindings([...bindings, binding]);
  };
  const resolveScriptDrop = (expression: string) => {
    const binding = bindingFromReference(expression);
    if (!binding) return;
    const index = bindings.findIndex((item) => item.kind === 'reference' && item.expression === expression);
    if (index === -1 && !canAddParam()) return;
    const position = index === -1 ? bindings.length + 1 : index + 1;
    const token = scriptParamToken(lang, position);
    if (!token) {
      message.warning(t('workflowOrchestration.editor.batDropPositionLimit', 'Bat 只能自动插入前 9 个位置参数。可在执行参数区绑定，再在脚本中使用 SHIFT 读取。'));
      return;
    }
    return {
      text: token,
      onInsert: (next: Record<ScriptLang, string>) => {
        setDrafts(next);
        saveBindings(index === -1 ? [...bindings, binding] : bindings, next[lang]);
      },
    };
  };
  const canRemoveParam = (index: number) => index === bindings.length - 1 && SCRIPT_LANGS.every((script) => {
    const token = scriptParamToken(script, index + 1);
    return !token || drafts[script] === templates[script] || !drafts[script].includes(token);
  });

  const selectContentMode = (mode: ContentMode) => {
    if (mode === 'playbook' && nodeTargets) return;
    setContentMode(mode);
    if (mode === 'temporary') {
      const next = { ...value };
      delete next.script_id;
      delete next.playbook_id;
      delete next.execution_param_bindings;
      next.script_type = lang;
      next.script_content = drafts[lang] || templates[lang];
      onChange(next);
      return;
    }
    const next = withoutTemporaryScript(value);
    delete next.script_id;
    delete next.playbook_id;
    delete next.execution_param_bindings;
    onChange(next);
  };
  const selectTemplate = (id: number) => {
    const next = withoutTemporaryScript(value);
    delete next.script_id;
    delete next.playbook_id;
    delete next.execution_param_bindings;
    if (contentMode === 'playbook') next.playbook_id = id;
    else next.script_id = id;
    onChange(next);
  };
  const saveTemplateBindings = (nextBindings: JobExecutionParamBinding[]) => {
    const next = withoutTemporaryScript({ ...value, execution_param_bindings: nextBindings });
    if (nextBindings.length === 0) delete next.execution_param_bindings;
    onChange(next);
  };

  const targetSchema = schema?.properties?.targets || {
    type: 'array',
    title: t('workflowOrchestration.editor.targetHosts', '目标主机'),
    description: t('workflowOrchestration.editor.jobTargetsHint', '可从左侧拖入兼容字段或手动填写，也可从节点管理或作业平台选择主机；两个来源不能混选'),
    items: { type: 'string' },
  };
  const targetTooltip = t(
    'workflowOrchestration.editor.jobTargetsHint',
    String(targetSchema.description || '可从左侧拖入兼容字段或手动填写，也可从节点管理或作业平台选择主机；两个来源不能混选'),
  );

  const targetsEditor = <SchemaNodeField
    schema={targetSchema}
    value={value.targets}
    references={references}
    disabled={readOnly}
    valueLabels={targetValueLabels}
    onChange={(next) => setField('targets', next)}
  />;

  return <Form className="flex flex-col gap-5" layout="vertical">
    {onNodeTitleChange
      ? <WorkflowNodeTitleField value={nodeTitle || ''} disabled={readOnly} onChange={onNodeTitleChange} />
      : null}
    <Form.Item
      className="mb-0"
      label={t('workflowOrchestration.editor.targetHosts', String(targetSchema.title || '目标主机'))}
      required
      tooltip={targetTooltip}
    >
      {fieldActions.targets
        ? <div className="flex items-start gap-2"><div className="min-w-0 flex-1">{targetsEditor}</div><div className="shrink-0">{fieldActions.targets}</div></div>
        : targetsEditor}
    </Form.Item>
    <Form.Item className="mb-0" label={t('job.contentSource', '内容来源')} required>
      <Radio.Group
        disabled={readOnly}
        value={contentMode === 'temporary' ? 'temporary' : 'template'}
        onChange={(event) => {
          if (event.target.value !== 'temporary' && contentMode !== 'temporary') return;
          selectContentMode(event.target.value === 'temporary' ? 'temporary' : 'script');
        }}
      >
        <Radio.Button value="temporary">{t('workflowOrchestration.editor.temporaryScript', '临时输入')}</Radio.Button>
        <Radio.Button value="template">{t('workflowOrchestration.editor.jobTemplate', '作业模板')}</Radio.Button>
      </Radio.Group>
    </Form.Item>
    {contentMode === 'temporary' ? <>
    <Form.Item
      className="mb-0"
      label={t('workflowOrchestration.editor.scriptContent', '脚本内容')}
      tooltip={t('workflowOrchestration.editor.scriptReferenceDropHint', '将上游字段拖到脚本的表达式位置，可添加执行参数并插入取参表达式。请避开已有的引号。')}
      required
    >
      <div className="flex flex-col gap-1.5">
        <ScriptEditor
          readOnly={readOnly}
          activeLang={lang}
          value={drafts}
          textDrop={{ mimeType: WORKFLOW_REFERENCE_MIME, resolve: resolveScriptDrop }}
          onLangChange={(next) => onChange({ ...value, script_type: next, script_content: drafts[next] || templates[next] })}
          onChange={(next) => {
            setDrafts(next);
            onChange({ ...value, script_type: lang, script_content: next[lang] || '' });
          }}
        />
        <div className="self-start">
          <ReportContractGuideDrawer
            mode="structure"
            audience="job"
            triggerLabel={t('workflowOrchestration.editor.viewJobOutputContractGuide', '脚本输出说明')}
          />
        </div>
      </div>
    </Form.Item>
    <Form.Item
      className="mb-0"
      label={t('workflowOrchestration.editor.executionParams', '执行参数')}
      tooltip={t('workflowOrchestration.editor.executionParamsHint', '参数按顺序传给脚本。可手填或拖入上游字段。对象和数组按一项 JSON 文本传入，空字符串保留位置。')}
    >
      <ExecutionParamsField
        bindings={bindings}
        references={parameterReferences}
        lang={lang}
        disabled={readOnly}
        canRemove={canRemoveParam}
        onChange={saveBindings}
        onAddReference={addReference}
      />
    </Form.Item>
    </> : <>
    <Form.Item className="mb-0" label={t('workflowOrchestration.editor.jobTemplate', '作业模板')} required>
      <div className="flex flex-col gap-2">
        <Radio.Group
          disabled={readOnly}
          value={contentMode === 'playbook' ? 'playbook' : 'script'}
          onChange={(event) => selectContentMode(event.target.value === 'playbook' ? 'playbook' : 'script')}
        >
          <Radio value="script">{t('workflowOrchestration.editor.scriptLibrary', '脚本库')}</Radio>
          <Tooltip title={nodeTargets ? t('job.nodeManagerPlaybookNotSupported', '目标来源为节点管理的主机不支持执行 Playbook') : undefined}>
            <span>
              <Radio value="playbook" disabled={readOnly || nodeTargets}>{t('workflowOrchestration.editor.playbookTemplate', 'Playbook')}</Radio>
            </span>
          </Tooltip>
        </Radio.Group>
        {contentMode === 'playbook' && nodeTargets ? <Alert
          type="warning"
          showIcon
          message={t('job.nodeManagerPlaybookNotSupported', '目标来源为节点管理的主机不支持执行 Playbook')}
        /> : null}
        <Select<number>
          disabled={readOnly || (contentMode === 'playbook' && nodeTargets)}
          showSearch
          optionFilterProp="label"
          aria-label={contentMode === 'playbook'
            ? t('workflowOrchestration.editor.selectPlaybookTemplate', '选择 Playbook')
            : t('workflowOrchestration.editor.selectScriptTemplate', '选择脚本')}
          placeholder={contentMode === 'playbook'
            ? t('workflowOrchestration.editor.selectPlaybookTemplate', '选择 Playbook')
            : t('workflowOrchestration.editor.selectScriptTemplate', '选择脚本')}
          value={selectedTemplateId}
          options={templateOptions.map((item) => ({ value: item.id, label: item.name }))}
          onChange={(id) => { if (typeof id === 'number') selectTemplate(id); }}
        />
      </div>
    </Form.Item>
    <Form.Item
      className="mb-0"
      label={t('workflowOrchestration.editor.executionParams', '执行参数')}
      tooltip={t('workflowOrchestration.editor.templateParamsHint', '未修改的参数在执行时使用模板当前默认值，加密默认值不会写入流程。')}
    >
      <TemplateParamsField
        definitions={templateParams}
        bindings={bindings.filter((binding) => binding.is_modified !== false && !(binding.kind === 'literal' && binding.value === MASKED_TEMPLATE_DEFAULT))}
        references={parameterReferences}
        disabled={readOnly}
        onChange={saveTemplateBindings}
      />
    </Form.Item>
    </>}
    <Form.Item className="mb-0" label={t('workflowOrchestration.editor.timeoutSeconds', '超时（秒）')}>
      <ReferenceDropGuard>
        <InputNumber
          disabled={readOnly}
          className="w-full"
          min={30}
          max={3600}
          value={typeof value.timeout_seconds === 'number' ? value.timeout_seconds : undefined}
          onChange={(next) => setField('timeout_seconds', typeof next === 'number' ? next : undefined)}
        />
      </ReferenceDropGuard>
    </Form.Item>
  </Form>;
}
