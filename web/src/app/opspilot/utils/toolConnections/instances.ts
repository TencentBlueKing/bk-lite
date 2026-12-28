import type { ToolVariable } from '@/app/opspilot/types/tool';
import { blankSlotFields, readSlotFields, sealConnectionRecord, type ConnectionTool } from '@/app/opspilot/utils/toolCredentialSlots';

export function parseInstancesValue(value: unknown): Record<string, unknown>[] {
  if (Array.isArray(value)) return value;
  if (typeof value !== 'string' || !value.trim()) return [];
  try {
    const parsed = JSON.parse(value);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function serializeInstances(
  tool: ConnectionTool,
  rows: object[],
  key = String(tool),
): ToolVariable[] {
  const normalized = rows.map((row) => sealConnectionRecord(tool, row));
  return [
    { key: `${key}_instances`, value: JSON.stringify(normalized) },
    { key: `${key}_default_instance_id`, value: normalized[0]?.id || '' },
  ];
}

export type RawInstance = Record<string, unknown>;
export type TestStatus = 'untested' | 'success' | 'failed';

export function readFlag(value: unknown) {
  if (typeof value === 'string') return ['1', 'true', 'yes', 'on'].includes(value.trim().toLowerCase());
  return Boolean(value);
}

// 实例数组优先，无法解析时才回退到平铺参数。旧配置的顶层 id、name 属于工具本身。
export function instanceConfig<Data extends object>(
  key: string,
  prefix: string,
  legacyKeys: string[],
  fields: (raw: RawInstance) => Data,
  defaults: () => Data = () => fields({}),
) {
  const decode = (raw: RawInstance, id: string, name: string) => ({
    id, name, ...fields(raw), ...readSlotFields(raw), testStatus: 'untested' as TestStatus,
  });
  const create = (name: string) => ({
    id: `${key}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    name, ...defaults(), ...blankSlotFields(), testStatus: 'untested' as TestStatus,
  });
  const parse = (kwargs: ToolVariable[] = []) => {
    const map = new Map(kwargs.filter((item) => item.key).map(({ key, value }) => [key, value]));
    const rows = parseInstancesValue(map.get(`${key}_instances`));
    if (rows.length) {
      return rows.map((raw, i) => decode(
        raw, String(raw.id || `${key}-${i + 1}`), String(raw.name || `${prefix}${i + 1}`),
      ));
    }
    if (legacyKeys.some((field) => map.has(field))) {
      return [decode(Object.fromEntries(map), `${key}-1`, `${prefix}1`)];
    }
    return [create(`${prefix}1`)];
  };
  return { prefix, create, parse };
}
