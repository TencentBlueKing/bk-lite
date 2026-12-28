import React from 'react';
import { Checkbox, Space, Spin } from 'antd';
import Collapse from '@/components/collapse';
import { SidebarToolbar } from '@/components/resizable-sidebar';
import { useTranslation } from '@/utils/i18n';
import styles from './index.module.scss';

export interface AlarmFiltersValue {
  level: string[];
  state: string[];
  alarm_source: string[];
}

export type AlarmFilterField = keyof AlarmFiltersValue;

export interface AlarmFilterOption {
  value: string;
  label: string;
  color?: string;
}

export interface AlarmFiltersProps {
  filters: AlarmFiltersValue;
  filterSource?: boolean;
  levelOptions: AlarmFilterOption[];
  stateOptions: AlarmFilterOption[];
  sourceOptions?: AlarmFilterOption[];
  sourceLoading?: boolean;
  onFilterChange: (vals: string[], field: AlarmFilterField) => void;
  clearFilters: (field: AlarmFilterField) => void;
  fill?: boolean;
}

const AlarmFilters: React.FC<AlarmFiltersProps> = ({
  filters,
  filterSource = true,
  levelOptions,
  stateOptions,
  sourceOptions = [],
  sourceLoading = false,
  onFilterChange,
  clearFilters,
  fill = false,
}) => {
  const { t } = useTranslation();

  const clearControl = (field: AlarmFilterField) => {
    const visible = filters[field].length > 0;
    return (
      <button
        type="button"
        className={`${styles.clearButton} ${visible ? '' : styles.clearHidden}`}
        aria-label={t('common.clear')}
        aria-hidden={visible ? undefined : true}
        tabIndex={visible ? 0 : -1}
        onClick={(event) => {
          event.stopPropagation();
          if (!visible) return;
          clearFilters(field);
        }}
      >
        {t('common.clear')}
      </button>
    );
  };

  const filterConfigs = [
    {
      field: 'level' as AlarmFilterField,
      title: t('alarms.level'),
      options: levelOptions,
    },
    {
      field: 'state' as AlarmFilterField,
      title: t('alarms.state'),
      options: stateOptions,
    },
  ];

  return (
    <div className={`${styles.filters} ${fill ? styles.fill : ''}`}>
      <SidebarToolbar className="mb-3 min-h-8 shrink-0">
        <h3 className="text-[15px] font-semibold text-[var(--color-text-1)]">
          {t('alarms.filterItems')}
        </h3>
      </SidebarToolbar>
      <div className={styles.filterBody}>
        {filterConfigs.map(({ field, title, options }) => (
          <div key={field}>
            <Collapse
              icon={clearControl(field)}
              title={<span>{title}</span>}
            >
              <Checkbox.Group
                className={styles.group}
                value={filters[field]}
                onChange={(vals) => onFilterChange(vals as string[], field)}
              >
                <Space direction="vertical">
                  {options.map(({ value, label, color }) => (
                    <Checkbox key={value} value={value}>
                      {color ? (
                        <span
                          className={styles.levelMark}
                          style={{ backgroundColor: color }}
                        />
                      ) : null}
                      {label}
                    </Checkbox>
                  ))}
                </Space>
              </Checkbox.Group>
            </Collapse>
          </div>
        ))}

        {filterSource ? (
          <div>
            <Collapse
              icon={clearControl('alarm_source')}
              title={<span>{t('alarms.source')}</span>}
            >
              <Spin size="small" spinning={sourceLoading}>
                <Checkbox.Group
                  className={styles.group}
                  value={filters.alarm_source}
                  onChange={(vals) =>
                    onFilterChange(vals as string[], 'alarm_source')
                  }
                >
                  <Space direction="vertical">
                    {sourceOptions.map((option) => (
                      <Checkbox key={option.value} value={option.value}>
                        {option.label}
                      </Checkbox>
                    ))}
                  </Space>
                </Checkbox.Group>
              </Spin>
            </Collapse>
          </div>
        ) : null}
      </div>
    </div>
  );
};

export default AlarmFilters;
