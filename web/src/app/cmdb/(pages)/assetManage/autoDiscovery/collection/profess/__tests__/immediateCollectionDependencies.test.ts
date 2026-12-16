import { describe, expect, it } from 'vitest';
import {
  showsDependencyStatus,
  stargazerStatus,
  telegrafNodeHref,
  telegrafStatus,
} from '../immediateCollectionDependencies';
import type { ImmediateRun } from '../immediateCollectionProgress';

function run(stage: string, errorStage = ''): ImmediateRun {
  return {
    id: 'run-1',
    stage,
    round_key: '',
    operator: '',
    started_at: '',
    finished_at: '',
    error_stage: errorStage,
    error_code: '',
    logs: [],
  };
}

describe('immediate collection dependencies', () => {
  it('shows status only when dispatch or collection failed', () => {
    expect(showsDependencyStatus(run('failed', 'dispatch'))).toBe(true);
    expect(showsDependencyStatus(run('failed', 'collect'))).toBe(true);
    expect(showsDependencyStatus(run('failed', ''))).toBe(true);
    expect(showsDependencyStatus(run('failed', 'sync'))).toBe(false);
    expect(showsDependencyStatus(run('collect'))).toBe(false);
  });

  it('reads the Telegraf collector status and ignores other collectors', () => {
    expect(telegrafStatus({
      status: { collectors: [{ collector_name: 'NATS-Executor', status: 0 }, { collector_name: 'Telegraf', status: 0 }] },
    }).tone).toBe('normal');
    expect(telegrafStatus({ status: { collectors: [] } }).labelKey).toBe('node-manager.cloudregion.node.unknown');
  });

  it('reads Stargazer health separately from deployment', () => {
    expect(stargazerStatus({
      services: [{ name: 'stargazer', deployment_status: 'deployed', health_status: 'normal' }],
    }).tone).toBe('normal');
    expect(stargazerStatus({
      services: [{ name: 'stargazer', deployment_status: 'not_deployed' }],
    }).tone).toBe('muted');
  });

  it('opens the collector node and keeps the node address on the link', () => {
    expect(telegrafNodeHref('node-1', 3, '10.11.27.147')).toBe(
      '/node-manager/cloudregion/node?cloud_region_id=3&node_id=node-1&panel=status&node_ip=10.11.27.147',
    );
  });
});
