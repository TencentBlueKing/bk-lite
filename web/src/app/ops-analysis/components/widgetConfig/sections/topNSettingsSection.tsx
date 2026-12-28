import React from 'react';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import { DataFieldsTitle, RequiredChartField } from './chartRoleLabel';

interface TopNSettingsSectionProps {
  t: (key: string) => string;
  sectionTitle?: string;
  selectedDataSource?: DatasourceItem;
  topNLabelFieldOptions: Array<{ label: React.ReactNode; value: string }>;
  topNValueFieldOptions: Array<{ label: React.ReactNode; value: string }>;
  loadingFields?: boolean;
  onRefreshFields?: () => void;
}

export const TopNSettingsSection: React.FC<TopNSettingsSectionProps> = ({
  t,
  sectionTitle,
  selectedDataSource,
  topNLabelFieldOptions,
  topNValueFieldOptions,
  loadingFields = false,
  onRefreshFields,
}) => {
  const resolvedSectionTitle =
    sectionTitle !== undefined ? sectionTitle : t('topology.nodeConfig.dataSettings');
  const fieldSelectorDisabled = !selectedDataSource || loadingFields;

  return (
    <div>
      {resolvedSectionTitle ? (
        <div className="mb-2 flex items-center gap-2">
          <span className="text-[13px] font-semibold text-(--color-text-2)">
            {resolvedSectionTitle}
          </span>
        </div>
      ) : null}

      <DataFieldsTitle
        t={t}
        loading={loadingFields}
        disabled={!selectedDataSource}
        onRefresh={onRefreshFields}
      />

      <div>
        <RequiredChartField
          t={t}
          name="topNLabelField"
          label={t('topology.nodeConfig.displayField')}
          message={t('topology.nodeConfig.selectDisplayField')}
          options={topNLabelFieldOptions}
          disabled={fieldSelectorDisabled}
        />
        <RequiredChartField
          t={t}
          name="topNValueField"
          label={t('topology.nodeConfig.valueField')}
          message={t('topology.nodeConfig.selectValueField')}
          options={topNValueFieldOptions}
          disabled={fieldSelectorDisabled}
        />
      </div>
    </div>
  );
};
