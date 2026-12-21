'use client';

import React from 'react';
import { Alert, Button, Form, Input, InputNumber, Modal, Segmented, Select, Tabs, Tag } from 'antd';
import FieldGuideTip from '@/components/field-guide-tip';
import {
  collectionHintText,
  resolveCollectionFieldHint
} from '@/app/monitor/hooks/integration/collectionFieldHints';
import type { FormInstance } from 'antd';
import { useTranslation } from '@/utils/i18n';
import CodeEditor from '@/components/code-editor';
import {
  SCRIPT_MIN_INTERVAL_SECONDS,
  SCRIPT_MISSING_INTERVAL_SECONDS,
  parseScriptDurationSeconds
} from './scriptCollectTimeout';
import {
  SCRIPT_COLLECT_DEMO_BUTTONS,
  editorModeFromInterpreter,
  interpreterForLangTab,
  langTabFromInterpreter,
  languageTabsForOs,
  matchingScriptDemoId,
  resolveScriptCollectDemo,
  type ScriptDemoId,
  type ScriptLangTab
} from './scriptCollectDemos';

export const LINUX_INTERPRETERS = [
  { label: '/bin/sh', value: '/bin/sh' },
  { label: '/bin/bash', value: '/bin/bash' },
  { label: '/usr/bin/python3', value: '/usr/bin/python3' }
];

export const WINDOWS_INTERPRETERS = [
  { label: 'powershell.exe', value: 'powershell.exe' },
  { label: 'cmd.exe', value: 'cmd.exe' },
  { label: 'python.exe', value: 'python.exe' }
];

const RESOURCE_KNOB_FIELDS = new Set([
  'cpu',
  'memory',
  'mem',
  'cpu_limit',
  'mem_limit',
  'memory_limit'
]);

const SCRIPT_INTERVAL_WIDTH = 300;

export const isScriptCollectConfig = (
  config: { collect_type?: unknown; config_type?: unknown } | null | undefined
) => {
  if (!config) return false;
  if (String(config.collect_type || '') === 'script') return true;
  const types = config.config_type;
  if (Array.isArray(types)) return types.some((item) => String(item) === 'script');
  return String(types || '') === 'script';
};

export const interpretersForOs = (os: unknown) =>
  os === 'windows' ? WINDOWS_INTERPRETERS : LINUX_INTERPRETERS;

export const inferScriptOs = (interpreter: unknown) => {
  const value = String(interpreter || '');
  return WINDOWS_INTERPRETERS.some((item) => item.value === value) ? 'windows' : 'linux';
};

const isScriptCollectPayload = (
  values: Record<string, any> | null | undefined,
  collectType?: unknown
) => String(collectType || '') === 'script' || values?.script_os != null;

/**
 * Windows 提交/调试载荷完全省略 run_as（不写空串），由服务账号执行。
 * Linux 留空同样省略 run_as，按采集进程用户运行；只有填写了才下发。
 * 解释器不在当前 OS 白名单内时，重置为该 OS 的默认项。
 */
export const applyScriptCollectSubmit = <T extends Record<string, any>>(
  values: T,
  collectType?: unknown
): T => {
  if (!values || !isScriptCollectPayload(values, collectType)) {
    return values;
  }
  const next: Record<string, any> = { ...values };
  const os = next.script_os;
  if (os === 'linux' || os === 'windows') {
    const allowed = interpretersForOs(os);
    const current = String(next.interpreter ?? '');
    if (!allowed.some((item) => item.value === current)) {
      next.interpreter = allowed[0].value;
    }
  }
  if (os === 'windows') {
    delete next.run_as;
  } else {
    const runAs = String(next.run_as ?? '').trim();
    if (!runAs) {
      delete next.run_as;
    } else {
      next.run_as = runAs;
    }
  }
  delete next.timeout;
  return next as T;
};

/**
 * 编辑保存沿用已落库配置时：
 * Windows 删掉历史 run_as；Linux 留空也删掉，避免空串再次下发。
 */
export const omitUnspecifiedScriptRunAs = (
  result: { child?: { content?: { config?: Record<string, any> } } } | null | undefined,
  values: Record<string, any> | null | undefined
) => {
  const config = result?.child?.content?.config;
  if (!config || !Object.prototype.hasOwnProperty.call(config, 'run_as')) return;
  if (values?.script_os === 'windows') {
    delete config.run_as;
    return;
  }
  const runAs = String(values?.run_as ?? '').trim();
  if (!runAs) {
    delete config.run_as;
    return;
  }
  config.run_as = runAs;
};

/** 脚本采集不下发 timeout，由采集器按 interval-1s 推导。 */
export const omitPersistedScriptTimeout = (
  result: { child?: { content?: { config?: Record<string, any> } } } | null | undefined,
  values: Record<string, any> | null | undefined,
  collectType?: unknown
) => {
  if (!isScriptCollectPayload(values, collectType)) return;
  const config = result?.child?.content?.config;
  if (config && Object.prototype.hasOwnProperty.call(config, 'timeout')) {
    delete config.timeout;
  }
};

export const normalizeScriptCollectFormFields = (fields: any[] = []) => {
  const kept = fields.filter(
    (field) => field?.name !== 'script_os' && !RESOURCE_KNOB_FIELDS.has(String(field?.name || ''))
  );
  const byName = new Map(kept.map((field) => [field.name, field]));
  const previousInterpreter = byName.get('interpreter') || {};
  const previousRunAs = byName.get('run_as') || {};
  const scriptOs = {
    name: 'script_os',
    label: '操作系统',
    label_en: 'Operating System',
    type: 'segmented',
    required: true,
    default_value: 'linux',
    description: '决定解释器白名单与执行用户。Windows 以服务账号运行。',
    options: [
      { label: 'Linux', value: 'linux' },
      { label: 'Windows', value: 'windows' }
    ],
    transform_on_edit: {
      origin_path: 'child.content.config.script_os',
      to_api: {}
    }
  };
  const interpreter = {
    ...previousInterpreter,
    name: 'interpreter',
    label: previousInterpreter.label || '解释器',
    label_en: previousInterpreter.label_en || 'Interpreter',
    type: 'select',
    required: true,
    default_value: previousInterpreter.default_value || '/bin/sh',
    description: '按操作系统从白名单选择解释器',
    options: LINUX_INTERPRETERS,
    options_by_os: {
      linux: LINUX_INTERPRETERS,
      windows: WINDOWS_INTERPRETERS
    },
    widget_props: {
      ...(previousInterpreter.widget_props || {}),
      placeholder: '选择解释器'
    },
    transform_on_edit: previousInterpreter.transform_on_edit || {
      origin_path: 'child.content.config.interpreter',
      to_api: {}
    }
  };
  const runAs = {
    ...previousRunAs,
    name: 'run_as',
    label: '执行用户',
    label_en: 'Run As',
    type: 'input',
    required: false,
    os_driven: true,
    rules: [],
    description: '填写采集端已有用户。',
    description_en: 'Enter an existing user on the collector.',
    tooltip:
      '留空则跟随采集进程的用户运行，一般为 root。填写后按采集端已有用户运行，平台不会创建账号。用户不存在或没有权限时，仅这条脚本失败。',
    tooltip_en:
      'Leave empty to run as the collector process user, typically root. A specified value runs as that existing user on the collector. The platform does not create accounts. If the user does not exist or lacks permission, only this script fails.',
    widget_props: {
      ...(previousRunAs.widget_props || {}),
      placeholder: '留空按采集进程运行'
    },
    transform_on_edit: previousRunAs.transform_on_edit || {
      origin_path: 'child.content.config.run_as',
      to_api: {}
    }
  };
  delete runAs.default_value;
  const rest = kept
    .filter(
      (field) =>
        field.name !== 'interpreter' &&
        field.name !== 'run_as' &&
        field.name !== 'timeout'
    )
    .map((field) => {
      if (field?.name !== 'script') return field;
      return {
        ...field,
        transform_on_edit: field.transform_on_edit || {
          origin_path: 'child.content.config.script',
          to_api: {}
        }
      };
    });
  return [scriptOs, interpreter, runAs, ...rest];
};

export const ScriptIntervalField: React.FC<{
  intervalField?: Record<string, any>;
  mode?: string;
}> = ({ intervalField, mode }) => {
  const { t } = useTranslation();
  const intervalLocked =
    mode === 'edit' && intervalField?.editable === false;
  const intervalHint = collectionHintText(
    resolveCollectionFieldHint(
      'interval',
      {
        guideShort: intervalField?.guide_short,
        tooltip: intervalField?.tooltip,
        description: intervalField?.description
      },
      {
        intervalIntro: t(
          'monitor.integrations.intervalEmptyIntro',
          '监控数据的采集时间间隔，单位为秒。'
        ),
        intervalSupplement: t(
          'monitor.integrations.intervalRelationSupplement',
          '指标采集的时间间隔。建议不大于告警策略的汇聚周期，否则单个汇聚窗口内的样本可能不足。该参数与告警策略的检测频率相互独立。'
        ),
        timeoutSupplement: '',
        nodeHint: ''
      }
    )
  );
  const timeoutHint = t(
    'monitor.integrations.scriptTimeoutFollowsInterval',
    '脚本超时 = 采集间隔 − 1 秒'
  );

  return (
    <div className="mb-3 inline-block" style={{ width: SCRIPT_INTERVAL_WIDTH }}>
      <Form.Item
        className="mb-0"
        name="interval"
        required
        label={
          <span className="inline-flex items-center">
            {intervalField?.label || t('monitor.integrations.interval', '采集间隔')}
            <FieldGuideTip
              title={t('monitor.integrations.fieldGuideTip', '填写说明')}
              short={[intervalHint, timeoutHint].filter(Boolean).join('\n')}
            />
          </span>
        }
        rules={[
          { required: true, message: t('common.required') },
          {
            validator: async (_, value) => {
              const seconds = parseScriptDurationSeconds(value);
              if (seconds == null) {
                return;
              }
              if (seconds < SCRIPT_MIN_INTERVAL_SECONDS) {
                throw new Error(
                  t(
                    'monitor.integrations.intervalMin60',
                    '采集间隔不能小于 10 秒'
                  )
                );
              }
            }
          }
        ]}
        initialValue={intervalField?.default_value ?? SCRIPT_MISSING_INTERVAL_SECONDS}
      >
        <InputNumber
          min={SCRIPT_MIN_INTERVAL_SECONDS}
          precision={0}
          disabled={intervalLocked}
          addonAfter={intervalField?.widget_props?.addonAfter || 's'}
          placeholder={
            intervalField?.widget_props?.placeholder ||
            t('monitor.integrations.interval', '间隔')
          }
          className="align-middle"
          style={{ width: SCRIPT_INTERVAL_WIDTH }}
        />
      </Form.Item>
    </div>
  );
};

/** Windows 清空执行用户。Linux 不补默认值，留空表示按采集进程用户运行。 */
export const syncScriptRunAsForOs = (form: FormInstance, os: string) => {
  if (os === 'windows') {
    form.setFields([{ name: 'run_as', value: '', errors: [] }]);
    return;
  }
  const current = String(form.getFieldValue('run_as') || '').trim();
  form.setFields([{ name: 'run_as', value: current, errors: [] }]);
};

export const ScriptOsSegmented: React.FC<{
  value?: string;
  onChange?: (value: string) => void;
  disabled?: boolean;
  options?: { label: string; value: string }[];
}> = ({ value, onChange, disabled, options }) => {
  const form = Form.useFormInstance();
  return (
    <Segmented
      disabled={disabled}
      value={value}
      options={options || [
        { label: 'Linux', value: 'linux' },
        { label: 'Windows', value: 'windows' }
      ]}
      onChange={(next) => {
        const os = String(next);
        syncScriptRunAsForOs(form, os);
        onChange?.(os);
        const interpreters = interpretersForOs(os);
        const current = String(form.getFieldValue('interpreter') || '');
        if (!interpreters.some((item) => item.value === current)) {
          form.setFieldValue('interpreter', interpreters[0].value);
        }
      }}
    />
  );
};

export const ScriptInterpreterSelect: React.FC<{
  value?: string;
  onChange?: (value: string) => void;
  disabled?: boolean;
  style?: React.CSSProperties;
  placeholder?: string;
}> = ({ value, onChange, disabled, style, placeholder }) => {
  const form = Form.useFormInstance();
  const os = Form.useWatch('script_os');
  const list = interpretersForOs(os);
  const allowed = !value || list.some((item) => item.value === value);
  const fallback = list[0]?.value;
  const osReady = os === 'linux' || os === 'windows';
  let displayValue = value;
  if (!allowed) {
    displayValue = osReady ? fallback : undefined;
  }
  React.useEffect(() => {
    if (!osReady || !value || allowed || !fallback) return;
    form.setFieldValue('interpreter', fallback);
  }, [allowed, fallback, form, osReady, value]);
  return (
    <Select
      showSearch
      optionFilterProp="label"
      disabled={disabled}
      style={style}
      value={displayValue}
      options={list}
      placeholder={placeholder || '选择解释器'}
      onChange={onChange}
    />
  );
};

export const ScriptWindowsRunAsBanner: React.FC = () => {
  const { t } = useTranslation();
  const os = Form.useWatch('script_os');
  if (os !== 'windows') return null;
  return (
    <Alert
      message={t(
        'monitor.integrations.runAsWindowsHelper',
        'Windows 以服务账号运行，执行用户不可修改'
      )}
      type="info"
      showIcon={false}
      className="mb-2 max-w-[640px] !border-[var(--color-border-2)] !bg-[var(--color-fill-2)] !text-[var(--color-text-1)] text-xs"
    />
  );
};

export const ScriptRunAsInput: React.FC<{
  value?: string;
  onChange?: (event: React.ChangeEvent<HTMLInputElement>) => void;
  disabled?: boolean;
  style?: React.CSSProperties;
  placeholder?: string;
}> = ({ value, onChange, disabled, style, placeholder }) => {
  const os = Form.useWatch('script_os');
  const windows = os === 'windows';
  return (
    <Input
      disabled={Boolean(disabled || windows)}
      style={style}
      value={windows ? '' : value}
      placeholder={windows ? '服务账号' : placeholder || '留空按采集进程运行'}
      onChange={windows ? undefined : onChange}
    />
  );
};

const applyScriptDemoToForm = (form: FormInstance, id: ScriptDemoId) => {
  const os = String(form.getFieldValue('script_os') || 'linux');
  const demo = resolveScriptCollectDemo(id, os);
  form.setFieldsValue({
    script_os: demo.os,
    interpreter: demo.interpreter,
    script: demo.body
  });
  syncScriptRunAsForOs(form, demo.os);
  void form.validateFields(['script']).catch(() => undefined);
};

export const ScriptBodyEditor: React.FC<{
  value?: string;
  onChange?: (value: string) => void;
  readOnly?: boolean;
  placeholder?: string;
  height?: string;
}> = ({ value, onChange, readOnly, placeholder, height }) => {
  const { t } = useTranslation();
  const form = Form.useFormInstance();
  const os = Form.useWatch('script_os');
  const interpreter = String(Form.useWatch('interpreter') || '');
  const langTabs = languageTabsForOs(os);
  const activeLangTab = langTabFromInterpreter(interpreter, os);
  const mode = editorModeFromInterpreter(interpreter);
  const activeDemoId = matchingScriptDemoId(value, os);

  const handleDemoClick = (id: ScriptDemoId) => {
    if (readOnly) return;
    const current = String(form.getFieldValue('script') || value || '').replace(/\s+$/, '');
    const next = resolveScriptCollectDemo(id, form.getFieldValue('script_os'));
    if (!current || current === next.body.replace(/\s+$/, '')) {
      applyScriptDemoToForm(form, id);
      return;
    }
    Modal.confirm({
      title: t('monitor.integrations.scriptDemoOverwriteTitle', '覆盖当前脚本？'),
      content: t(
        'monitor.integrations.scriptDemoOverwriteContent',
        '插入该示例将覆盖编辑区已有内容。'
      ),
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      onOk: () => applyScriptDemoToForm(form, id)
    });
  };

  const handleLangTab = (tab: string) => {
    if (readOnly) return;
    form.setFieldValue(
      'interpreter',
      interpreterForLangTab(tab as ScriptLangTab, os, interpreter)
    );
  };

  return (
    <div style={{ maxWidth: 640 }} className="w-full">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <Tag className="m-0">{t('monitor.integrations.scriptDemoBadge', '示例脚本')}</Tag>
        <span className="text-xs text-[var(--color-text-3)]">
          {t(
            'monitor.integrations.scriptDemoHint',
            '可插入编辑区的示例，插入后可按需修改。'
          )}
        </span>
      </div>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        {SCRIPT_COLLECT_DEMO_BUTTONS.map((item) => (
          <Button
            key={item.id}
            size="small"
            type={activeDemoId === item.id ? 'primary' : 'default'}
            disabled={Boolean(readOnly)}
            onClick={() => handleDemoClick(item.id)}
          >
            {t(item.labelKey, item.defaultLabel)}
          </Button>
        ))}
      </div>
      <div className="overflow-hidden rounded-md">
        <div className="border-b border-[#1e1e1e] bg-[#2d2d30] px-3">
          <Tabs
            size="small"
            activeKey={activeLangTab}
            onChange={handleLangTab}
            items={langTabs.map((tab) => ({
              key: tab.key,
              label: tab.label,
              disabled: Boolean(readOnly)
            }))}
            tabBarStyle={{ marginBottom: 0 }}
            className="script-collect-lang-tabs [&_.ant-tabs-nav]:mb-0 [&_.ant-tabs-nav::before]:border-transparent [&_.ant-tabs-tab]:text-[#9d9d9d] [&_.ant-tabs-tab-active_.ant-tabs-tab-btn]:text-white [&_.ant-tabs-tab-btn]:text-[12px] [&_.ant-tabs-ink-bar]:bg-[var(--color-primary)]"
          />
        </div>
        <CodeEditor
          mode={mode}
          theme="monokai"
          height={height || '200px'}
          width="100%"
          value={value}
          onChange={onChange}
          placeholder={placeholder}
          headerOptions={{ copy: true, fullscreen: true }}
          readOnly={Boolean(readOnly)}
        />
      </div>
    </div>
  );
};
