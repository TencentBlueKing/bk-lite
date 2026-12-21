import { describe, expect, it } from 'vitest';
import en from '@/app/log/locales/en.json';
import zh from '@/app/log/locales/zh.json';
import {
  CollectInstanceStatus,
  formatCollectStatusLines,
  formatListCollectStatus,
  unavailableListCollectStatus
} from '../collectStatusCopy';

type Nested = Record<string, unknown>;

function flatten(nested: Nested, prefix = ''): Record<string, string> {
  const messages: Record<string, string> = {};
  Object.entries(nested).forEach(([key, value]) => {
    const messageKey = prefix ? `${prefix}.${key}` : key;
    if (value && typeof value === 'object') {
      Object.assign(messages, flatten(value as Nested, messageKey));
      return;
    }
    messages[messageKey] = String(value);
  });
  return messages;
}

function translator(messages: Record<string, string>) {
  return (
    key: string,
    _defaultMessage?: string,
    values?: Record<string, string | number>
  ) => {
    const template = messages[key] ?? key;
    if (!values) return template;
    return template.replace(/\{(\w+)\}/g, (_, name: string) =>
      String(values[name] ?? `{${name}}`)
    );
  };
}

const zhT = translator(flatten(zh as Nested));
const enT = translator(flatten(en as Nested));

const baseStatus = (): CollectInstanceStatus => ({
  config_publish: { state: 'unpublished', published_at: null },
  collector_process: {
    state: 'unknown',
    status: null,
    report_stale: false,
    removed_node_name: ''
  },
  last_log: { state: 'empty', ingested_at: null }
});

describe('collect status copy', () => {
  it('renders the three rows in Chinese from the status blocks', () => {
    const lines = formatCollectStatusLines(
      {
        config_publish: {
          state: 'published',
          published_at: '2026-12-01T03:00:00.000Z'
        },
        collector_process: {
          state: 'reported',
          status: 0,
          report_stale: true,
          removed_node_name: ''
        },
        last_log: { state: 'found', ingested_at: '2026-12-06T01:02:03.000Z' }
      },
      zhT,
      (value) => `local:${value}`
    );

    expect(lines).toEqual([
      { label: '配置发布时间', value: 'local:2026-12-01T03:00:00.000Z' },
      { label: '采集器进程状态', value: '正常（上报已过期）' },
      { label: '最后一条入库时间', value: 'local:2026-12-06T01:02:03.000Z' }
    ]);
    expect(JSON.stringify(lines)).not.toContain('已应用');
    expect(JSON.stringify(lines)).not.toContain('未应用');
  });

  it('maps publish, process, and last-log states without inferring another state', () => {
    expect(
      formatCollectStatusLines(baseStatus(), zhT).map((line) => line.value)
    ).toEqual(['未发布', '未知', '没有日志']);

    const notApplicable = baseStatus();
    notApplicable.config_publish = {
      state: 'not_applicable',
      published_at: '2026-12-01T03:00:00.000Z'
    };
    notApplicable.collector_process = {
      state: 'not_applicable',
      status: 0,
      report_stale: true,
      removed_node_name: 'edge-a'
    };
    notApplicable.last_log = { state: 'unsupported', ingested_at: null };
    expect(
      formatCollectStatusLines(notApplicable, zhT).map((line) => line.value)
    ).toEqual(['不适用', '不适用', '看不了最后一条']);

    const removed = baseStatus();
    removed.collector_process = {
      state: 'node_removed',
      status: 3,
      report_stale: true,
      removed_node_name: 'edge-a'
    };
    removed.last_log = { state: 'unavailable', ingested_at: '2026-12-06T01:02:03.000Z' };
    expect(
      formatCollectStatusLines(removed, zhT).map((line) => line.value)
    ).toEqual(['未发布', '节点已删除：edge-a', '暂时查不到']);
  });

  it('renders list cells with the process tag beside the collector', () => {
    const published = formatListCollectStatus(
      {
        config_publish: {
          state: 'published',
          published_at: '2026-12-01T03:00:00.000Z'
        },
        collector_process: {
          state: 'reported',
          status: 0,
          report_stale: true,
          removed_node_name: ''
        },
        last_log: { state: 'found', ingested_at: '2026-12-06T01:02:03.000Z' }
      },
      zhT,
      (value) => `local:${value}`
    );
    expect(published).toEqual({
      publishText: 'local:2026-12-01T03:00:00.000Z',
      processTag: { text: '正常', color: 'success' },
      processStaleText: '上报已过期',
      lastLogText: 'local:2026-12-06T01:02:03.000Z'
    });

    const removed = baseStatus();
    removed.collector_process = {
      state: 'node_removed',
      status: null,
      report_stale: false,
      removed_node_name: 'edge-a'
    };
    const removedCells = formatListCollectStatus(removed, zhT);
    expect(removedCells.processTag).toBeNull();
    expect(removedCells.processStaleText).toBeNull();
    expect(JSON.stringify(removedCells)).not.toContain('节点已删除');

    const kubernetes = baseStatus();
    kubernetes.config_publish = { state: 'not_applicable', published_at: null };
    kubernetes.collector_process = {
      state: 'not_applicable',
      status: null,
      report_stale: false,
      removed_node_name: ''
    };
    kubernetes.last_log = { state: 'unsupported', ingested_at: null };
    expect(formatListCollectStatus(kubernetes, zhT)).toMatchObject({
      publishText: '不适用',
      processTag: { text: '不适用', color: 'default' },
      lastLogText: '看不了最后一条'
    });

    const failed = baseStatus();
    failed.collector_process = {
      state: 'reported',
      status: 2,
      report_stale: false,
      removed_node_name: ''
    };
    expect(formatListCollectStatus(failed, zhT).processTag).toEqual({
      text: '异常',
      color: 'error'
    });
    expect(unavailableListCollectStatus(zhT).publishText).toBe('暂时查不到');
    expect(unavailableListCollectStatus(zhT).lastLogText).toBe('暂时查不到');
  });

  it('uses the same process words as the node list', () => {
    const words = [0, 1, 2, 3, 4, 10, 11, 12].map((status) => {
      const next = baseStatus();
      next.collector_process = {
        state: 'reported',
        status,
        report_stale: false,
        removed_node_name: ''
      };
      return formatCollectStatusLines(next, zhT)[1].value;
    });
    expect(words).toEqual([
      '正常',
      '未知',
      '异常',
      '停止',
      '未启动',
      '安装中',
      '未启动',
      '安装失败'
    ]);
  });

  it('uses the English catalog for the same states', () => {
    const lines = formatCollectStatusLines(
      {
        config_publish: { state: 'unpublished', published_at: null },
        collector_process: {
          state: 'reported',
          status: 12,
          report_stale: true,
          removed_node_name: ''
        },
        last_log: { state: 'unsupported', ingested_at: null }
      },
      enT
    );
    expect(lines.map((line) => line.value)).toEqual([
      'Unpublished',
      'Install failed (Report expired)',
      'Last log cannot be seen'
    ]);
  });
});
