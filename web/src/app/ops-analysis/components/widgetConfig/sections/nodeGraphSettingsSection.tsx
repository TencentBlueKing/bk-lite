import React from 'react';
import { Form, Select } from 'antd';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import { DataFieldsTitle, RequiredChartField } from './chartRoleLabel';

interface NodeGraphSettingsSectionProps {
  t: (key: string) => string;
  sectionTitle?: string;
  selectedDataSource?: DatasourceItem;
  fieldOptions: Array<{ label: React.ReactNode; value: string }>;
  valueFieldOptions: Array<{ label: React.ReactNode; value: string }>;
  loadingFields?: boolean;
  onRefreshFields?: () => void;
}

export const NodeGraphSettingsSection: React.FC<NodeGraphSettingsSectionProps> = ({
  t,
  sectionTitle,
  selectedDataSource,
  fieldOptions,
  valueFieldOptions,
  loadingFields = false,
  onRefreshFields,
}) => {
  const identityMode = Form.useWatch('nodeGraphIdentityMode') || 'ip';
  const resolvedSectionTitle =
    sectionTitle !== undefined
      ? sectionTitle
      : t('topology.nodeConfig.dataSettings');

  return (
    <div className="mb-6">
      <div className="mb-6">
        {resolvedSectionTitle ? (
          <div className="font-medium mb-4">{resolvedSectionTitle}</div>
        ) : null}

        {!selectedDataSource ? (
          <div className="text-center py-4 text-xs text-(--color-text-3)">
            {t('topology.nodeConfig.selectDataSourceFirst')}
          </div>
        ) : null}

        <Form.Item
          label={t('topology.nodeConfig.nodeGraphIdentity')}
          name="nodeGraphIdentityMode"
          initialValue="ip"
          rules={[{ required: true }]}
        >
          <Select
            options={[
              {
                label: t('topology.nodeConfig.nodeGraphIdentityIp'),
                value: 'ip',
              },
              {
                label: t('topology.nodeConfig.nodeGraphIdentityService'),
                value: 'service',
              },
            ]}
          />
        </Form.Item>

        <DataFieldsTitle
          t={t}
          loading={loadingFields}
          disabled={!selectedDataSource}
          onRefresh={onRefreshFields}
        />

        {[
          'nodeGraphSourceField',
          'nodeGraphTargetField',
          ...(identityMode === 'service' ? ['nodeGraphTargetPortField'] : []),
          'nodeGraphValueField',
        ].map((name) => (
          <RequiredChartField
            key={name}
            t={t}
            name={name}
            label={t(`topology.nodeConfig.${name}`)}
            options={name === 'nodeGraphValueField' ? valueFieldOptions : fieldOptions}
            disabled={!selectedDataSource}
          />
        ))}
      </div>
    </div>
  );
};
