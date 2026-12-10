'use client';

import React, { useState, useRef, useEffect, useImperativeHandle, forwardRef } from 'react';
import { Button, Input, Switch, message } from 'antd';
import CompactEmptyState from '@/components/compact-empty-state';
import { DeleteOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import ToolConnectionStatusTag from '@/app/opspilot/components/opspilot-tool-editor/tool-connection-status-tag';
import { ToolVariable } from '@/app/opspilot/types/tool';
import { useSkillApi } from '@/app/opspilot/api/skill';
import {
  accountChoicePatch,
  accountModePatch,
  blankSlotFields,
  certificateChoicePatch,
  incompleteVaultSlot,
  readAccountMode,
  readSlotFields,
  sealConnectionRecord,
  type AccountMode,
  type SlotFields,
} from '@/app/opspilot/utils/toolCredentialSlots';
import {
  ConnectionAccountFields,
  ConnectionCertificateFields,
  useConnectionTargetLock,
} from './toolCredentialPicker';

export type RedisTestStatus = 'untested' | 'success' | 'failed';

export interface RedisInstanceFormValue extends SlotFields {
  id: string;
  name: string;
  url: string;
  account_mode: AccountMode;
  username: string;
  password: string;
  ssl: boolean;
  ssl_ca_path: string;
  ssl_keyfile: string;
  ssl_certfile: string;
  ssl_cert_reqs: string;
  ssl_ca_certs: string;
  cluster_mode: boolean;
  testStatus: RedisTestStatus;
}

// ── constants ─────────────────────────────────────────────────────────────────
const INSTANCES_KEY = 'redis_instances';
const DEFAULT_INSTANCE_ID_KEY = 'redis_default_instance_id';
const AUTO_NAME_PREFIX = 'Redis - ';

// ── helpers ───────────────────────────────────────────────────────────────────
const createId = () => `redis-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;

const getDefaultInstance = (name: string): RedisInstanceFormValue => ({
  id: createId(),
  name,
  url: '',
  account_mode: 'token',
  username: '',
  password: '',
  ssl: false,
  ssl_ca_path: '',
  ssl_keyfile: '',
  ssl_certfile: '',
  ssl_cert_reqs: '',
  ssl_ca_certs: '',
  cluster_mode: false,
  ...blankSlotFields(),
  testStatus: 'untested',
});

const getNextName = (instances: RedisInstanceFormValue[]) => {
  const max = instances.reduce((m, inst) => {
    const match = inst.name.match(/^Redis - (\d+)$/);
    return match ? Math.max(m, Number(match[1])) : m;
  }, 0);
  return `${AUTO_NAME_PREFIX}${max + 1}`;
};

const parseBoolean = (value: unknown) => {
  if (typeof value === 'boolean') return value;
  if (typeof value === 'string') return ['1', 'true', 'yes', 'on'].includes(value.trim().toLowerCase());
  return Boolean(value);
};

const parseInstancesValue = (value: unknown): Record<string, unknown>[] => {
  if (Array.isArray(value)) return value as Record<string, unknown>[];
  if (typeof value === 'string' && value.trim()) {
    try {
      const parsed = JSON.parse(value);
      return Array.isArray(parsed) ? parsed : [];
    } catch { return []; }
  }
  return [];
};

export const parseRedisToolConfig = (kwargs: ToolVariable[] = []): RedisInstanceFormValue[] => {
  const map = new Map(kwargs.filter((k) => k.key).map((k) => [k.key, k.value]));
  const parsed = parseInstancesValue(map.get(INSTANCES_KEY));
  if (parsed.length > 0) {
    return parsed.map((item, i) => ({
      id: String(item.id || `redis-${i + 1}`),
      name: String(item.name || `${AUTO_NAME_PREFIX}${i + 1}`),
      url: String(item.url || ''),
      username: String(item.username || ''),
      password: String(item.password || ''),
      ssl: parseBoolean(item.ssl),
      ssl_ca_path: String(item.ssl_ca_path || ''),
      ssl_keyfile: String(item.ssl_keyfile || ''),
      ssl_certfile: String(item.ssl_certfile || ''),
      ssl_cert_reqs: String(item.ssl_cert_reqs || ''),
      ssl_ca_certs: String(item.ssl_ca_certs || ''),
      cluster_mode: parseBoolean(item.cluster_mode),
      account_mode: readAccountMode(item),
      ...readSlotFields(item),
      testStatus: 'untested',
    }));
  }
  const hasLegacy = [
    'url', 'username', 'password', 'ssl', 'ssl_ca_path', 'ssl_keyfile',
    'ssl_certfile', 'ssl_cert_reqs', 'ssl_ca_certs', 'cluster_mode',
  ].some((key) => map.has(key));
  if (hasLegacy) {
    return [{
      id: 'redis-1',
      name: 'Redis - 1',
      url: String(map.get('url') || ''),
      username: String(map.get('username') || ''),
      password: String(map.get('password') || ''),
      ssl: parseBoolean(map.get('ssl')),
      ssl_ca_path: String(map.get('ssl_ca_path') || ''),
      ssl_keyfile: String(map.get('ssl_keyfile') || ''),
      ssl_certfile: String(map.get('ssl_certfile') || ''),
      ssl_cert_reqs: String(map.get('ssl_cert_reqs') || ''),
      ssl_ca_certs: String(map.get('ssl_ca_certs') || ''),
      cluster_mode: parseBoolean(map.get('cluster_mode')),
      account_mode: readAccountMode(Object.fromEntries(map)),
      ...readSlotFields(Object.fromEntries(map) as Record<string, unknown>),
      testStatus: 'untested',
    }];
  }
  return [getDefaultInstance('Redis - 1')];
};

const serializeRedisToolConfig = (instances: RedisInstanceFormValue[]): ToolVariable[] => {
  const normalized = instances.map((inst) => sealConnectionRecord('redis', inst));
  return [
    { key: INSTANCES_KEY, value: JSON.stringify(normalized) },
    { key: DEFAULT_INSTANCE_ID_KEY, value: normalized[0]?.id || '' },
  ];
};

// ── ref handle ────────────────────────────────────────────────────────────────
export interface RedisToolEditorHandle {
  /** Validates then calls onSave; returns false if validation fails */
  save: () => boolean;
}

// ── component props ───────────────────────────────────────────────────────────
interface RedisToolEditorProps {
  initialKwargs: ToolVariable[];
  onSave: (kwargs: ToolVariable[]) => void;
}

const RedisToolEditor = forwardRef<RedisToolEditorHandle, RedisToolEditorProps>(({ initialKwargs, onSave }, ref) => {
  const { t } = useTranslation();
  const { testRedisConnection } = useSkillApi();
  const [instances, setInstances] = useState<RedisInstanceFormValue[]>(() => parseRedisToolConfig(initialKwargs));
  const [selectedId, setSelectedId] = useState<string | null>(() => {
    const insts = parseRedisToolConfig(initialKwargs);
    return insts[0]?.id ?? null;
  });
  const [testing, setTesting] = useState(false);

  const selectedInstance = instances.find((inst) => inst.id === selectedId) ?? null;
  const { locked, report } = useConnectionTargetLock(selectedId);
  const applyPatch = (id: string, patch: Partial<RedisInstanceFormValue>) => {
    setInstances((prev) => prev.map((inst) => (inst.id === id ? { ...inst, ...patch, testStatus: 'untested' } : inst)));
  };

  const listRef = useRef<HTMLDivElement>(null);
  const prevLengthRef = useRef(instances.length);

  useEffect(() => {
    if (instances.length > prevLengthRef.current && listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight;
    }
    prevLengthRef.current = instances.length;
  }, [instances.length]);

  useImperativeHandle(ref, () => ({
    save: () => {
      const trimmedNames = instances.map((inst) => inst.name.trim()).filter(Boolean);
      if (instances.length === 0) { message.error(t('tool.redis.noInstances')); return false; }
      if (trimmedNames.length !== instances.length) { message.error(t('tool.redis.instanceNameRequired')); return false; }
      if (new Set(trimmedNames).size !== trimmedNames.length) { message.error(t('tool.redis.duplicateInstanceName')); return false; }
      if (instances.some((inst) => !inst.url.trim())) { message.error(t('tool.redis.urlRequired')); return false; }
      if (instances.some((inst) => incompleteVaultSlot('redis', inst))) {
        message.error(t('tool.credential.required', '请选择凭据'));
        return false;
      }
      const trimmed = instances.map((inst) => ({ ...inst, name: inst.name.trim(), url: inst.url.trim() }));
      onSave(serializeRedisToolConfig(trimmed));
      return true;
    },
  }));

  const handleAdd = () => {
    const next = getDefaultInstance(getNextName(instances));
    setInstances((prev) => [...prev, next]);
    setSelectedId(next.id);
  };

  const handleDelete = (id: string) => {
    setInstances((prev) => {
      const next = prev.filter((inst) => inst.id !== id);
      if (selectedId === id) setSelectedId(next[0]?.id ?? null);
      return next;
    });
  };

  const handleChange = <K extends keyof RedisInstanceFormValue>(id: string, field: K, value: RedisInstanceFormValue[K]) => {
    setInstances((prev) => prev.map((inst) => (inst.id === id ? { ...inst, [field]: value, testStatus: 'untested' } : inst)));
  };

  const handleTest = async () => {
    if (!selectedInstance) return;
    setTesting(true);
    try {
      await testRedisConnection(sealConnectionRecord('redis', selectedInstance) as Omit<RedisInstanceFormValue, 'testStatus'>);
      message.success(t('tool.redis.status.success'));
      setInstances((prev) => prev.map((inst) => (inst.id === selectedInstance.id ? { ...inst, testStatus: 'success' } : inst)));
    } catch {
      setInstances((prev) => prev.map((inst) => (inst.id === selectedInstance.id ? { ...inst, testStatus: 'failed' } : inst)));
    } finally {
      setTesting(false);
    }
  };

  return (
    <div className="flex gap-4 min-h-[480px]">
      <div className="w-[260px] rounded border border-[var(--color-border)] p-3 flex flex-col">
        <div className="mb-3 flex items-center justify-between">
          <span className="font-medium">{t('tool.redis.instances')}</span>
          <Button type="primary" ghost size="small" onClick={handleAdd}>
            + {t('common.add')}
          </Button>
        </div>
        <div className="flex-1 overflow-y-auto space-y-2" ref={listRef}>
          {instances.length === 0 ? (
            <CompactEmptyState description={t('tool.redis.noInstances')} />
          ) : (
            instances.map((instance) => {
              const isActive = instance.id === selectedId;
              return (
                <div
                  key={instance.id}
                  className={`flex w-full items-start gap-2 rounded border p-3 transition ${
                    isActive ? 'border-[var(--color-primary)] bg-[var(--color-primary-bg)]' : 'border-[var(--color-border)] bg-[var(--color-bg-1)]'
                  }`}
                >
                  <button type="button" className="min-w-0 flex-1 text-left" onClick={() => setSelectedId(instance.id)}>
                      <div className="truncate font-medium">{instance.name || t('tool.redis.unnamedInstance')}</div>
                      <div className="mt-1 truncate text-xs text-[var(--color-text-3)]">
                        {instance.url || t('tool.redis.addressNotConfigured')}
                      </div>
                  </button>
                  <Button
                    type="link"
                    size="small"
                    danger
                    aria-label={t('common.delete')}
                    icon={<DeleteOutlined />}
                    onClick={() => handleDelete(instance.id)}
                  />
                </div>
              );
            })
          )}
        </div>
      </div>

      <div className="flex-1 rounded border border-[var(--color-border)] p-4">
        {selectedInstance ? (
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div className="text-lg font-medium">
                {t('tool.redis.configTitle').replace('{name}', selectedInstance.name || t('tool.redis.unnamedInstance'))}
              </div>
              <ToolConnectionStatusTag scope="tool.redis" status={selectedInstance.testStatus} />
            </div>

            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.instanceName')}</div>
              <Input
                value={selectedInstance.name}
                onChange={(e) => handleChange(selectedInstance.id, 'name', e.target.value)}
                placeholder={t('tool.redis.instanceNamePlaceholder')}
              />
            </div>

            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.url')}</div>
              <Input
                disabled={locked}
                value={selectedInstance.url}
                onChange={(e) => handleChange(selectedInstance.id, 'url', e.target.value)}
                placeholder={t('tool.redis.urlPlaceholder')}
              />
            </div>

            <ConnectionAccountFields
              tool="redis"
              accountMode={selectedInstance.account_mode}
              source={selectedInstance.credential_source}
              credentialId={selectedInstance.credential_id}
              credentialName={selectedInstance.credential_name}
              onMode={(mode) => applyPatch(selectedInstance.id, accountModePatch('redis', mode) as Partial<RedisInstanceFormValue>)}
              onChoice={(choice) => applyPatch(selectedInstance.id, accountChoicePatch('redis', choice) as Partial<RedisInstanceFormValue>)}
              onUnavailable={(value) => report('account', value)}
            >
              <div className="grid grid-cols-2 gap-4">
                {selectedInstance.account_mode === 'sql' ? (
                  <div>
                    <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.username')}</div>
                    <Input
                      value={selectedInstance.username}
                      onChange={(e) => handleChange(selectedInstance.id, 'username', e.target.value)}
                      placeholder={t('tool.redis.usernamePlaceholder')}
                    />
                  </div>
                ) : null}
                <div>
                  <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.password')}</div>
                  <Input.Password
                    value={selectedInstance.password}
                    onChange={(e) => handleChange(selectedInstance.id, 'password', e.target.value)}
                    placeholder={t('tool.redis.passwordPlaceholder')}
                  />
                </div>
              </div>
            </ConnectionAccountFields>

            <div className="grid grid-cols-2 gap-4">
              <div className="flex items-center gap-2">
                <Switch checked={selectedInstance.ssl} onChange={(checked) => handleChange(selectedInstance.id, 'ssl', checked)} />
                <span>{t('tool.redis.ssl')}</span>
              </div>
              <div className="flex items-center gap-2">
                <Switch checked={selectedInstance.cluster_mode} onChange={(checked) => handleChange(selectedInstance.id, 'cluster_mode', checked)} />
                <span>{t('tool.redis.clusterMode')}</span>
              </div>
            </div>

            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.sslCaPath')}</div>
              <Input
                value={selectedInstance.ssl_ca_path}
                onChange={(e) => handleChange(selectedInstance.id, 'ssl_ca_path', e.target.value)}
                placeholder={t('tool.redis.sslCaPathPlaceholder')}
              />
            </div>

            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.sslCertReqs')}</div>
              <Input
                value={selectedInstance.ssl_cert_reqs}
                onChange={(e) => handleChange(selectedInstance.id, 'ssl_cert_reqs', e.target.value)}
                placeholder={t('tool.redis.sslCertReqsPlaceholder')}
              />
            </div>

            <ConnectionCertificateFields
              tool="redis"
              source={selectedInstance.tls_credential_source}
              credentialId={selectedInstance.tls_credential_id}
              credentialName={selectedInstance.tls_credential_name}
              onChoice={(choice) => applyPatch(selectedInstance.id, certificateChoicePatch('redis', choice) as Partial<RedisInstanceFormValue>)}
              onUnavailable={(value) => report('certificate', value)}
            >
              <div>
                <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.sslCaCerts')}</div>
                <Input
                  value={selectedInstance.ssl_ca_certs}
                  onChange={(e) => handleChange(selectedInstance.id, 'ssl_ca_certs', e.target.value)}
                  placeholder={t('tool.redis.sslCaCertsPlaceholder')}
                />
              </div>
              <div>
                <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.sslCertfile')}</div>
                <Input
                  value={selectedInstance.ssl_certfile}
                  onChange={(e) => handleChange(selectedInstance.id, 'ssl_certfile', e.target.value)}
                  placeholder={t('tool.redis.sslCertfilePlaceholder')}
                />
              </div>
              <div>
                <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.redis.sslKeyfile')}</div>
                <Input
                  value={selectedInstance.ssl_keyfile}
                  onChange={(e) => handleChange(selectedInstance.id, 'ssl_keyfile', e.target.value)}
                  placeholder={t('tool.redis.sslKeyfilePlaceholder')}
                />
              </div>
            </ConnectionCertificateFields>

            <div className="flex justify-end">
              <Button loading={testing} onClick={handleTest}>
                {t('tool.redis.testConnection')}
              </Button>
            </div>
          </div>
        ) : (
          <div className="flex h-full items-center justify-center">
            <CompactEmptyState description={t('tool.redis.selectInstance')} />
          </div>
        )}
      </div>
    </div>
  );
});

RedisToolEditor.displayName = 'RedisToolEditor';

export default RedisToolEditor;
