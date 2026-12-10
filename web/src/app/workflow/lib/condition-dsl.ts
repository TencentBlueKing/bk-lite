import type { ConductorDefinition, ConductorTask } from './types';

export type ConditionLogic = 'ALL' | 'ANY';
export type ConditionGroupLogic = 'AND' | 'OR';
export type ConditionOperator = 'EQ' | 'NEQ' | 'GT' | 'GTE' | 'LT' | 'LTE' | 'CONTAINS' | 'NOT_CONTAINS' | 'STARTS_WITH' | 'ENDS_WITH';
export type ConditionPresentation = 'simple' | 'grouped';

/** 不匹配兜底的运行时键。文案可以改，这个键不能改。 */
export const MISMATCH_EXIT_ID = 'false';
export const CONDITION_GROUP_LIMIT = 5;
export const CONDITION_RULE_LIMIT = 10;
export const CONDITION_EXIT_LIMIT = 10;
export const CONDITION_RULE_TOTAL_LIMIT = 50;

export interface ConditionRule {
  left: string;
  operator: ConditionOperator;
  rightKind: 'literal' | 'reference';
  right: unknown;
}

export interface ConditionRuleGroup {
  id: string;
  logic: ConditionGroupLogic;
  rules: ConditionRule[];
}

export interface ConditionExit {
  id: string;
  name: string;
  order: number;
  /** 整出口共用一档，不按相邻组各自配置。 */
  groupsRelation: ConditionGroupLogic;
  groups: ConditionRuleGroup[];
}

export interface ConditionConfiguration {
  /** 旧单层布尔。没有 exits 时 ALL/ANY 只对应一个规则组。 */
  logic?: ConditionLogic;
  rules?: ConditionRule[];
  exits?: ConditionExit[];
  /** 只影响侧栏折叠，不参与表达式。 */
  presentation?: ConditionPresentation;
  /** 显式关掉兜底时保存失败。缺省始终保留不匹配。 */
  fallback?: false;
}

export interface NormalizedCondition {
  exits: ConditionExit[];
  mismatchId: typeof MISMATCH_EXIT_ID;
  legacyBoolean: boolean;
  presentation: ConditionPresentation;
}

const EXIT_ID_PATTERN = /^[A-Za-z_][A-Za-z0-9_]*$/;
const REFERENCE_PATTERN = /^\$\{[^{}]+}$/;

const OPERATOR_EXPRESSION: Record<ConditionOperator, (index: number) => string> = {
  EQ: (index) => `$.left_${index} == $.right_${index}`,
  NEQ: (index) => `$.left_${index} != $.right_${index}`,
  GT: (index) => `$.left_${index} > $.right_${index}`,
  GTE: (index) => `$.left_${index} >= $.right_${index}`,
  LT: (index) => `$.left_${index} < $.right_${index}`,
  LTE: (index) => `$.left_${index} <= $.right_${index}`,
  CONTAINS: (index) => `$.left_${index}.indexOf($.right_${index}) >= 0`,
  NOT_CONTAINS: (index) => `$.left_${index}.indexOf($.right_${index}) < 0`,
  STARTS_WITH: (index) => `$.left_${index}.indexOf($.right_${index}) == 0`,
  ENDS_WITH: (index) => `$.left_${index}.slice($.left_${index}.length - $.right_${index}.length) == $.right_${index}`,
};

/** 只给新的多出口条件组用。旧 ALL/ANY 仍走原比较，避免缺字段时从「满足」变成「不匹配」。 */
function operatorExpression(operator: ConditionOperator, index: number, guardMissing: boolean): string {
  const comparison = OPERATOR_EXPRESSION[operator](index);
  if (!guardMissing) return comparison;
  return `($.left_${index} != null && $.right_${index} != null && ${comparison})`;
}

const PREVIEW_OPERATOR: Record<ConditionOperator, string> = {
  EQ: '==', NEQ: '!=', GT: '>', GTE: '>=', LT: '<', LTE: '<=',
  CONTAINS: '包含', NOT_CONTAINS: '不包含', STARTS_WITH: '开头是', ENDS_WITH: '结尾是',
};

export function isLegacyBooleanCondition(config: ConditionConfiguration | undefined): boolean {
  return Boolean(config && !config.exits && (config.logic === 'ALL' || config.logic === 'ANY') && Array.isArray(config.rules));
}

export function nextConditionId(prefix: string, used: Iterable<string>): string {
  const taken = new Set(used);
  let index = 1;
  while (taken.has(`${prefix}_${index}`)) index += 1;
  return `${prefix}_${index}`;
}

export function blankConditionRule(): ConditionRule {
  return { left: '${system.execution_id}', operator: 'EQ', rightKind: 'literal', right: '' };
}

function copyRule(rule: ConditionRule): ConditionRule {
  return { left: rule.left, operator: rule.operator, rightKind: rule.rightKind, right: rule.right };
}

function sanitizeGroup(group: Partial<ConditionRuleGroup> | undefined, index: number): ConditionRuleGroup {
  const rules = Array.isArray(group?.rules) ? group.rules.map(copyRule) : [];
  return {
    id: typeof group?.id === 'string' && group.id ? group.id : `group_${index + 1}`,
    logic: group?.logic === 'OR' ? 'OR' : 'AND',
    rules,
  };
}

function sanitizeExit(exit: Partial<ConditionExit> | undefined, index: number): ConditionExit {
  const groups = Array.isArray(exit?.groups) && exit.groups.length
    ? exit.groups.map((group, groupIndex) => sanitizeGroup(group, groupIndex))
    : [sanitizeGroup(undefined, 0)];
  const id = typeof exit?.id === 'string' && EXIT_ID_PATTERN.test(exit.id) && exit.id !== MISMATCH_EXIT_ID
    ? exit.id
    : `exit_${index + 1}`;
  return {
    id,
    name: typeof exit?.name === 'string' ? exit.name : '',
    order: typeof exit?.order === 'number' ? exit.order : index,
    groupsRelation: exit?.groupsRelation === 'OR' ? 'OR' : 'AND',
    groups,
  };
}

export function normalizeConditionConfiguration(config: ConditionConfiguration | undefined): NormalizedCondition {
  const presentation = config?.presentation === 'grouped' || config?.presentation === 'simple'
    ? config.presentation
    : isLegacyBooleanCondition(config) ? 'simple' : 'grouped';
  if (Array.isArray(config?.exits)) {
    const exits = [...config.exits]
      .map((exit, index) => sanitizeExit(exit, index))
      .sort((left, right) => left.order - right.order || left.id.localeCompare(right.id));
    return { exits, mismatchId: MISMATCH_EXIT_ID, legacyBoolean: false, presentation };
  }
  const legacy = isLegacyBooleanCondition(config);
  const rules = (config?.rules || []).map(copyRule);
  return {
    legacyBoolean: legacy,
    presentation,
    mismatchId: MISMATCH_EXIT_ID,
    exits: [{
      id: 'true',
      name: '满足',
      order: 0,
      groupsRelation: 'AND',
      groups: [{
        id: 'group_1',
        logic: config?.logic === 'ANY' ? 'OR' : 'AND',
        rules,
      }],
    }],
  };
}

/** 简单模式只改折叠标记。组、规则和组间关系原样保留。 */
export function presentCondition(config: ConditionConfiguration, presentation: ConditionPresentation): ConditionConfiguration {
  return { ...config, presentation };
}

/** 组内规则全部满足，组与组之间满足任意一组。历史 OR 组拆成单规则组，语义不变。 */
export function conditionExitWithFixedRelations(exit: ConditionExit): ConditionExit {
  const groups = exit.groups.flatMap((group) => {
    if (group.logic !== 'OR') return [{ ...group, logic: 'AND' as const }];
    return group.rules.map((rule, ruleIndex) => ({
      id: group.rules.length === 1 ? group.id : `${group.id}_${ruleIndex + 1}`,
      logic: 'AND' as const,
      rules: [copyRule(rule)],
    }));
  });
  const nextGroups = groups.length
    ? groups
    : [{ id: 'group_1', logic: 'AND' as const, rules: [blankConditionRule()] }];
  return {
    ...exit,
    groupsRelation: nextGroups.length > 1 ? 'OR' : 'AND',
    groups: nextGroups,
  };
}

export function createInitialCondition(): ConditionConfiguration {
  return {
    presentation: 'grouped',
    exits: [{
      id: 'exit_1',
      name: '出口 1',
      order: 0,
      groupsRelation: 'AND',
      groups: [{ id: 'group_1', logic: 'AND', rules: [blankConditionRule()] }],
    }],
  };
}

/**
 * 旧的 logic+rules 在仍然是「一个 true 出口、一个规则组」时写回原形状，
 * 避免打开后保存把 ALL/ANY 拆成多组。
 */
export function persistConditionConfiguration(previous: ConditionConfiguration, draft: ConditionConfiguration): ConditionConfiguration {
  const sequenced = Array.isArray(draft.exits)
    ? { ...draft, exits: draft.exits.map((exit, index) => ({ ...exit, order: index })) }
    : draft;
  const normalized = normalizeConditionConfiguration(sequenced);
  const [exit] = normalized.exits;
  const stillLegacy = isLegacyBooleanCondition(previous)
    && normalized.exits.length === 1
    && exit?.id === 'true'
    && exit.groups.length === 1
    && exit.name.trim() === '满足';
  if (stillLegacy) {
    const group = exit.groups[0];
    return {
      logic: group.logic === 'OR' ? 'ANY' : 'ALL',
      rules: group.rules.map(copyRule),
      ...(draft.presentation === 'grouped' ? { presentation: 'grouped' as const } : {}),
    };
  }
  return {
    presentation: draft.presentation ?? normalized.presentation,
    exits: normalized.exits.map((item, index) => ({
      ...item,
      order: index,
      groups: item.groups.map((group) => ({ ...group, rules: group.rules.map(copyRule) })),
    })),
  };
}

function ruleIsEmpty(rule: ConditionRule, allowEmptyLiteral: boolean): boolean {
  if (!rule.left.trim()) return true;
  if (rule.right === null || rule.right === undefined) return true;
  return rule.right === '' && !(allowEmptyLiteral && rule.rightKind === 'literal');
}

export function conditionSaveIssues(config: ConditionConfiguration | undefined): string[] {
  if (config?.fallback === false) return ['必须保留「不匹配」兜底'];
  const normalized = normalizeConditionConfiguration(config);
  const allowEmptyLiteral = normalized.legacyBoolean;
  const issues: string[] = [];
  if (!normalized.exits.length) issues.push('至少需要一个命名出口');
  if (normalized.exits.length > CONDITION_EXIT_LIMIT) issues.push(`命名出口最多 ${CONDITION_EXIT_LIMIT} 个`);
  const names = normalized.exits.map((exit) => exit.name.trim());
  if (names.some((name) => !name)) issues.push('出口名称不能为空');
  if (new Set(names).size !== names.length) issues.push('出口名称不能重复');
  const ids = normalized.exits.map((exit) => exit.id);
  if (ids.some((id) => !EXIT_ID_PATTERN.test(id) || id === MISMATCH_EXIT_ID)) issues.push('出口标识非法');
  if (new Set(ids).size !== ids.length) issues.push('出口标识不能重复');
  let total = 0;
  for (const exit of normalized.exits) {
    const label = exit.name.trim() || exit.id;
    if (!exit.groups.length) issues.push(`出口「${label}」至少需要一个规则组`);
    if (exit.groups.length > CONDITION_GROUP_LIMIT) issues.push(`出口「${label}」最多 ${CONDITION_GROUP_LIMIT} 个规则组`);
    for (const group of exit.groups) {
      if (!group.rules.length) issues.push(`出口「${label}」存在空规则组`);
      if (group.rules.length > CONDITION_RULE_LIMIT) issues.push(`每个规则组最多 ${CONDITION_RULE_LIMIT} 条规则`);
      total += group.rules.length;
      if (group.rules.some((rule) => ruleIsEmpty(rule, allowEmptyLiteral))) issues.push('规则的左值和右值都不能为空');
    }
  }
  if (total > CONDITION_RULE_TOTAL_LIMIT) issues.push(`条件规则合计不能超过 ${CONDITION_RULE_TOTAL_LIMIT} 条`);
  return [...new Set(issues)];
}

export interface ConditionCoverageWarning {
  earlierName: string;
  laterName: string;
}

function coverageKey(rule: ConditionRule): string {
  return JSON.stringify([rule.left, rule.operator, rule.rightKind, rule.right]);
}

function numericCovers(earlierOp: ConditionOperator, earlierValue: number, laterOp: ConditionOperator, laterValue: number): boolean {
  const point = (value: number) => {
    if (earlierOp === 'EQ') return value === earlierValue;
    if (earlierOp === 'NEQ') return value !== earlierValue;
    if (earlierOp === 'GT') return value > earlierValue;
    if (earlierOp === 'GTE') return value >= earlierValue;
    if (earlierOp === 'LT') return value < earlierValue;
    if (earlierOp === 'LTE') return value <= earlierValue;
    return false;
  };
  if (laterOp === 'EQ') return point(laterValue);
  if (laterOp === 'GT') {
    if (earlierOp === 'NEQ') return earlierValue <= laterValue;
    if (earlierOp === 'GT' || earlierOp === 'GTE') return earlierValue <= laterValue;
    return false;
  }
  if (laterOp === 'GTE') {
    if (earlierOp === 'NEQ' || earlierOp === 'GT') return earlierValue < laterValue;
    if (earlierOp === 'GTE') return earlierValue <= laterValue;
    return false;
  }
  if (laterOp === 'LT') {
    if (earlierOp === 'NEQ') return earlierValue >= laterValue;
    if (earlierOp === 'LT' || earlierOp === 'LTE') return earlierValue >= laterValue;
    return false;
  }
  if (laterOp === 'LTE') {
    if (earlierOp === 'NEQ' || earlierOp === 'LT') return earlierValue > laterValue;
    if (earlierOp === 'LTE') return earlierValue >= laterValue;
    return false;
  }
  if (laterOp === 'NEQ') return earlierOp === 'NEQ' && earlierValue === laterValue;
  return false;
}

function stringCovers(earlierOp: ConditionOperator, earlierValue: string, laterOp: ConditionOperator, laterValue: string): boolean {
  if (laterOp === 'EQ') {
    if (earlierOp === 'EQ') return earlierValue === laterValue;
    if (earlierOp === 'NEQ') return earlierValue !== laterValue;
    if (earlierOp === 'CONTAINS') return laterValue.includes(earlierValue);
    if (earlierOp === 'STARTS_WITH') return laterValue.startsWith(earlierValue);
    if (earlierOp === 'ENDS_WITH') return laterValue.endsWith(earlierValue);
    return false;
  }
  if (laterOp === 'CONTAINS' && earlierOp === 'CONTAINS') return laterValue.includes(earlierValue);
  if (laterOp === 'STARTS_WITH' && earlierOp === 'STARTS_WITH') return laterValue.startsWith(earlierValue);
  if (laterOp === 'ENDS_WITH' && earlierOp === 'ENDS_WITH') return laterValue.endsWith(earlierValue);
  if (laterOp === 'NEQ') return earlierOp === 'NEQ' && earlierValue === laterValue;
  return false;
}

function booleanCovers(earlierOp: ConditionOperator, earlierValue: boolean, laterOp: ConditionOperator, laterValue: boolean): boolean {
  if (laterOp === 'EQ' && earlierOp === 'NEQ') return earlierValue !== laterValue;
  if (laterOp === 'EQ' && earlierOp === 'EQ') return earlierValue === laterValue;
  if (laterOp === 'NEQ' && earlierOp === 'NEQ') return earlierValue === laterValue;
  return false;
}

function ruleCovers(earlier: ConditionRule, later: ConditionRule): boolean {
  if (earlier.left !== later.left || earlier.rightKind !== 'literal' || later.rightKind !== 'literal') return false;
  if (typeof earlier.right === 'number' && typeof later.right === 'number' && Number.isFinite(earlier.right) && Number.isFinite(later.right)) {
    return numericCovers(earlier.operator, earlier.right, later.operator, later.right);
  }
  if (typeof earlier.right === 'string' && typeof later.right === 'string') {
    return stringCovers(earlier.operator, earlier.right, later.operator, later.right);
  }
  if (typeof earlier.right === 'boolean' && typeof later.right === 'boolean') {
    return booleanCovers(earlier.operator, earlier.right, later.operator, later.right);
  }
  return false;
}

function rulesEqual(left: ConditionRule[], right: ConditionRule[]): boolean {
  if (left.length !== right.length) return false;
  const later = right.map(coverageKey);
  return left.every((rule) => {
    const index = later.indexOf(coverageKey(rule));
    if (index < 0) return false;
    later.splice(index, 1);
    return true;
  });
}

function exitsStructurallyEqual(earlier: ConditionExit, later: ConditionExit): boolean {
  if (earlier.groups.length !== later.groups.length) return false;
  if (earlier.groups.length !== 1 && earlier.groupsRelation !== later.groupsRelation) return false;
  return earlier.groups.every((group, index) => {
    const other = later.groups[index];
    return group.logic === other.logic && rulesEqual(group.rules, other.rules);
  });
}

function andExitCovers(earlier: ConditionExit, later: ConditionExit): boolean {
  if (earlier.groups.length !== 1 || later.groups.length !== 1) return false;
  const earlierGroup = earlier.groups[0];
  const laterGroup = later.groups[0];
  if (earlierGroup.logic !== 'AND' || laterGroup.logic !== 'AND') return false;
  if (!earlierGroup.rules.length || earlierGroup.rules.length > laterGroup.rules.length) return false;
  const unused = [...laterGroup.rules];
  return earlierGroup.rules.every((rule) => {
    const index = unused.findIndex((candidate) => ruleCovers(rule, candidate));
    if (index < 0) return false;
    unused.splice(index, 1);
    return true;
  });
}

function singleRuleExit(exit: ConditionExit, rule: ConditionRule): ConditionExit {
  return {
    ...exit,
    groupsRelation: 'AND',
    groups: [{ id: `${exit.id}_coverage`, logic: 'AND', rules: [rule] }],
  };
}

function singleGroupExit(exit: ConditionExit, group: ConditionRuleGroup): ConditionExit {
  return {
    ...exit,
    groupsRelation: 'AND',
    groups: [{ ...group, logic: 'AND' }],
  };
}

function orExitCovers(earlier: ConditionExit, later: ConditionExit): boolean {
  const [group] = earlier.groups;
  if (earlier.groupsRelation !== 'AND' || earlier.groups.length !== 1 || group?.logic !== 'OR') return false;
  return group.rules.some((rule) => {
    const candidate = singleRuleExit(earlier, rule);
    return exitsStructurallyEqual(candidate, later) || andExitCovers(candidate, later);
  });
}

/** 组间 OR 时，后出口的每一组都被前出口某一组覆盖，后出口就不会被选中。 */
function orOfGroupsCovers(earlier: ConditionExit, later: ConditionExit): boolean {
  if (earlier.groupsRelation !== 'OR' || earlier.groups.length < 2) return false;
  const laterGroups = later.groupsRelation === 'OR' && later.groups.length > 1 ? later.groups : [later.groups[0]].filter(Boolean);
  return laterGroups.every((laterGroup) => earlier.groups.some((earlierGroup) => {
    const left = singleGroupExit(earlier, earlierGroup);
    const right = singleGroupExit(later, laterGroup);
    return exitsStructurallyEqual(left, right) || andExitCovers(left, right);
  }));
}

function exitCovers(earlier: ConditionExit, later: ConditionExit): boolean {
  return exitsStructurallyEqual(earlier, later) || andExitCovers(earlier, later) || orExitCovers(earlier, later) || orOfGroupsCovers(earlier, later);
}

function numericIntervalEmpty(rules: Array<ConditionRule & { right: number }>): boolean {
  let lower = Number.NEGATIVE_INFINITY;
  let upper = Number.POSITIVE_INFINITY;
  let lowerInclusive = true;
  let upperInclusive = true;
  let hasLower = false;
  let hasUpper = false;
  for (const rule of rules) {
    if (rule.operator === 'GT' || rule.operator === 'GTE') {
      const inclusive = rule.operator === 'GTE';
      if (!hasLower || rule.right > lower || (rule.right === lower && lowerInclusive && !inclusive)) {
        lower = rule.right;
        lowerInclusive = inclusive;
        hasLower = true;
      }
    }
    if (rule.operator === 'LT' || rule.operator === 'LTE') {
      const inclusive = rule.operator === 'LTE';
      if (!hasUpper || rule.right < upper || (rule.right === upper && upperInclusive && !inclusive)) {
        upper = rule.right;
        upperInclusive = inclusive;
        hasUpper = true;
      }
    }
  }
  if (!hasLower || !hasUpper) return false;
  if (lower > upper) return true;
  return lower === upper && (!lowerInclusive || !upperInclusive);
}

function ruleSatisfies(rule: ConditionRule, value: number): boolean {
  if (typeof rule.right !== 'number') return true;
  if (rule.operator === 'EQ') return value === rule.right;
  if (rule.operator === 'GT') return value > rule.right;
  if (rule.operator === 'GTE') return value >= rule.right;
  if (rule.operator === 'LT') return value < rule.right;
  if (rule.operator === 'LTE') return value <= rule.right;
  return true;
}

function andGroupContradicts(rules: ConditionRule[]): boolean {
  const grouped = new Map<string, ConditionRule[]>();
  for (const rule of rules) {
    if (rule.rightKind !== 'literal' || rule.right === '' || rule.right === null || rule.right === undefined) continue;
    grouped.set(rule.left, [...(grouped.get(rule.left) || []), rule]);
  }
  for (const bucket of grouped.values()) {
    const equals = bucket.filter((rule) => rule.operator === 'EQ');
    if (new Set(equals.map((rule) => JSON.stringify(rule.right))).size > 1) return true;
    if (equals.some((rule) => bucket.some((other) => other.operator === 'NEQ' && other.right === rule.right))) return true;
    const numbers = bucket.filter((rule): rule is ConditionRule & { right: number } => (
      typeof rule.right === 'number' && ['EQ', 'GT', 'GTE', 'LT', 'LTE'].includes(rule.operator)
    ));
    if (numericIntervalEmpty(numbers)) return true;
    const equalRight = equals[0]?.right;
    if (equals.length === 1 && typeof equalRight === 'number' && numbers.some((rule) => !ruleSatisfies(rule, equalRight))) return true;
  }
  return false;
}

function exitContradicts(exit: ConditionExit): boolean {
  if (exit.groups.some((group) => group.logic === 'AND' && andGroupContradicts(group.rules))) return true;
  if (exit.groupsRelation !== 'AND') return false;
  const rules = exit.groups.filter((group) => group.logic === 'AND').flatMap((group) => group.rules);
  return andGroupContradicts(rules);
}

/** 同一 AND 组合里明显不可能同时成立的规则。只提示，不挡住保存。 */
export function conditionConflictWarnings(config: ConditionConfiguration | undefined): string[] {
  const names: string[] = [];
  for (const exit of normalizeConditionConfiguration(config).exits) {
    if (exitContradicts(exit)) names.push(exit.name.trim() || exit.id);
  }
  return [...new Set(names)];
}

/** 只提示，不进入保存失败。旧的单个 true 出口没有可比较的后出口。 */
export function conditionExitCoverageWarnings(config: ConditionConfiguration | undefined): ConditionCoverageWarning[] {
  const exits = normalizeConditionConfiguration(config).exits.map(conditionExitWithFixedRelations);
  if (exits.length < 2) return [];
  const warnings: ConditionCoverageWarning[] = [];
  for (let laterIndex = 1; laterIndex < exits.length; laterIndex += 1) {
    for (let earlierIndex = 0; earlierIndex < laterIndex; earlierIndex += 1) {
      if (!exitCovers(exits[earlierIndex], exits[laterIndex])) continue;
      warnings.push({
        earlierName: exits[earlierIndex].name.trim(),
        laterName: exits[laterIndex].name.trim(),
      });
    }
  }
  return warnings;
}

function previewFieldLabel(value: string, references?: ReadonlyArray<{ value: string; label: string }>): string {
  const label = references?.find((item) => item.value === value)?.label.trim();
  return label || value;
}

function formatPreviewValue(rule: ConditionRule, references?: ReadonlyArray<{ value: string; label: string }>): string {
  if (rule.rightKind === 'reference') {
    const raw = typeof rule.right === 'string' ? rule.right.trim() : '';
    return raw ? previewFieldLabel(raw, references) : '空';
  }
  if (typeof rule.right === 'string') return rule.right || '空';
  if (typeof rule.right === 'boolean') return rule.right ? 'true' : 'false';
  if (rule.right === null || rule.right === undefined) return '空';
  return String(rule.right);
}

/** 可读预览。组括号和组间关系与生成表达式一致。左值和字段引用右值用字段下拉的显示名。 */
export function conditionExitPreview(
  exit: ConditionExit,
  references?: ReadonlyArray<{ value: string; label: string }>,
): string {
  return exit.groups.map((group, index) => {
    const rules = group.rules.map((rule) => `${previewFieldLabel(rule.left, references)} ${PREVIEW_OPERATOR[rule.operator]} ${formatPreviewValue(rule, references)}`).join(` ${group.logic} `);
    return `(组${index + 1}: ${rules})`;
  }).join(` ${exit.groupsRelation} `);
}

interface CompiledGroup {
  text: string;
  nextIndex: number;
}

function compileGroup(group: ConditionRuleGroup, startIndex: number, guardMissing: boolean): CompiledGroup {
  const separator = group.logic === 'AND' ? ' && ' : ' || ';
  const parts = group.rules.map((rule, offset) => operatorExpression(rule.operator, startIndex + offset, guardMissing));
  return { text: `(${parts.join(separator)})`, nextIndex: startIndex + group.rules.length };
}

function compileExitExpression(exit: ConditionExit, startIndex: number, guardMissing: boolean): CompiledGroup {
  let index = startIndex;
  const groups: string[] = [];
  for (const group of exit.groups) {
    const compiled = compileGroup(group, index, guardMissing);
    groups.push(compiled.text);
    index = compiled.nextIndex;
  }
  if (groups.length === 1) return { text: groups[0], nextIndex: index };
  const separator = exit.groupsRelation === 'AND' ? ' && ' : ' || ';
  return { text: `(${groups.join(separator)})`, nextIndex: index };
}

/** 单出口 true + 单组时，表达式与旧 ALL/ANY 逐字相同。 */
export function usesLegacyConditionExpression(config: ConditionConfiguration | undefined): boolean {
  const normalized = normalizeConditionConfiguration(config);
  const [exit] = normalized.exits;
  return Boolean(
    normalized.exits.length === 1
    && exit?.id === 'true'
    && exit.groups.length === 1
    && exit.groups[0].rules.length >= 1
    && exit.groups[0].rules.length <= CONDITION_RULE_LIMIT,
  );
}

function assertStructuredRules(exits: ConditionExit[]) {
  const rules = exits.flatMap((exit) => exit.groups.flatMap((group) => group.rules));
  if (!rules.length || rules.length > CONDITION_RULE_TOTAL_LIMIT) throw new Error('条件规则必须为 1 到 50 条');
  if (exits.some((exit) => !exit.groups.length || exit.groups.length > CONDITION_GROUP_LIMIT)) {
    throw new Error(`每个出口的规则组必须为 1 到 ${CONDITION_GROUP_LIMIT} 个`);
  }
  if (exits.some((exit) => exit.groups.some((group) => !group.rules.length || group.rules.length > CONDITION_RULE_LIMIT))) {
    throw new Error('条件规则必须为 1 到 10 条');
  }
  if (rules.some((rule) => {
    const rightReference = String(rule.right ?? '').trim();
    return !REFERENCE_PATTERN.test(rule.left)
      || (rule.rightKind === 'reference' && Boolean(rightReference) && !REFERENCE_PATTERN.test(rightReference));
  })) {
    throw new Error('条件只能使用结构化数据引用');
  }
}

function compileExpression(config: ConditionConfiguration): { expression: string; inputParameters: Record<string, unknown>; legacy: boolean } {
  const normalized = normalizeConditionConfiguration(config);
  assertStructuredRules(normalized.exits);
  const legacy = usesLegacyConditionExpression(config);
  const guardMissing = !legacy;
  let index = 0;
  const inputParameters: Record<string, unknown> = {};
  const exitTexts: string[] = [];
  for (const exit of normalized.exits) {
    const compiled = compileExitExpression(exit, index, guardMissing);
    let cursor = index;
    for (const group of exit.groups) {
      for (const rule of group.rules) {
        inputParameters[`left_${cursor}`] = rule.left;
        inputParameters[`right_${cursor}`] = rule.right;
        cursor += 1;
      }
    }
    exitTexts.push(compiled.text);
    index = compiled.nextIndex;
  }
  if (legacy) {
    return { expression: `${exitTexts[0]} ? 'true' : 'false'`, inputParameters, legacy: true };
  }
  // 三元从外往内求值，所以从最后一条出口往外包，第一出口才是首条命中。
  let expression = "'false'";
  for (let exitIndex = normalized.exits.length - 1; exitIndex >= 0; exitIndex -= 1) {
    expression = `${exitTexts[exitIndex]} ? '${normalized.exits[exitIndex].id}' : ${expression}`;
  }
  return { expression, inputParameters, legacy: false };
}

function updateTasks(tasks: ConductorTask[], reference: string, config: ConditionConfiguration): [ConductorTask[], boolean] {
  let found = false;
  const visit = (items: ConductorTask[]): ConductorTask[] => items.map((task) => {
    if (task.taskReferenceName === reference) {
      if (task.type !== 'SWITCH') throw new Error('选中的节点不是条件分支');
      const compiled = compileExpression(config);
      found = true;
      const previousCases = task.decisionCases || {};
      if (compiled.legacy) {
        return {
          ...task,
          inputParameters: compiled.inputParameters,
          evaluatorType: 'javascript' as const,
          expression: compiled.expression,
          decisionCases: {
            true: previousCases.true || [],
            false: previousCases.false?.length ? previousCases.false : (task.defaultCase?.length ? task.defaultCase : previousCases.false || []),
          },
          defaultCase: [],
        };
      }
      const normalized = normalizeConditionConfiguration(config);
      const decisionCases = Object.fromEntries(normalized.exits.map((exit) => [exit.id, previousCases[exit.id] || []]));
      const defaultCase = task.defaultCase?.length ? task.defaultCase : (previousCases.false || []);
      return {
        ...task,
        inputParameters: compiled.inputParameters,
        evaluatorType: 'javascript' as const,
        expression: compiled.expression,
        decisionCases,
        defaultCase,
      };
    }
    const forkTasks = task.forkTasks?.map(visit);
    const decisionCases = task.decisionCases && Object.fromEntries(Object.entries(task.decisionCases).map(([key, branch]) => [key, visit(branch)]));
    const defaultCase = task.defaultCase && visit(task.defaultCase);
    return { ...task, ...(forkTasks ? { forkTasks } : {}), ...(decisionCases ? { decisionCases } : {}), ...(defaultCase ? { defaultCase } : {}) };
  });
  return [visit(tasks), found];
}

export function configureConditionTask(
  definition: ConductorDefinition,
  reference: string,
  config: ConditionConfiguration,
): ConductorDefinition {
  const [tasks, found] = updateTasks(definition.tasks, reference, config);
  if (!found) throw new Error('找不到条件节点');
  return { ...definition, tasks };
}
