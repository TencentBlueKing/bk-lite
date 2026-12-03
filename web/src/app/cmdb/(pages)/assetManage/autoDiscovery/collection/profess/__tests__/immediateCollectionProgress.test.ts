import { describe, expect, it } from 'vitest';

import {
  collectNodeLabel,
  collectTargetLabel,
  errorCodeText,
  executionRecords,
  progressNoteKey,
  progressSteps,
  progressStatus,
  unwrapImmediateRun,
  uploadChannels,
} from '../immediateCollectionProgress';

const run = {
  id: 'run-4',
  stage: 'collect',
  round_key: 'round-a',
  operator: 'admin',
  started_at: '2026-12-03T10:00:00+08:00',
  finished_at: '',
  error_stage: '',
  error_code: '',
  logs: [
    {
      time: '2026-12-03T10:00:00+08:00',
      stage: 'dispatch',
      result: '采集器已确认接收本次执行指令',
      error_code: '',
      target: '',
      channel: '',
    },
  ],
};

describe('immediate collection progress', () => {
  it('unwraps the collect_run envelope and keeps an open run on 资源采集', () => {
    const parsed = unwrapImmediateRun({ result: true, data: run, message: '' });

    expect(parsed?.id).toBe('run-4');
    expect(progressStatus(parsed)).toBe('running');
    expect(progressSteps(parsed).map((step) => step.visual)).toEqual([
      'done',
      'current',
      'pending',
      'pending',
      'pending',
    ]);
    expect(progressNoteKey(parsed, 'vm')).toBe('collect');
    expect(executionRecords(parsed).map((row) => [row.id, row.visual, row.detail])).toEqual([
      ['dispatch', 'done', '采集器已确认接收本次执行指令'],
      ['collect', 'current', ''],
      ['upload', 'pending', ''],
      ['sync', 'pending', ''],
    ]);
  });

  it('stops a failed upload on that step and keeps the channel result', () => {
    const failed = {
      ...run,
      stage: 'failed',
      finished_at: '2026-12-03T10:01:00+08:00',
      error_stage: 'upload',
      error_code: 'channel_upload_failed',
      logs: [
        ...run.logs,
        {
          time: '2026-12-03T10:01:00+08:00',
          stage: 'upload',
          result: '通道上报失败',
          error_code: 'channel_upload_failed',
          target: '10.10.16.254',
          channel: 'device',
        },
      ],
    };

    expect(progressSteps(failed).map((step) => step.visual)).toEqual([
      'done',
      'done',
      'failed',
      'pending',
      'pending',
    ]);
    expect(uploadChannels(failed)).toEqual([
      { channel: 'device', result: '通道上报失败', errorCode: 'channel_upload_failed' },
    ]);
    expect(errorCodeText('channel_upload_failed')).toBe('数据上报失败');
  });

  it('reads the target and node without credential fields', () => {
    const task = {
      params: { host: '10.10.16.254', port: 443, password: 'secret-value' },
      access_point: [{ id: 'node-1', name: 'Collector-01' }],
    };

    expect(collectTargetLabel(task)).toBe('10.10.16.254:443');
    expect(collectNodeLabel(task)).toBe('Collector-01');
    expect(collectTargetLabel(task)).not.toContain('secret-value');
  });

  it('uses the bound instance address and the credential port', () => {
    const task = {
      instances: [{ inst_name: 'VMware vCenter Server', ip_addr: '10.10.16.254' }],
      credential: [{ port: 443, password: 'secret-value', username: 'collector' }],
      access_point: [{ name: 'Collector-01' }],
    };

    expect(collectTargetLabel(task)).toBe('10.10.16.254:443');
    expect(collectTargetLabel(task)).not.toContain('secret-value');
    expect(collectTargetLabel(task)).not.toContain('collector');
  });

  it('uses the config-file wording once the result has reached CMDB', () => {
    expect(progressNoteKey({ ...run, stage: 'upload' }, 'config_file')).toBe('configUpload');
    expect(progressStatus({ ...run, stage: 'finished', finished_at: '2026-12-03T10:02:00+08:00' })).toBe('done');
  });
});
