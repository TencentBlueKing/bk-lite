import type { Key } from 'react';

export type RuleAssignments = Record<string, Record<string, number[]>>;

interface DetailGroup {
  id: Key;
  rules?: Record<string, number | number[] | undefined>;
}

function copyAssignments(current: RuleAssignments): RuleAssignments {
  const next: RuleAssignments = {};
  for (const orgId of Object.keys(current)) {
    const apps = current[orgId];
    const copiedApps: Record<string, number[]> = {};
    for (const app of Object.keys(apps)) {
      copiedApps[app] = [...apps[app]];
    }
    next[orgId] = copiedApps;
  }
  return next;
}

function isRuleId(value: unknown): value is number {
  return typeof value === 'number' && !Number.isNaN(value);
}

function toRuleIds(value: number | number[] | undefined): number[] {
  if (typeof value === 'number') {
    return isRuleId(value) ? [value] : [];
  }
  if (!Array.isArray(value)) {
    return [];
  }
  return value.filter(isRuleId);
}

export function fromDetail(groups: DetailGroup[]): RuleAssignments {
  const next: RuleAssignments = {};
  for (const group of groups) {
    if (typeof group.id === 'symbol') {
      continue;
    }
    const orgId = String(group.id);
    const apps: Record<string, number[]> = {};
    const rules = group.rules ?? {};
    for (const app of Object.keys(rules)) {
      const ids = toRuleIds(rules[app]);
      if (ids.length === 0) {
        continue;
      }
      apps[app] = ids;
    }
    if (Object.keys(apps).length === 0) {
      continue;
    }
    next[orgId] = apps;
  }
  return next;
}

export function replaceApp(
  current: RuleAssignments,
  orgId: string,
  app: string,
  ruleId: number,
): RuleAssignments {
  const next = copyAssignments(current);
  next[orgId] = { ...(next[orgId] ?? {}), [app]: [ruleId] };
  return next;
}

export function applyOrgSelections(
  current: RuleAssignments,
  orgId: string,
  selections: Record<string, number>,
): RuleAssignments {
  const next = copyAssignments(current);
  const nextApps: Record<string, number[]> = {};
  for (const app of Object.keys(selections)) {
    const ruleId = selections[app];
    if (ruleId && ruleId !== 0) {
      nextApps[app] = [ruleId];
    }
  }
  if (Object.keys(nextApps).length === 0) {
    delete next[orgId];
  } else {
    next[orgId] = nextApps;
  }
  return next;
}

export function removeApp(
  current: RuleAssignments,
  orgId: string,
  app: string,
): RuleAssignments {
  const next = copyAssignments(current);
  const org = next[orgId];
  if (!org) {
    return next;
  }
  delete org[app];
  if (Object.keys(org).length === 0) {
    delete next[orgId];
  }
  return next;
}

export function flatten(current: RuleAssignments): number[] {
  const ids: number[] = [];
  for (const orgId of Object.keys(current)) {
    const apps = current[orgId];
    for (const app of Object.keys(apps)) {
      ids.push(...apps[app]);
    }
  }
  return ids;
}
