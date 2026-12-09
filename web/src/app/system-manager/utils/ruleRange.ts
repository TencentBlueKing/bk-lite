import type { ModuleItem } from '@/app/system-manager/constants/application';
import type { DataItem } from '@/app/system-manager/types/permission';

type Translate = (key: string, fallback?: string, values?: Record<string, string>) => string;

function itemId(item: unknown): string {
  if (!item || typeof item !== 'object') {
    return '';
  }
  return String((item as { id?: unknown }).id);
}

function isPlaceholder(item: unknown): boolean {
  const id = itemId(item);
  return id === '-1';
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

function describeLeaf(name: string, items: unknown[], t: Translate): string | null {
  const realItems = items.filter((item) => !isPlaceholder(item));
  if (items.length === 0 || realItems.some((item) => itemId(item) === '0')) {
    return t('system.user.form.ruleRangeAll', undefined, { name });
  }
  if (realItems.length === 0) {
    return null;
  }
  return t('system.user.form.ruleRangeCount', undefined, {
    name,
    count: String(realItems.length),
  });
}

function describeNode(
  name: string,
  value: unknown,
  t: Translate,
  labels?: Record<string, string>,
): string[] {
  const label = resolveLabel(name, labels);
  if (isPermissionList(value)) {
    const part = describeLeaf(label, value, t);
    return part ? [part] : [];
  }
  if (!value || typeof value !== 'object') {
    return [];
  }
  return Object.entries(value as Record<string, unknown>).flatMap(([key, child]) => (
    describeNode(key, child, t, labels)
  ));
}

function configuredRangeParts(
  rules: DataItem['rules'] | undefined,
  t: Translate,
  labels?: Record<string, string>,
): string[] {
  if (!rules || Object.keys(rules).length === 0) {
    return [];
  }
  return Object.entries(rules).flatMap(([moduleName, value]) => (
    describeNode(moduleName, value, t, labels)
  ));
}

export function isUnconfiguredRuleRange(rules: DataItem['rules'] | undefined): boolean {
  return configuredRangeParts(rules, (key) => key).length === 0;
}

export function describeRuleRange(
  rules: DataItem['rules'] | undefined,
  t: Translate,
  labels?: Record<string, string>,
): string {
  const parts = configuredRangeParts(rules, t, labels);
  if (parts.length === 0) {
    return t('system.user.form.ruleRangeUnconfigured');
  }
  return parts.join('；');
}
