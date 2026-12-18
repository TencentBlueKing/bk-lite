import { describe, expect, it, vi } from 'vitest';
import { MetricItem } from '@/app/monitor/types';
import {
  buildMetricExpressionPreviewPayload,
  createMetricRow,
} from '../formulaExpressionUtils';
import {
  GROUP_RULE_UNSAVED_MESSAGE,
  buildPolicyGroupFocusUrl,
  confirmLeaveGroupRule,
  readPolicyGroupFocus,
  stripPolicyGroupFocus,
} from '../groupRuleLinks';
import {
  buildMetricSelectGroups,
  buildMetricSelectOption,
  policyPeriodToSeconds,
  pruneNoticeUsers,
  scheduleNumberForUnit,
  seedNoticeUsersFromHandlers,
} from '../strategyDetailUtils';

describe('策略处理人候选', () => {
  it('组织变更后剔除越界处理人', () => {
    expect(
      pruneNoticeUsers([1, 2, 'alice'], [
        { id: 1, username: 'bob' },
        { id: 9, username: 'alice' },
      ])
    ).toEqual([1, 'alice']);
  });

  it('通知人为空且处理人非空时带入处理人，已有通知人或空处理人不补', () => {
    expect(seedNoticeUsersFromHandlers([], [7, 8])).toEqual([7, 8]);
    expect(seedNoticeUsersFromHandlers([3], [7, 8])).toBeNull();
    expect(seedNoticeUsersFromHandlers([], [])).toBeNull();
  });
});

describe('策略周期秒', () => {
  it('秒按原值换算，未知单位不算秒', () => {
    expect(policyPeriodToSeconds('sec', 15)).toBe(15);
    expect(policyPeriodToSeconds('min', 5)).toBe(300);
    expect(policyPeriodToSeconds('week', 1)).toBeNull();
  });

  it('换单位后落到该单位范围外就清空，不改成下限', () => {
    expect(scheduleNumberForUnit(5, 'sec')).toBeNull();
    expect(scheduleNumberForUnit(15, 'sec')).toBe(15);
    expect(scheduleNumberForUnit(5, 'hour')).toBe(5);
    expect(scheduleNumberForUnit(2, 'day')).toBeNull();
  });
});

const successRate = {
  id: 7,
  metric_group: 3,
  metric_object: 1,
  name: 'http_node_success_rate',
  type: 'gauge',
  display_name: '单点成功率',
  dimensions: [],
  unit: 'percent',
  query: 'avg(probe_http_success)',
} as MetricItem;

describe('组内规则离开确认和焦点地址', () => {
  it('没有改动直接离开，有改动才用固定文案确认', () => {
    const leave = vi.fn();
    const confirm = vi.fn();
    confirmLeaveGroupRule(false, leave, confirm);
    expect(leave).toHaveBeenCalledTimes(1);
    expect(confirm).not.toHaveBeenCalled();

    leave.mockClear();
    confirmLeaveGroupRule(true, leave, confirm);
    expect(leave).not.toHaveBeenCalled();
    expect(confirm).toHaveBeenCalledWith(GROUP_RULE_UNSAVED_MESSAGE, leave);
    expect(GROUP_RULE_UNSAVED_MESSAGE).toBe(
      '这条规则还有未保存的修改，离开后不会保存。'
    );
  });

  it('焦点地址带上组内规则页，读完后去掉 focus', () => {
    expect(
      buildPolicyGroupFocusUrl({
        monitorObjId: '9',
        groupId: '3',
        focus: 'schedule',
      })
    ).toBe('/monitor/event/policy-group?objId=9&groupId=3&rules=1&focus=schedule');
    expect(
      buildPolicyGroupFocusUrl({
        monitorObjId: '9',
        groupId: '3',
        focus: 'notice',
      })
    ).toContain('focus=notice');
    expect(
      buildPolicyGroupFocusUrl({
        monitorObjId: '9',
        groupId: '3',
        focus: 'members',
      })
    ).toContain('focus=members');
    expect(readPolicyGroupFocus(new URLSearchParams('focus=notice'))).toBe('notice');
    expect(readPolicyGroupFocus(new URLSearchParams('focus=elsewhere'))).toBeNull();
    expect(
      stripPolicyGroupFocus('objId=9&groupId=3&rules=1&focus=members')
    ).toBe('/monitor/event/policy-group?objId=9&groupId=3&rules=1');
  });
});

describe('指标选中名和预览请求', () => {
  it('拨测成功率的选中名是单点成功率，单位能解析时带上', () => {
    expect(buildMetricSelectOption(successRate, []).displayLabel).toBe('单点成功率');
    expect(
      buildMetricSelectOption(successRate, [
        {
          unit_id: 'percent',
          display_unit: '%',
          unit_name: 'percent',
          description: '',
          is_standalone: false,
          system: '',
          category: '',
        },
      ]).displayLabel
    ).toBe('单点成功率（%）');
    expect(buildMetricSelectOption(successRate, []).name).toBe(
      'http_node_success_rate'
    );
  });

  it('分组 id 对不上时指标仍留在下拉里', () => {
    const groups = buildMetricSelectGroups(
      [{ id: '12' as unknown as number, name: 'web', display_name: '网站' }],
      [
        { ...successRate, metric_group: '12' as unknown as number },
        {
          ...successRate,
          id: 8,
          metric_group: 99,
          name: 'orphan_metric',
          display_name: '孤儿指标',
        },
      ]
    );
    expect(groups[0]?.child?.map((item: MetricItem) => item.name)).toEqual([
      'http_node_success_rate',
    ]);
    expect(
      groups.some((group) =>
        (group.child || []).some(
          (item: MetricItem) => item.name === 'orphan_metric'
        )
      )
    ).toBe(true);
  });

  it('指标模式预览沿用传入的分组，目录对不上就拒绝发请求', () => {
    const row = createMetricRow(0, {
      metricId: 7,
      metricName: 'http_node_success_rate',
      groupBy: ['agent_id'],
      groupAlgorithm: 'max',
    });
    const payload = buildMetricExpressionPreviewPayload({
      monitorObjId: 'website',
      source: { type: 'instance', values: ['web-1'] },
      metrics: [successRate],
      mode: 'metric',
      resultName: '',
      expression: '',
      rows: [row],
      selectedInstance: {
        instance_id: 'web-1',
        instance_id_values: ['web-1'],
      },
      period: 5,
      periodUnit: 'min',
      algorithm: 'last_over_time',
      groupAlgorithm: 'avg',
      groupBy: ['instance_id', 'agent_id'],
    });
    expect(payload?.query_condition).toMatchObject({
      type: 'metric',
      metric_id: 7,
      metric_name: 'http_node_success_rate',
    });
    expect(payload?.period).toEqual({ type: 'min', value: 5 });
    expect(payload?.algorithm).toBe('last_over_time');
    expect(payload?.group_algorithm).toBe('avg');
    expect(payload?.group_by).toEqual(['instance_id', 'agent_id']);

    expect(() =>
      buildMetricExpressionPreviewPayload({
        monitorObjId: 'website',
        source: { type: 'instance', values: ['web-1'] },
        metrics: [],
        mode: 'metric',
        resultName: '',
        expression: '',
        rows: [row],
        selectedInstance: {
          instance_id: 'web-1',
          instance_id_values: ['web-1'],
        },
        period: 5,
        periodUnit: 'min',
        algorithm: 'last_over_time',
        groupAlgorithm: 'avg',
        groupBy: ['instance_id', 'agent_id'],
      })
    ).toThrow('指标不存在或尚未加载');
  });
});
