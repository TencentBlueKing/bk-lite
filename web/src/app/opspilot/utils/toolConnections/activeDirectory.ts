import type { ToolVariable } from '@/app/opspilot/types/tool';
import { blankSlotFields, readSlotFields, sealConnectionRecord, type SlotFields } from '../toolCredentialSlots';
import { parseInstancesValue } from './instances';

export type ActiveDirectoryTestStatus = 'untested' | 'success' | 'failed';

export interface ActiveDirectoryInstanceFormValue extends SlotFields {
  id: string;
  name: string;
  host: string;
  port: number;
  use_ssl: boolean;
  verify_cert: boolean;
  ca_cert: string;
  bind_dn: string;
  bind_password: string;
  base_dn: string;
  fetch_limit: number | null;
  testStatus: ActiveDirectoryTestStatus;
}

const INSTANCES_KEY = 'ad_instances';
const DEFAULT_INSTANCE_ID_KEY = 'ad_default_instance_id';
const LEGACY_FETCH_LIMIT_KEY = 'ad_fetch_limit';
export const AD_FETCH_LIMIT_DEFAULT = 10000;
export const AD_FETCH_LIMIT_CEILING = 100000;
export const AUTO_NAME_PREFIX = 'AD - ';

const createId = () => `ad-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;

export const getDefaultInstance = (name: string): ActiveDirectoryInstanceFormValue => ({
  id: createId(),
  name,
  host: '',
  port: 636,
  use_ssl: true,
  verify_cert: true,
  ca_cert: '',
  bind_dn: '',
  bind_password: '',
  base_dn: '',
  fetch_limit: null,
  ...blankSlotFields(),
  testStatus: 'untested',
});

const parseBoolean = (value: unknown, defaultValue = false) => {
  if (typeof value === 'boolean') return value;
  if (value === undefined || value === null || value === '') return defaultValue;
  if (typeof value === 'string') return ['1', 'true', 'yes', 'on'].includes(value.trim().toLowerCase());
  return Boolean(value);
};

const parseInt10 = (value: unknown, defaultValue: number) => {
  if (typeof value === 'number') return value;
  if (typeof value === 'string') {
    const n = parseInt(value, 10);
    return Number.isNaN(n) ? defaultValue : n;
  }
  return defaultValue;
};

const parseFetchLimit = (value: unknown): number | null => {
  if (value === undefined || value === null || String(value).trim() === '') return null;
  const parsed = Number.parseInt(String(value), 10);
  if (!Number.isFinite(parsed) || parsed < 1) return null;
  return Math.min(parsed, AD_FETCH_LIMIT_CEILING);
};

const mapRawInstance = (
  item: Record<string, unknown>,
  index: number,
  legacyFetchLimit: number | null = null,
): ActiveDirectoryInstanceFormValue => {
  const useSsl = parseBoolean(item.use_ssl, true);
  const defaultPort = useSsl ? 636 : 389;
  return {
    id: String(item.id || `ad-${index + 1}`),
    name: String(item.name || `${AUTO_NAME_PREFIX}${index + 1}`),
    host: String(item.host || item.ad_host || ''),
    port: parseInt10(item.port ?? item.ad_port, defaultPort),
    use_ssl: useSsl,
    verify_cert: parseBoolean(item.verify_cert ?? item.ad_verify_cert, true),
    ca_cert: String(item.ca_cert || item.ad_ca_cert || '').trim(),
    bind_dn: String(item.bind_dn || item.ad_bind_dn || ''),
    bind_password: String(item.bind_password || item.ad_bind_password || ''),
    base_dn: String(item.base_dn || item.ad_base_dn || ''),
    fetch_limit: parseFetchLimit(item.fetch_limit) ?? legacyFetchLimit,
    ...readSlotFields(item),
    testStatus: 'untested',
  };
};

export const parseActiveDirectoryToolConfig = (kwargs: ToolVariable[] = []): ActiveDirectoryInstanceFormValue[] => {
  const map = new Map(kwargs.filter((k) => k.key).map((k) => [k.key, k.value]));
  const legacyFetchLimit = parseFetchLimit(map.get(LEGACY_FETCH_LIMIT_KEY));
  const parsed = parseInstancesValue(map.get(INSTANCES_KEY));
  if (parsed.length > 0) {
    return parsed.map((item, i) => mapRawInstance(item, i, legacyFetchLimit));
  }
  const hasLegacy = ['host', 'bind_dn', 'bind_password', 'base_dn', 'ad_host', 'ad_bind_dn', 'ad_bind_password', 'ad_base_dn'].some(
    (key) => map.has(key)
  );
  if (hasLegacy) {
    return [
      mapRawInstance(
        {
          id: 'ad-1',
          name: 'AD - 1',
          host: map.get('host') || map.get('ad_host'),
          port: map.get('port') || map.get('ad_port'),
          use_ssl: map.get('use_ssl') ?? map.get('ad_use_ssl') ?? true,
          verify_cert: map.get('verify_cert') ?? map.get('ad_verify_cert') ?? true,
          ca_cert: map.get('ca_cert') || map.get('ad_ca_cert') || '',
          bind_dn: map.get('bind_dn') || map.get('ad_bind_dn'),
          bind_password: map.get('bind_password') || map.get('ad_bind_password'),
          base_dn: map.get('base_dn') || map.get('ad_base_dn'),
        },
        0
      ),
    ];
  }
  return [getDefaultInstance('AD - 1')];
};

export const serializeActiveDirectoryToolConfig = (instances: ActiveDirectoryInstanceFormValue[]): ToolVariable[] => {
  const normalized = instances.map((inst) => {
    const copy = sealConnectionRecord('activedirectory', inst);
    if (copy.fetch_limit == null) {
      delete copy.fetch_limit;
    } else {
      copy.fetch_limit = Math.min(Math.trunc(Number(copy.fetch_limit)), AD_FETCH_LIMIT_CEILING);
    }
    return copy;
  });
  return [
    { key: INSTANCES_KEY, value: JSON.stringify(normalized) },
    { key: DEFAULT_INSTANCE_ID_KEY, value: normalized[0]?.id || '' },
  ];
};
