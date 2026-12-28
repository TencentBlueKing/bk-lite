import React from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Form, type FormInstance } from 'antd';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import zh from '@/app/monitor/locales/zh.json';
import AlertDurationFields from '../alertDurationFields';
import BasicInfoForm from '../basicInfoForm';
import MetricDefinitionForm from '../metricDefinitionForm';
import { GroupRuleNoticeHint } from '../groupRuleLinks';
import MetricOperandRow from '../metricOperandRow';
import NotificationForm from '../notificationForm';

vi.mock('@/app/monitor/hooks/integration/common/getObjectConfig', () => ({
  useObjectConfigInfo: () => ({
    getGroupIds: () => ({ list: ['instance_id'] })
  })
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string) => {
      const value = key.split('.').reduce<unknown>((current, segment) => {
        if (!current || typeof current !== 'object') return undefined;
        return (current as Record<string, unknown>)[segment];
      }, zh);
      return typeof value === 'string' ? value : fallback || key;
    }
  })
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ groupTree: [] })
}));

afterEach(cleanup);

beforeEach(() => {
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn()
  });
});

const events = zh.monitor.events;

describe('策略字段提示', () => {
  it('单策略检测频率展示执行间隔说明；策略组锁定时只保留原锁定句', () => {
    const { rerender } = render(
      <Form>
        <BasicInfoForm
          source={{ type: 'instance', values: [] }}
          unit="min"
          onOpenInstModal={() => undefined}
          onUnitChange={() => undefined}
          isTrap={() => false}
        />
      </Form>
    );
    expect(screen.getByText(events.scheduleTip)).toBeTruthy();

    rerender(
      <Form>
        <BasicInfoForm
          source={{ type: 'instance', values: [] }}
          unit="min"
          groupLocked
          onOpenInstModal={() => undefined}
          onUnitChange={() => undefined}
          isTrap={() => false}
        />
      </Form>
    );
    expect(screen.getByText('检测频率在策略组上设置，这里保持原值。')).toBeTruthy();
    expect(screen.queryByText(events.scheduleTip)).toBeNull();
    expect(screen.queryByRole('button', { name: '去策略组修改' })).toBeNull();
    expect(screen.queryByRole('button', { name: '去管理成员' })).toBeNull();
  });

  it('触发条件、自动恢复和恢复阈值展示说明，占位文字仍在', () => {
    render(
      <Form>
        <AlertDurationFields
          allowedRecoveryMethods={[{ value: '>', label: '>' }]}
          recoveryThresholdUnitLabel="%"
          recoveryThreshold={{ method: '>', value: null }}
          noDataAlert={null}
          nodataUnit="min"
          noDataRecovery={null}
          noDataRecoveryUnit="min"
          noDataAlertLevel="none"
          noDataAlertName=""
          onNoDataAlertChange={() => undefined}
          onNodataUnitChange={() => undefined}
          onNoDataRecoveryChange={() => undefined}
          onNodataRecoveryUnitChange={() => undefined}
          onNoDataAlertLevelChange={() => undefined}
          onNoDataAlertNameChange={() => undefined}
        />
      </Form>
    );

    expect(screen.getByText(events.triggerCountTip)).toBeTruthy();
    expect(screen.getByText(events.recoveryConditionTip)).toBeTruthy();
    expect(screen.getByText(events.recoveryThresholdTip)).toBeTruthy();
    expect(screen.getByPlaceholderText(events.recoveryThresholdPlaceholder)).toBeTruthy();
    expect(screen.getByText(events.noDataAlertTip)).toBeTruthy();
  });

  it('自动恢复输入框可以清空，空值在保存时按现有表达式写成 0', async () => {
    const user = userEvent.setup();
    let recovery: number | null | undefined = 5;
    const Harness = () => {
      const [form] = Form.useForm();
      return (
        <Form
          form={form}
          initialValues={{ trigger_count: 1, recovery_condition: 5 }}
          onValuesChange={(_, values) => {
            recovery = values.recovery_condition;
          }}
        >
          <AlertDurationFields
            allowedRecoveryMethods={[{ value: '>', label: '>' }]}
            recoveryThresholdUnitLabel="%"
            noDataAlert={null}
            nodataUnit="min"
            noDataRecovery={null}
            noDataRecoveryUnit="min"
            noDataAlertLevel="none"
            noDataAlertName=""
            onNoDataAlertChange={() => undefined}
            onNodataUnitChange={() => undefined}
            onNoDataRecoveryChange={() => undefined}
            onNodataRecoveryUnitChange={() => undefined}
            onNoDataAlertLevelChange={() => undefined}
            onNoDataAlertNameChange={() => undefined}
          />
        </Form>
      );
    };
    render(<Harness />);
    const recoveryInput = screen.getAllByRole('spinbutton')[1];
    await user.clear(recoveryInput);
    expect(recovery == null || recovery === ('' as unknown as number)).toBe(true);
    const saved = recovery || 0;
    expect(saved).toBe(0);
  });

  it('分组维度和条件维度的说明直接出现在指标行上', () => {
    render(
      <MetricOperandRow
        row={{
          ref: 'a',
          metricId: null,
          filters: [],
          groupAlgorithm: 'avg',
          groupBy: []
        }}
        metricOptions={[]}
        metricsLoading={false}
        groupMethodOptions={[]}
        conditionMethodOptions={[]}
        labelOptions={[]}
        showDimension
        dimensionOptions={[]}
        canDelete={false}
        onMetricChange={() => undefined}
        onGroupAlgorithmChange={() => undefined}
        onGroupByChange={() => undefined}
        onFilterChange={() => undefined}
        onFilterRemove={() => undefined}
        onFilterAdd={() => undefined}
      />
    );

    expect(screen.getByText(events.groupDimensionTip)).toBeTruthy();
    expect(screen.getByText(events.conditionDimensionTip)).toBeTruthy();
    expect(screen.queryByText('多个条件之间为AND关系')).toBeNull();
  });

  it('汇聚周期和汇聚方式在原说明后展示补强句', () => {
    const Harness = () => {
      const [form] = Form.useForm();
      return (
        <Form form={form}>
          <MetricDefinitionForm
            form={form}
            pluginList={[]}
            metricsLoading={false}
            period={5}
            periodUnit="min"
            originMetricData={[]}
            monitorName="Host"
            metricRows={[
              {
                ref: 'a',
                metricId: null,
                filters: [],
                groupAlgorithm: 'avg',
                groupBy: ['instance_id']
              }
            ]}
            metricExpressionMode="single"
            resultName=""
            expression=""
            resultUnit={null}
            labelsByRef={{}}
            groupedUnitOptions={[]}
            unitList={[]}
            onCollectTypeChange={() => undefined}
            onMetricRowsChange={() => undefined}
            onResultNameChange={() => undefined}
            onExpressionChange={() => undefined}
            onResultUnitChange={() => undefined}
            onPeriodChange={() => undefined}
            onPeriodUnitChange={() => undefined}
            onAlgorithmChange={() => undefined}
            isTrap={() => false}
          />
        </Form>
      );
    };
    render(<Harness />);
    expect(screen.getByText(events.convergenceCycleTip)).toBeTruthy();
    expect(screen.getByText(events.convergenceMethodTip)).toBeTruthy();
    expect(events.convergenceCycleTip).toContain('建议不小于采集间隔');
    expect(events.convergenceMethodTip).toContain('最新值仅取窗口内最后一个样本');
  });

  it('只有组内规则页给频率、通知和实例范围加链接，组织、单策略和模板不加', async () => {
    const user = userEvent.setup();
    const onEditGroupSchedule = vi.fn();
    const onEditGroupMembers = vi.fn();
    const onEditNotice = vi.fn();
    const { rerender } = render(
      <Form>
        <BasicInfoForm
          source={{ type: 'instance', values: [] }}
          unit="min"
          onOpenInstModal={() => undefined}
          onUnitChange={() => undefined}
          isTrap={() => false}
        />
      </Form>
    );
    expect(screen.queryByRole('button', { name: '去策略组修改' })).toBeNull();
    expect(screen.queryByRole('button', { name: '去管理成员' })).toBeNull();

    rerender(
      <Form>
        <BasicInfoForm
          source={{ type: 'instance', values: ['web-1'] }}
          unit="min"
          groupLocked
          onOpenInstModal={() => undefined}
          onUnitChange={() => undefined}
          isTrap={() => false}
          onEditGroupSchedule={onEditGroupSchedule}
          onEditGroupMembers={onEditGroupMembers}
        />
        <GroupRuleNoticeHint onEdit={onEditNotice} />
      </Form>
    );

    expect(screen.getByText('检测频率在策略组上设置，这里保持原值。')).toBeTruthy();
    expect(screen.getByText('实例范围由策略组的成员决定。')).toBeTruthy();
    expect(screen.getByText('通知和处理人在策略组上设置，保存这条规则不会改它们。')).toBeTruthy();
    const organization = screen.getByText('组织跟策略组走，这里不能改。');
    expect(organization.closest('button')).toBeNull();
    expect(organization.parentElement?.querySelector('button')).toBeNull();

    const scheduleLinks = screen.getAllByRole('button', { name: '去策略组修改' });
    expect(scheduleLinks).toHaveLength(2);
    await user.click(scheduleLinks[0]);
    expect(onEditGroupSchedule).toHaveBeenCalledTimes(1);
    await user.click(scheduleLinks[1]);
    expect(onEditNotice).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole('button', { name: '去管理成员' }));
    expect(onEditGroupMembers).toHaveBeenCalledTimes(1);
  });

  it('已保存指标的选中框显示展示名，下拉同时保留原始名，分组保持原标签', async () => {
    const user = userEvent.setup();
    render(
      <MetricOperandRow
        row={{
          ref: 'a',
          metricId: 7,
          metricName: 'http_node_success_rate',
          metricLabel: '单点成功率（%）',
          filters: [],
          groupAlgorithm: 'avg',
          groupBy: ['instance_id', 'agent_id']
        }}
        metricOptions={[
          {
            label: '网站',
            title: 'website',
            options: [
              {
                value: 'http_node_success_rate',
                name: 'http_node_success_rate',
                displayLabel: '单点成功率（%）'
              }
            ]
          }
        ]}
        metricsLoading={false}
        groupMethodOptions={[{ label: 'avg by', value: 'avg' }]}
        conditionMethodOptions={[]}
        labelOptions={[]}
        showDimension
        dimensionOptions={[
          { label: 'instance_id', value: 'instance_id' },
          { label: 'agent_id', value: 'agent_id' }
        ]}
        canDelete={false}
        onMetricChange={() => undefined}
        onGroupAlgorithmChange={() => undefined}
        onGroupByChange={() => undefined}
        onFilterChange={() => undefined}
        onFilterRemove={() => undefined}
        onFilterAdd={() => undefined}
      />
    );

    const metricSelect = screen.getAllByRole('combobox')[0];
    const metricField = metricSelect.closest('.ant-select');
    expect(metricField?.textContent || '').toContain('单点成功率（%）');
    expect(metricField?.textContent || '').not.toContain('http_node_success_rate');
    const selectedTags = Array.from(
      document.querySelectorAll('.ant-select-selection-item')
    ).map((item) => item.textContent || '');
    expect(selectedTags).toEqual(
      expect.arrayContaining(['instance_id', 'agent_id'])
    );
    expect(screen.queryByText('实例')).toBeNull();
    expect(screen.queryByText('探针')).toBeNull();

    await user.click(metricSelect);
    await waitFor(() => {
      const dropdownOption = document.querySelector('.ant-select-item-option');
      expect(dropdownOption?.textContent || '').toContain('单点成功率（%）');
      expect(dropdownOption?.textContent || '').toContain('http_node_success_rate');
    });
  });

  it('目录还没挂上时，选中框仍用已解析的展示名', () => {
    render(
      <MetricOperandRow
        row={{
          ref: 'a',
          metricId: 7,
          metricName: 'http_node_success_rate',
          metricLabel: '单点成功率（%）',
          filters: [],
          groupAlgorithm: 'avg',
          groupBy: []
        }}
        metricOptions={[]}
        metricsLoading={false}
        groupMethodOptions={[]}
        conditionMethodOptions={[]}
        labelOptions={[]}
        showDimension={false}
        dimensionOptions={[]}
        canDelete={false}
        onMetricChange={() => undefined}
        onGroupAlgorithmChange={() => undefined}
        onGroupByChange={() => undefined}
        onFilterChange={() => undefined}
        onFilterRemove={() => undefined}
        onFilterAdd={() => undefined}
      />
    );

    const metricField = screen.getAllByRole('combobox')[0].closest('.ant-select');
    expect(metricField?.textContent || '').toContain('单点成功率（%）');
    expect(metricField?.textContent || '').not.toContain('http_node_success_rate');
  });

  it('仅选告警中心时隐藏通知人，切回邮件时重新带入处理人', async () => {
    const user = userEvent.setup();
    const ref = React.createRef<FormInstance>();
    const { container } = render(
      <Form ref={ref} initialValues={{ notice: true, notice_type_ids: [1], handlers: ['u1'] }}>
        <NotificationForm
          channelList={[
            { id: 1, channel_type: 'email', name: '运维邮箱' },
            { id: 2, channel_type: 'nats', name: '告警中心通道' },
            { id: 3, channel_type: 'custom_local', name: '自定义渠道' }
          ]}
          userList={[{ id: 'u1', username: 'operator' }]}
          onLinkToSystemManage={() => undefined}
        />
      </Form>
    );
    expect(await screen.findByText('custom_local')).toBeTruthy();
    expect(container.querySelector('.icon-jiqiren3')).toBeTruthy();
    await waitFor(() => expect(ref.current?.getFieldValue('notice_users')).toEqual(['u1']));
    await user.click(screen.getByText('告警中心通道'));
    await user.click(screen.getByText('运维邮箱'));
    expect(screen.queryByText(events.notifier)).toBeNull();
    expect(ref.current?.getFieldValue('notice_users')).toEqual([]);
    await user.click(screen.getByText('运维邮箱'));
    await waitFor(() => expect(ref.current?.getFieldValue('notice_users')).toEqual(['u1']));
  });

  it('处理人说明出现在通知配置之外', () => {
    render(
      <Form>
        <NotificationForm
          channelList={[]}
          userList={[]}
          onLinkToSystemManage={() => undefined}
        />
      </Form>
    );
    expect(screen.getByText(events.handlerTip)).toBeTruthy();
  });
});
