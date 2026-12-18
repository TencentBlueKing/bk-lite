import type { ModuleItem } from '@/app/system-manager/constants/application';
import type { DataItem } from '@/app/system-manager/types/permission';

type Translate = (key: string, fallback?: string, values?: Record<string, string>) => string;

export interface RangeSubject {
  id: string;
  name?: string;
}

function itemId(item: unknown): string {
  if (!item || typeof item !== 'object') {
    return '';
  }
  return String((item as { id?: unknown }).id);
}

function isNone(item: unknown): boolean {
  return itemId(item) === '-1';
}

function isAll(item: unknown): boolean {
  return itemId(item) === '0';
}

function isPermissionList(value: unknown): value is unknown[] {
  return Array.isArray(value);
}

export function moduleDisplayNames(modules: ModuleItem[] | undefined): Record<string, string> {
  const labels: Record<string, string> = {};
  const walk = (items: ModuleItem[]) => {
    for (const item of items) {
      if (item.name) {
        labels[item.name] = item.display_name || item.name;
      }
      if (item.children?.length) {
        walk(item.children);
      }
    }
  };
  walk(modules ?? []);
  return labels;
}

function resolveLabel(key: string, labels?: Record<string, string>): string {
  return labels?.[key] || key;
}

type Level = 'view' | 'operate' | null;

function levelOf(item: unknown): Level {
  if (!item || typeof item !== 'object') {
    return 'operate';
  }
  const permission = (item as { permission?: unknown }).permission;
  if (!Array.isArray(permission) || permission.length === 0) {
    return 'operate';
  }
  const names = permission.map((token) => String(token).toLowerCase());
  if (names.includes('operate')) {
    return 'operate';
  }
  if (names.includes('view')) {
    return 'view';
  }
  return null;
}

function higher(left: Level, right: Level): Level {
  if (left === 'operate' || right === 'operate') {
    return 'operate';
  }
  if (left === 'view' || right === 'view') {
    return 'view';
  }
  return null;
}

function formatCounts(name: string, view: number, operate: number, t: Translate): string | null {
  const sides: string[] = [];
  if (view > 0) {
    sides.push(t('system.user.form.ruleRangeViewOnly', '{count} 台仅查看', { count: String(view) }));
  }
  if (operate > 0) {
    sides.push(t('system.user.form.ruleRangeOperate', '{count} 台可操作', { count: String(operate) }));
  }
  if (sides.length === 0) {
    return null;
  }
  return `${name} ${sides.join('，')}`;
}

function describeLeaf(
  name: string,
  items: unknown[],
  t: Translate,
  population?: RangeSubject[],
): string | null {
  if (items.length === 0) {
    return null;
  }
  const realItems = items.filter((item) => !isNone(item));
  const allItem = realItems.find((item) => isAll(item));
  const specifics = realItems.filter((item) => !isAll(item));
  if (!allItem && specifics.length === 0) {
    return null;
  }
  const allLevel = allItem ? levelOf(allItem) : null;

  if (population) {
    let view = 0;
    let operate = 0;
    population.forEach((subject) => {
      const specific = specifics.find((item) => {
        const record = item as { id?: unknown; name?: unknown };
        return String(record.id) === String(subject.id)
          || (record.name != null && String(record.name) === String(subject.id))
          || (subject.name != null && String(record.id) === String(subject.name));
      });
      const level = higher(allLevel, specific ? levelOf(specific) : null);
      if (level === 'operate') {
        operate += 1;
      } else if (level === 'view') {
        view += 1;
      }
    });
    return formatCounts(name, view, operate, t);
  }

  let view = 0;
  let operate = 0;
  specifics.forEach((item) => {
    const level = higher(allLevel, levelOf(item));
    if (!allLevel || level !== allLevel) {
      if (level === 'operate') {
        operate += 1;
      } else if (level === 'view') {
        view += 1;
      }
    }
  });
  const counted = formatCounts(name, view, operate, t);
  if (!allLevel) {
    return counted;
  }
  const allText = allLevel === 'operate'
    ? t('system.user.form.ruleRangeAllOperate', '{name} 全部可操作', { name })
    : t('system.user.form.ruleRangeAllView', '{name} 全部仅查看', { name });
  return counted ? `${allText}，${counted.replace(`${name} `, '')}` : allText;
}

function describeNode(
  name: string,
  value: unknown,
  t: Translate,
  labels?: Record<string, string>,
  populations?: Record<string, RangeSubject[]>,
): string[] {
  const label = resolveLabel(name, labels);
  if (isPermissionList(value)) {
    const part = describeLeaf(label, value, t, populations?.[name]);
    return part ? [part] : [];
  }
  if (!value || typeof value !== 'object') {
    return [];
  }
  return Object.entries(value as Record<string, unknown>).flatMap(([key, child]) => (
    describeNode(key, child, t, labels, populations)
  ));
}

function configuredRangeParts(
  rules: DataItem['rules'] | undefined,
  t: Translate,
  labels?: Record<string, string>,
  populations?: Record<string, RangeSubject[]>,
): string[] {
  if (!rules || Object.keys(rules).length === 0) {
    return [];
  }
  return Object.entries(rules).flatMap(([moduleName, value]) => (
    describeNode(moduleName, value, t, labels, populations)
  ));
}

export function isUnconfiguredRuleRange(rules: DataItem['rules'] | undefined): boolean {
  return configuredRangeParts(rules, (key) => key).length === 0;
}

export function describeRuleRange(
  rules: DataItem['rules'] | undefined,
  t: Translate,
  labels?: Record<string, string>,
  populations?: Record<string, RangeSubject[]>,
): string {
  const parts = configuredRangeParts(rules, t, labels, populations);
  if (parts.length === 0) {
    return t('system.user.form.ruleRangeUnconfigured');
  }
  return parts.join('；');
}
