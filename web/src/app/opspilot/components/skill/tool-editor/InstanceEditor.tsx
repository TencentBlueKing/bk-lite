import React, { useEffect, useImperativeHandle, useRef, useState } from 'react';
import { Button, Input, message } from 'antd';
import { DeleteOutlined } from '@ant-design/icons';
import CompactEmptyState from '@/components/compact-empty-state';
import { useTranslation } from '@/utils/i18n';
import ToolConnectionStatusTag, { type ToolConnectionStatus } from '../../opspilot-tool-editor/tool-connection-status-tag';
import type { ToolVariable } from '@/app/opspilot/types/tool';
import { sealConnectionRecord, type ConnectionTool } from '@/app/opspilot/utils/toolCredentialSlots';
import { useConnectionTargetLock } from '../toolCredentialPicker';

export interface EditorHandle { save: () => boolean }
export interface EditorProps {
  initialKwargs: ToolVariable[];
  onSave: (kwargs: ToolVariable[]) => void;
}

interface Instance {
  id: string;
  name: string;
  testStatus: ToolConnectionStatus;
}

export type Fields<Row> = ReturnType<typeof useConnectionTargetLock> & {
  row: Row;
  patch: (values: Partial<Row>) => void;
  change: <K extends keyof Row>(field: K, value: Row[K]) => void;
};

interface InstanceEditorProps<Row extends Instance> {
  editorRef: React.Ref<EditorHandle>;
  tool: Exclude<ConnectionTool, 'ssh'>;
  prefix: string;
  read: () => Row[];
  create: (name: string) => Row;
  describe: (row: Row) => string;
  submit: (rows: Row[]) => boolean;
  test: (row: Omit<Row, 'testStatus'>) => Promise<void>;
  children: (fields: Fields<Row>) => React.ReactNode;
}

function nextName(rows: Instance[], prefix: string) {
  const max = rows.reduce((n, { name }) => {
    const suffix = name.slice(prefix.length);
    return name.startsWith(prefix) && /^\d+$/.test(suffix) ? Math.max(n, Number(suffix)) : n;
  }, 0);
  return `${prefix}${max + 1}`;
}

export function InstanceEditor<Row extends Instance>({
  editorRef, tool, prefix, read, create, describe, submit, test, children,
}: InstanceEditorProps<Row>) {
  const { t } = useTranslation();
  const scope = `tool.${tool}` as const;
  const [instances, setInstances] = useState(read);
  // 已保存的实例按稳定 ID 选中。无配置时原编辑器独立初始化选中 ID，初始显示选择提示。
  const [selectedId, setSelectedId] = useState(() => read()[0]?.id ?? null);
  const selected = instances.find(({ id }) => id === selectedId);
  const lock = useConnectionTargetLock(selectedId);
  const [testing, setTesting] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);
  const previousLength = useRef(instances.length);

  useEffect(() => {
    const list = listRef.current;
    if (list && instances.length > previousLength.current) list.scrollTop = list.scrollHeight;
    previousLength.current = instances.length;
  }, [instances.length]);

  useImperativeHandle(editorRef, () => ({
    save() {
      const names = instances.map(({ name }) => name.trim()).filter(Boolean);
      if (!instances.length) message.error(t(`${scope}.noInstances`));
      else if (names.length !== instances.length) message.error(t(`${scope}.instanceNameRequired`));
      else if (new Set(names).size !== names.length) message.error(t(`${scope}.duplicateInstanceName`));
      else return submit(instances);
      return false;
    },
  }));

  const add = () => {
    const next = create(nextName(instances, prefix));
    setInstances((rows) => [...rows, next]);
    setSelectedId(next.id);
  };

  const remove = (id: string) => {
    setInstances((rows) => rows.filter((row) => row.id !== id));
    if (id === selectedId) setSelectedId(instances.find((row) => row.id !== id)?.id ?? null);
  };

  const update = (fn: (row: Row) => Row) => {
    setInstances((rows) => rows.map((row) => row.id === selectedId ? fn(row) : row));
  };
  const patch = (values: Partial<Row>) => update((row) => ({ ...row, testStatus: 'untested', ...values }));
  const change = <K extends keyof Row>(field: K, value: Row[K]) =>
    update((row) => ({ ...row, [field]: value, testStatus: 'untested' }));

  const testConnection = async () => {
    if (!selected) return;
    setTesting(true);
    try {
      await test(sealConnectionRecord(tool, selected) as Omit<Row, 'testStatus'>);
      message.success(t(`${scope}.status.success`));
      update((row) => ({ ...row, testStatus: 'success' }));
    } catch {
      update((row) => ({ ...row, testStatus: 'failed' }));
    } finally {
      setTesting(false);
    }
  };

  return (
    <div className="flex gap-4 min-h-[480px]">
      <div className="w-[260px] rounded border border-[var(--color-border)] p-3 flex flex-col">
        <div className="mb-3 flex items-center justify-between">
          <span className="font-medium">{t(`${scope}.instances`)}</span>
          <Button type="primary" ghost size="small" onClick={add}>+ {t('common.add')}</Button>
        </div>
        <div className="flex-1 overflow-y-auto space-y-2" ref={listRef}>
          {!instances.length && <CompactEmptyState description={t(`${scope}.noInstances`)} />}
          {instances.map((row) => {
            const active = row.id === selectedId;
            const border = active && tool === 'kubernetes' ? 'border-2' : 'border';
            const colors = active
              ? 'border-[var(--color-primary)] bg-[var(--color-primary-bg)]'
              : 'border-[var(--color-border)] bg-[var(--color-bg-1)]';
            return (
              <div key={row.id} className={`flex w-full items-start gap-2 rounded p-3 transition ${border} ${colors}`}>
                <button type="button" className="min-w-0 flex-1 text-left" onClick={() => setSelectedId(row.id)}>
                  <div className="truncate font-medium">{row.name || t(`${scope}.unnamedInstance`)}</div>
                  <div className="mt-1 truncate text-xs text-[var(--color-text-3)]">
                    {describe(row) || t(`${scope}.addressNotConfigured`)}
                  </div>
                </button>
                <Button type="link" size="small" danger aria-label={t('common.delete')}
                  icon={<DeleteOutlined />} onClick={() => remove(row.id)} />
              </div>
            );
          })}
        </div>
      </div>

      <div className="flex-1 rounded border border-[var(--color-border)] p-4">
        {selected ? (
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div className="text-lg font-medium">
                {t(`${scope}.configTitle`).replace('{name}', selected.name || t(`${scope}.unnamedInstance`))}
              </div>
              <ToolConnectionStatusTag scope={scope} status={selected.testStatus} />
            </div>
            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t(`${scope}.instanceName`)}</div>
              <Input value={selected.name} onChange={(e) => change('name', e.target.value)}
                placeholder={t(`${scope}.instanceNamePlaceholder`)} />
            </div>
            {children({ row: selected, change, patch, ...lock })}
            <div className="flex justify-end">
              <Button loading={testing} onClick={testConnection}>{t(`${scope}.testConnection`)}</Button>
            </div>
          </div>
        ) : (
          <div className="flex h-full items-center justify-center">
            <CompactEmptyState description={t(`${scope}.selectInstance`)} />
          </div>
        )}
      </div>
    </div>
  );
}
