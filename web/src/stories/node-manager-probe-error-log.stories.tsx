import React, { useState } from 'react';
import type { Meta, StoryObj } from '@storybook/nextjs';
import { IntlProvider } from 'react-intl';
import ProbeErrorLogCard, {
  type ProbeErrorLogLevelFilter,
  type ProbeLogCardStatus,
  type ProbeLogGroup,
} from '@/app/node-manager/components/probe-error-log/ProbeErrorLogCard';
import zh from '@/app/node-manager/locales/zh.json';

type LocaleJson = Record<string, unknown>;

const flatten = (obj: LocaleJson, prefix = '', out: Record<string, string> = {}) => {
  Object.keys(obj).forEach((key) => {
    const value = obj[key];
    const messageKey = prefix ? `${prefix}.${key}` : key;
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      flatten(value as LocaleJson, messageKey, out);
    } else {
      out[messageKey] = String(value);
    }
  });
  return out;
};

const messages = flatten(zh as LocaleJson);

const GROUPS: ProbeLogGroup[] = [
  {
    level: 'E',
    plugin: 'outputs.nats',
    message: 'failed to write message: nats: no responders',
    count: 54,
    first_at: '2026-12-02T07:40:00Z',
    last_at: '2026-12-02T07:58:00Z',
  },
  {
    level: 'W',
    plugin: 'agent',
    message: 'plugin inputs.cpu took 1.2s',
    count: 3,
    first_at: '2026-12-02T07:41:00Z',
    last_at: '2026-12-02T07:55:00Z',
  },
];

const STATUSES: ProbeLogCardStatus[] = [
  'ready',
  'loading',
  'unsupported',
  'offline',
  'executor_stopped',
  'not_configured',
  'executor_no_response',
  'timeout',
  'no_file',
  'read_failed',
];

function ProbeLogStates({ status }: { status: ProbeLogCardStatus }) {
  const [level, setLevel] = useState<ProbeErrorLogLevelFilter>('all');
  return (
    <IntlProvider locale="zh" messages={messages}>
      <div className="mx-auto max-w-[720px] bg-[var(--color-bg-1)] p-4">
        <ProbeErrorLogCard
          status={status}
          level={level}
          onLevelChange={setLevel}
          ready={
            status === 'ready'
              ? {
                readAt: '2026-12-02T08:00:00Z',
                windowStart: '2026-12-02T07:00:00Z',
                coveredFrom: '2026-12-02T07:30:00Z',
                truncated: true,
                groups: GROUPS,
              }
              : null
          }
        />
      </div>
    </IntlProvider>
  );
}

const meta = {
  title: 'Node Manager/探针日志',
  component: ProbeLogStates,
  args: { status: 'ready' },
  argTypes: {
    status: {
      control: 'select',
      options: STATUSES,
    },
  },
} satisfies Meta<typeof ProbeLogStates>;

export default meta;

type Story = StoryObj<typeof meta>;

export const Ready: Story = {};

export const Empty: Story = {
  args: { status: 'ready' },
  render: () => (
    <IntlProvider locale="zh" messages={messages}>
      <div className="mx-auto max-w-[720px] bg-[var(--color-bg-1)] p-4">
        <ProbeErrorLogCard
          status="ready"
          level="all"
          ready={{
            readAt: '2026-12-02T08:00:00Z',
            windowStart: '2026-12-02T07:45:00Z',
            coveredFrom: '2026-12-02T07:45:00Z',
            truncated: false,
            groups: [],
          }}
        />
      </div>
    </IntlProvider>
  ),
};

export const Offline: Story = { args: { status: 'offline' } };

export const ExecutorStopped: Story = { args: { status: 'executor_stopped' } };

export const NotConfigured: Story = { args: { status: 'not_configured' } };

export const NoFile: Story = { args: { status: 'no_file' } };

export const ReadFailed: Story = { args: { status: 'read_failed' } };
