/**
 * 共享单值配置 UI Section
 * 供仪表盘 ViewConfig 和拓扑 NodeConfPanel 复用
 */
import React from 'react';
import { Form, Switch, Tooltip } from 'antd';
import { QuestionCircleOutlined } from '@ant-design/icons';
import {
  ScalarCompareMode,
  ScalarDataFields,
  ScalarNumberSettings,
  type ScalarSettingsProps,
} from './scalarSettingsFields';

/** Switch + Tooltip 包装：透传 Form.Item 注入的 checked/onChange，同时支持 hover 提示 */
const TooltipSwitch: React.FC<{
  checked?: boolean;
  onChange?: (checked: boolean) => void;
  disabled?: boolean;
  tooltipTitle?: string;
}> = ({ checked, onChange, disabled, tooltipTitle }) => {
  const switchEl = (
    <Switch checked={checked} onChange={onChange} disabled={disabled} />
  );
  if (tooltipTitle) {
    return (
      <Tooltip title={tooltipTitle}>
        <span className="inline-flex">{switchEl}</span>
      </Tooltip>
    );
  }
  return switchEl;
};

const CompareSwitch: React.FC<{
  checked?: boolean;
  onChange?: (checked: boolean) => void;
  readonly?: boolean;
  compareAvailable: boolean;
  unavailableTip: string;
}> = ({ checked, onChange, readonly, compareAvailable, unavailableTip }) => {
  const form = Form.useFormInstance();
  return (
    <TooltipSwitch
      checked={checked}
      disabled={readonly || !compareAvailable}
      tooltipTitle={
        !readonly && !compareAvailable ? unavailableTip : undefined
      }
      onChange={(nextChecked) => {
        onChange?.(nextChecked);
        if (nextChecked && !form.getFieldValue('compareMode')) {
          form.setFieldValue('compareMode', 'percent');
        }
      }}
    />
  );
};

interface SingleValueSettingsSectionProps extends ScalarSettingsProps {
  compareAvailable: boolean;
  /** 是否只读模式 */
  readonly?: boolean;
  /** 仪表盘单值说明字段；拓扑等复用方保持关闭 */
  showDescriptionField?: boolean;
}

export function SingleValueSettingsSection(props: SingleValueSettingsSectionProps) {
  const { t, readonly = false, compareAvailable } = props;
  return (
    <div className="space-y-4">
      <ScalarDataFields {...props} kind="single" />
      <ScalarNumberSettings {...props} readonly={readonly}>
        <Form.Item
          className="min-w-0"
          label={
            <span>
              {t('dashboard.compareLabel')}
              <Tooltip title={t('dashboard.comparePreviousPeriodTip')}>
                <QuestionCircleOutlined className="ml-1 cursor-help text-[var(--color-text-3)]" />
              </Tooltip>
            </span>
          }
          name="compare"
          valuePropName="checked"
        >
          <CompareSwitch
            readonly={readonly}
            compareAvailable={compareAvailable}
            unavailableTip={t('dashboard.compareUnavailableTip')}
          />
        </Form.Item>
        <ScalarCompareMode t={t} readonly={readonly} />
      </ScalarNumberSettings>
    </div>
  );
}
