'use client';

import { PlusOutlined } from '@ant-design/icons';
import { Alert, Button, Form, Input, InputNumber, Select } from 'antd';
import { useState } from 'react';

import { useTranslation } from '@/utils/i18n';
import {
  blankConditionRule,
  conditionConflictWarnings,
  conditionExitCoverageWarnings,
  conditionExitPreview,
  conditionExitWithFixedRelations,
  conditionSaveIssues,
  MISMATCH_EXIT_ID,
  nextConditionId,
  normalizeConditionConfiguration,
  persistConditionConfiguration,
  type ConditionConfiguration,
  type ConditionExit,
  type ConditionOperator,
  type ConditionRule,
  type ConditionRuleGroup,
} from '../lib/condition-dsl';
import type { DataReferenceOption } from '../lib/data-references';
import { WorkflowNodeTitleField } from './workflow-node-title-field';
import { WorkflowPermission } from './workflow-permission';

const CONDITION_OPERATOR_DEFAULTS: Record<ConditionOperator, string> = {
  EQ: '等于', NEQ: '不等于', GT: '大于', GTE: '大于等于', LT: '小于', LTE: '小于等于', CONTAINS: '包含',
  NOT_CONTAINS: '不包含', STARTS_WITH: '开头是', ENDS_WITH: '结尾是',
};

function conditionOperators(type: string | undefined, t: (id: string, defaultMessage?: string) => string) {
  const operators = Object.entries(CONDITION_OPERATOR_DEFAULTS).map(([value, label]) => ({ value: value as ConditionOperator, label: t(`workflowOrchestration.editor.operator.${value}`, label) }));
  if (type === 'integer' || type === 'number') return operators.filter((item) => ['EQ', 'NEQ', 'GT', 'GTE', 'LT', 'LTE'].includes(item.value));
  if (type === 'string') return operators.filter((item) => ['EQ', 'NEQ', 'CONTAINS', 'NOT_CONTAINS', 'STARTS_WITH', 'ENDS_WITH'].includes(item.value));
  if (type === 'array') return operators.filter((item) => ['EQ', 'NEQ', 'CONTAINS', 'NOT_CONTAINS'].includes(item.value));
  return operators.filter((item) => ['EQ', 'NEQ'].includes(item.value));
}

export function ConditionEditor({
  value,
  references,
  readOnly,
  nodeTitle,
  onChange,
  onNodeTitleChange,
}: {
  value: ConditionConfiguration;
  references: DataReferenceOption[];
  readOnly: boolean;
  nodeTitle: string;
  onChange: (value: ConditionConfiguration) => void;
  onNodeTitleChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  const exits = normalizeConditionConfiguration(value).exits.map(conditionExitWithFixedRelations);
  const [draggingId, setDraggingId] = useState<string>();
  const issues = conditionSaveIssues(value);
  const coverageWarnings = conditionExitCoverageWarnings(value);
  const conflictWarnings = conditionConflictWarnings(value);
  const commit = (nextExits: ConditionExit[]) => {
    onChange(persistConditionConfiguration(value, {
      presentation: 'grouped',
      exits: nextExits.map(conditionExitWithFixedRelations),
    }));
  };
  const replaceExit = (index: number, exit: ConditionExit) => {
    commit(exits.map((item, exitIndex) => exitIndex === index ? exit : item));
  };
  const moveExit = (index: number, target: number) => {
    if (target < 0 || target >= exits.length || target === index) return;
    const next = [...exits];
    const [item] = next.splice(index, 1);
    next.splice(target, 0, item);
    commit(next);
  };

  return <Form className="flex flex-col gap-5" layout="vertical">
    <WorkflowNodeTitleField value={nodeTitle} disabled={readOnly} onChange={onNodeTitleChange} />
    <Alert
      type="info"
      showIcon
      message={t('workflowOrchestration.editor.structuredConditionHint', '条件由结构化规则生成 Conductor SWITCH，不接受自由表达式')}
      description={t('workflowOrchestration.editor.conditionBooleanBranchHint', '每个出口按顺序首条命中。同一组里的规则全部满足，组与组之间满足任意一组即可。缺字段走「不匹配」。')}
    />
    <div className="flex flex-col gap-3">
      {exits.map((exit, index) => (
        <ExitCard
          key={exit.id}
          exit={exit}
          index={index}
          total={exits.length}
          readOnly={readOnly}
          references={references}
          dragging={draggingId === exit.id}
          onDragStart={() => setDraggingId(exit.id)}
          onDragEnd={() => setDraggingId(undefined)}
          onDrop={() => {
            if (!draggingId || draggingId === exit.id) return;
            moveExit(exits.findIndex((item) => item.id === draggingId), index);
            setDraggingId(undefined);
          }}
          onChange={(next) => replaceExit(index, next)}
          onMove={(target) => moveExit(index, target)}
          onDelete={() => commit(exits.filter((_, exitIndex) => exitIndex !== index))}
          onAddGroup={() => commit(exits.map((item, exitIndex) => exitIndex === index ? addGroup(item) : item))}
        />
      ))}
    </div>
    {!readOnly && exits.length < 10 ? <WorkflowPermission operation="Edit" className="block"><Button block icon={<PlusOutlined />} onClick={() => {
      const ids = exits.map((exit) => exit.id);
      commit([...exits, {
        id: nextConditionId('exit', ids),
        name: t('workflowOrchestration.editor.conditionExitDefaultName', '出口 {index}', { index: exits.length + 1 }),
        order: exits.length,
        groupsRelation: 'OR',
        groups: [{ id: nextConditionId('group', []), logic: 'AND', rules: [blankConditionRule()] }],
      }]);
    }}>{t('workflowOrchestration.editor.conditionAddExit', '添加出口')}</Button></WorkflowPermission> : null}
    <section className="rounded-lg border border-dashed border-[var(--color-border-2)] bg-[var(--color-fill-1)] p-3" aria-label={t('workflowOrchestration.editor.conditionMismatchTitle', '不匹配')}>
      <div className="text-sm font-medium text-[var(--color-text-1)]">{t('workflowOrchestration.editor.conditionMismatchTitle', '不匹配')}</div>
      <p className="mb-0 mt-1 text-xs leading-5 text-[var(--color-text-3)]">{t('workflowOrchestration.editor.conditionMismatchHint', '缺字段、类型不可比或命名出口都不成立时走此出口。运行时键仍是 false，不能删除。')}</p>
      <span className="sr-only">{MISMATCH_EXIT_ID}</span>
    </section>
    {conflictWarnings.length ? <Alert
      type="warning"
      showIcon
      message={<div className="flex flex-col gap-1">{conflictWarnings.map((name) => <div key={name}>{t('workflowOrchestration.editor.conditionExitConflict', '出口『{name}』里的规则互相矛盾，这组条件不会命中。', { name })}</div>)}</div>}
    /> : null}
    {coverageWarnings.length ? <Alert
      type="warning"
      showIcon
      message={<div className="flex flex-col gap-1">{coverageWarnings.map((warning, index) => <div key={`${warning.earlierName}-${warning.laterName}-${index}`}>{t('workflowOrchestration.editor.conditionExitCovered', '出口『{later}』已被前面的出口『{earlier}』覆盖，按首条命中不会走到它。可以调整出口顺序或修改规则，也可以保持现状保存。', { later: warning.laterName, earlier: warning.earlierName })}</div>)}</div>}
    /> : null}
    {issues.length ? <Alert type="error" showIcon message={t('workflowOrchestration.editor.conditionSaveBlocked', '当前条件还不能保存')} description={issues[0]} /> : null}
  </Form>;
}

function addGroup(exit: ConditionExit): ConditionExit {
  const ids = exit.groups.map((group) => group.id);
  return { ...exit, groups: [...exit.groups, { id: nextConditionId('group', ids), logic: 'AND', rules: [blankConditionRule()] }] };
}

function ExitCard({
  exit,
  index,
  total,
  readOnly,
  references,
  dragging,
  onDragStart,
  onDragEnd,
  onDrop,
  onChange,
  onMove,
  onDelete,
  onAddGroup,
}: {
  exit: ConditionExit;
  index: number;
  total: number;
  readOnly: boolean;
  references: DataReferenceOption[];
  dragging: boolean;
  onDragStart: () => void;
  onDragEnd: () => void;
  onDrop: () => void;
  onChange: (exit: ConditionExit) => void;
  onMove: (target: number) => void;
  onDelete: () => void;
  onAddGroup: () => void;
}) {
  const { t } = useTranslation();
  const preview = conditionExitPreview(exit, references);
  const showGroups = exit.groups.length > 1;
  const patchGroup = (groupIndex: number, group: ConditionRuleGroup) => {
    onChange({ ...exit, groups: exit.groups.map((item, indexInExit) => indexInExit === groupIndex ? group : item) });
  };
  return <section
    className={`rounded-lg border border-[var(--color-border-1)] p-3 ${dragging ? 'opacity-70' : ''}`}
    draggable={!readOnly}
    onDragStart={(event) => { event.dataTransfer.setData('text/plain', exit.id); event.dataTransfer.effectAllowed = 'move'; onDragStart(); }}
    onDragEnd={onDragEnd}
    onDragOver={(event) => event.preventDefault()}
    onDrop={(event) => { event.preventDefault(); onDrop(); }}
  >
    <div className="mb-3 flex items-center gap-2">
      <span className="cursor-grab text-xs text-[var(--color-text-3)]" aria-hidden="true">↕</span>
      <Input
        disabled={readOnly}
        aria-label={t('workflowOrchestration.editor.conditionExitName', '出口名称')}
        value={exit.name}
        status={exit.name.trim() ? undefined : 'error'}
        onChange={(event) => onChange({ ...exit, name: event.target.value })}
      />
      {!readOnly ? <WorkflowPermission operation="Edit"><Button size="small" disabled={index === 0} onClick={() => onMove(index - 1)}>{t('workflowOrchestration.editor.conditionMoveUp', '上移')}</Button></WorkflowPermission> : null}
      {!readOnly ? <WorkflowPermission operation="Edit"><Button size="small" disabled={index === total - 1} onClick={() => onMove(index + 1)}>{t('workflowOrchestration.editor.conditionMoveDown', '下移')}</Button></WorkflowPermission> : null}
      {!readOnly && total > 1 ? <WorkflowPermission operation="Edit"><Button size="small" danger onClick={onDelete}>{t('workflowOrchestration.editor.conditionDeleteExit', '删除出口')}</Button></WorkflowPermission> : null}
    </div>
    <div className="flex flex-col gap-3">
      {exit.groups.map((group, groupIndex) => <div key={group.id} className="flex flex-col gap-3">
        {groupIndex > 0 ? <div className="text-center text-xs font-medium text-[var(--color-text-3)]">{t('workflowOrchestration.editor.conditionGroupSeparator', '或')}</div> : null}
        <div className={showGroups ? 'rounded-md border border-[var(--color-border-2)] p-3' : ''}>
          {showGroups ? <div className="mb-2 flex items-center justify-between gap-2">
            <span className="text-xs text-[var(--color-text-3)]">{t('workflowOrchestration.editor.conditionGroupLabel', '规则组 {index}', { index: groupIndex + 1 })}</span>
            {!readOnly ? <WorkflowPermission operation="Edit"><Button size="small" danger onClick={() => onChange({ ...exit, groups: exit.groups.filter((_, itemIndex) => itemIndex !== groupIndex) })}>{t('workflowOrchestration.editor.conditionDeleteGroup', '删除规则组')}</Button></WorkflowPermission> : null}
          </div> : null}
          <div className="flex flex-col gap-3">
            {group.rules.map((rule, ruleIndex) => <RuleRow
              key={`${group.id}-${ruleIndex}`}
              rule={rule}
              readOnly={readOnly}
              references={references}
              canDelete={group.rules.length > 1}
              onChange={(next) => patchGroup(groupIndex, { ...group, rules: group.rules.map((item, itemIndex) => itemIndex === ruleIndex ? next : item) })}
              onDelete={() => patchGroup(groupIndex, { ...group, rules: group.rules.filter((_, itemIndex) => itemIndex !== ruleIndex) })}
            />)}
          </div>
          {!readOnly && group.rules.length < 10 ? <WorkflowPermission operation="Edit" className="mt-2 block"><Button block icon={<PlusOutlined />} onClick={() => patchGroup(groupIndex, { ...group, rules: [...group.rules, blankConditionRule()] })}>{t('workflowOrchestration.editor.addCondition', '添加条件')}</Button></WorkflowPermission> : null}
        </div>
      </div>)}
    </div>
    {!readOnly && exit.groups.length < 5 ? <WorkflowPermission operation="Edit" className="mt-3 block"><Button block onClick={onAddGroup}>{t('workflowOrchestration.editor.conditionAddGroup', '添加规则组')}</Button></WorkflowPermission> : null}
    <p
      className="mb-0 mt-3 min-w-0 truncate text-xs leading-5 text-[var(--color-text-2)]"
      aria-label={t('workflowOrchestration.editor.conditionPreview', '逻辑预览')}
      title={preview}
    >{preview}</p>
  </section>;
}

function RuleRow({
  rule,
  references,
  readOnly,
  canDelete,
  onChange,
  onDelete,
}: {
  rule: ConditionRule;
  references: DataReferenceOption[];
  readOnly: boolean;
  canDelete: boolean;
  onChange: (rule: ConditionRule) => void;
  onDelete: () => void;
}) {
  const { t } = useTranslation();
  const leftReference = references.find((item) => item.value === rule.left);
  const operators = conditionOperators(leftReference?.type, t);
  const compatibleRightReferences = references.filter((item) => item.type === leftReference?.type || (leftReference?.type === 'number' && item.type === 'integer'));
  const rightEmpty = rule.right === '' || rule.right === null || rule.right === undefined;
  return <section className="rounded-lg border border-[var(--color-border-1)] p-3">
    <Select showSearch optionFilterProp="label" disabled={readOnly} className="w-full" status={rule.left ? undefined : 'error'} placeholder={t('workflowOrchestration.editor.selectLeftField', '选择左值字段')} value={rule.left || undefined} options={references.map((item) => ({ value: item.value, label: item.label }))} onChange={(left) => {
      const nextType = references.find((item) => item.value === left)?.type;
      const nextOperator = conditionOperators(nextType, t).some((item) => item.value === rule.operator) ? rule.operator : 'EQ';
      onChange({ ...rule, left, operator: nextOperator, right: '' });
    }} />
    <div className="mt-2 grid grid-cols-2 gap-2">
      <Select disabled={readOnly} value={rule.operator} options={operators} onChange={(operator) => onChange({ ...rule, operator })} />
      <Select disabled={readOnly} value={rule.rightKind} options={[{ value: 'literal', label: t('workflowOrchestration.editor.literal', '固定值') }, { value: 'reference', label: t('workflowOrchestration.editor.fieldReference', '字段引用') }]} onChange={(rightKind) => onChange({ ...rule, rightKind, right: '' })} />
    </div>
    <div className="mt-2">{rule.rightKind === 'reference'
      ? <Select showSearch optionFilterProp="label" disabled={readOnly} className="w-full" status={rightEmpty ? 'error' : undefined} placeholder={t('workflowOrchestration.editor.selectRightField', '选择同类型右值字段')} value={String(rule.right || '') || undefined} options={compatibleRightReferences.map((item) => ({ value: item.value, label: item.label }))} onChange={(right) => onChange({ ...rule, right })} />
      : leftReference?.type === 'number' || leftReference?.type === 'integer'
        ? <InputNumber disabled={readOnly} className="w-full" status={rightEmpty ? 'error' : undefined} placeholder={t('workflowOrchestration.editor.enterNumber', '输入数值')} value={typeof rule.right === 'number' ? rule.right : null} onChange={(right) => onChange({ ...rule, right })} />
        : leftReference?.type === 'boolean'
          ? <Select disabled={readOnly} className="w-full" status={rightEmpty ? 'error' : undefined} value={typeof rule.right === 'boolean' ? rule.right : undefined} options={[{ value: true, label: t('common.yes', '是') }, { value: false, label: t('common.no', '否') }]} onChange={(right) => onChange({ ...rule, right })} />
          : <Input disabled={readOnly} status={rightEmpty ? 'error' : undefined} placeholder={t('workflowOrchestration.editor.enterLiteral', '输入固定值')} value={String(rule.right ?? '')} onChange={(event) => onChange({ ...rule, right: event.target.value })} />}</div>
    {!readOnly && canDelete ? <WorkflowPermission operation="Edit"><Button className="mt-2 px-0!" type="link" danger size="small" onClick={onDelete}>{t('workflowOrchestration.editor.deleteCondition', '删除条件')}</Button></WorkflowPermission> : null}
  </section>;
}
