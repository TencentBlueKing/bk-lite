import React from 'react';
import { QuestionCircleOutlined, ReloadOutlined } from '@ant-design/icons';
import { Button, Form, Select, Tooltip } from 'antd';
import { ConfigSectionTitle } from '../configTitles';

export const ChartRoleLabel = ({
  text,
  tip,
}: {
  text: string;
  tip: string;
}) => (
  <span>
    {text}
    <Tooltip title={tip} styles={{ body: { maxWidth: 360 } }}>
      <QuestionCircleOutlined className="ml-1 cursor-help text-(--color-text-3)" />
    </Tooltip>
  </span>
);

type Translate = (key: string) => string;

export const DataFieldsTitle = ({
  t,
  loading = false,
  disabled = false,
  onRefresh,
}: {
  t: Translate;
  loading?: boolean;
  disabled?: boolean;
  onRefresh?: () => void;
}) => (
  <ConfigSectionTitle
    actions={(
      <Button
        type="text"
        size="small"
        icon={<ReloadOutlined aria-hidden />}
        onClick={onRefresh}
        loading={loading}
        disabled={disabled}
        className="h-6 px-1.5 text-xs text-(--color-text-3) hover:text-(--color-primary)"
      >
        {t('dashboard.refreshFields')}
      </Button>
    )}
  >
    {t('dashboard.dataFields')}
  </ConfigSectionTitle>
);

export const RequiredChartField = ({
  t,
  name,
  label,
  message = label,
  options,
  disabled,
}: {
  t: Translate;
  name: string;
  label: string;
  message?: string;
  options: Array<{ label: React.ReactNode; value: string }>;
  disabled: boolean;
}) => (
  <Form.Item
    label={<ChartRoleLabel text={label} tip={t(`dashboard.${name}Tip`)} />}
    name={name}
    rules={[{ required: true, message }]}
  >
    <Select
      placeholder={options.length ? message : t('topology.nodeConfig.clickRefreshToGetFields')}
      options={options}
      disabled={disabled}
      showSearch
      optionFilterProp="value"
    />
  </Form.Item>
);
