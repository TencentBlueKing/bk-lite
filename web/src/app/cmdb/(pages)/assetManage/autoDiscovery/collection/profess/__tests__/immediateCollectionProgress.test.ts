import { describe, expect, it } from 'vitest';

import {
  collectNodeLabel,
  collectTargetLabel,
  errorCodeText,
  executionRecords,
  visibleFailureDetail,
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
    expect(errorCodeText('channel_upload_failed')).toBe('这一通道的数据没有上报成功');
    expect(errorCodeText('TelegrafOneShotError')).toBe('');
    expect(errorCodeText('tls_handshake_failed')).toBe('握手失败');
    expect(errorCodeText('authentication_failed')).toBe('认证失败');
    expect(errorCodeText('protocol_probe_no_response')).toBe('无响应');
    expect(errorCodeText('snmp_authorization_failed')).toBe('认证失败');
    expect(errorCodeText('snmp_capability_denied')).toBe('权限不足');
    expect(errorCodeText('credential_user_or_password')).toBe('用户名或密码不正确');
    expect(errorCodeText('protocol_mismatch')).toBe('对端不是预期协议');
    expect(errorCodeText('not_a_real_code')).toBe('未能判定具体原因');
    expect(errorCodeText('aliyun_connection_failed')).toBe('未能判定具体原因');
    expect(visibleFailureDetail('指令下发失败', '节点正在执行另一次采集')).toBe('节点正在执行另一次采集');
    expect(visibleFailureDetail('成功 0 条，失败 1 条', '写入 CMDB 失败')).toBe('成功 0 条，失败 1 条。写入 CMDB 失败');
    expect(visibleFailureDetail('Traceback (most recent call last): File "x.py", line 3, in run ValueError: boom', '写入 CMDB 失败')).toBe(
      '写入 CMDB 失败',
    );
    expect(visibleFailureDetail('成功 0 条，失败 30 条。已有资产属于其他采集任务，无法自动接管', '写入 CMDB 失败')).toBe(
      '成功 0 条，失败 30 条。已有资产属于其他采集任务，无法自动接管',
    );
  });

  it('shows a stopped manual run when a scheduled collection is already running', () => {
    const stopped = {
      ...run,
      stage: 'failed',
      finished_at: '2026-12-04T19:00:00+08:00',
      error_code: 'periodic_in_progress',
      logs: [
        {
          time: '2026-12-04T19:00:00+08:00',
          stage: 'dispatch',
          result: '周期任务正在采集，本次手动执行已终止。',
          error_code: 'periodic_in_progress',
        },
      ],
    };

    expect(progressSteps(stopped).map((step) => step.visual)).toEqual([
      'done',
      'pending',
      'pending',
      'pending',
      'pending',
    ]);
    expect(progressNoteKey(stopped, 'snmp')).toBe('periodic');
    expect(progressStatus(stopped)).toBe('failed');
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

  it('opens an IP discovery task whose instances are a subnet object', () => {
    const task = {
      model_id: 'ip',
      instances: {
        subnet_uuids: ['63e4a531-b6bb-43cc-9eae-8eb8a09f795e'],
        scan_method: 'tcp',
        ports: [22, 80, 443, 3389],
      },
      params: { ip_precheck: false },
    };

    expect(collectTargetLabel(task)).toBe('1 个子网');
  });

  it('uses the config-file wording once the result has reached CMDB', () => {
    expect(progressNoteKey({ ...run, stage: 'upload' }, 'config_file')).toBe('configUpload');
    expect(progressStatus({ ...run, stage: 'finished', finished_at: '2026-12-03T10:02:00+08:00' })).toBe('done');
  });
});
