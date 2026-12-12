import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Form } from 'antd';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import zh from '@/app/monitor/locales/zh.json';
import AlertDurationFields from '../alertDurationFields';
import BasicInfoForm from '../basicInfoForm';
import MetricDefinitionForm from '../metricDefinitionForm';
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
