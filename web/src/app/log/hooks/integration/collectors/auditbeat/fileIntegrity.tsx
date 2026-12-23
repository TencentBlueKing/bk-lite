import React from 'react';
import { IntegrationLogInstance } from '@/app/log/types/integration';
import { TableDataItem } from '@/app/log/types';
import { useFileIntegrityAuditbeatFormItems } from '../../common/fileIntegrityAuditbeatFormItems';
import { cloneDeep } from 'lodash';
import { getAutoParams, getManualConfig, getInitTableItems, getEditParams } from '../config';

const getContent = (row: TableDataItem): Record<string, unknown> => {
  const formData = cloneDeep(row);
  return {
    paths: formData.monitor_paths || [],
    exclude_files: formData.exclude_paths || [],
    hash_types: [formData.hash_algorithm || 'sha256'],
    recursive: formData.recursive_monitor || false
  };
};

export const useAuditbeatConfig = () => {
  const commonFormItems = useFileIntegrityAuditbeatFormItems();
  const pluginConfig = {
    collector: 'Auditbeat',
    collect_type: 'file_integrity',
    icon: 'll-fileIntegrity_文件完整性监控'
  };

  return {
    getConfig: (extra: {
      dataSource?: IntegrationLogInstance[];
      mode: 'manual' | 'auto' | 'edit';
      onTableDataChange?: (data: IntegrationLogInstance[]) => void;
    }) => {
      const disabledForm = {
        monitor_paths: false
      };
      const formItems = (
        <>
          {commonFormItems.getCommonFormItems({
            disabledFormItems: disabledForm
          })}
        </>
      );
      const configs = {
        auto: {
          formItems: commonFormItems.getCommonFormItems(),
          initTableItems: getInitTableItems(pluginConfig),
          defaultForm: {
            monitor_paths: ['/etc/passwd', '/etc/shadow', '/etc/sudoers'],
            exclude_paths: [],
            hash_algorithm: 'sha256',
            recursive_monitor: false
          },
          columns: [],
          getParams: (row: IntegrationLogInstance, config: TableDataItem) =>
            getAutoParams(pluginConfig, getContent(row), config)
        },
        edit: {
          formItems,
          getDefaultForm: (formData: TableDataItem) => {
            const content = formData?.child?.content?.[0] || {};

            // 后端字段映射：paths -> monitor_paths, exclude_files -> exclude_paths
            // hash_types[0] -> hash_algorithm, recursive -> recursive_monitor
            return {
              monitor_paths: content.paths || [],
              exclude_paths: content.exclude_files || [],
              hash_algorithm: content.hash_types?.[0] || 'sha256',
              recursive_monitor: content.recursive ?? false
            };
          },
          getParams: (formData: TableDataItem, configForm: TableDataItem) =>
            getEditParams(formData, configForm, getContent)
        },
        manual: getManualConfig(formItems)
      };
      return {
        ...pluginConfig,
        ...configs[extra.mode]
      };
    }
  };
};
