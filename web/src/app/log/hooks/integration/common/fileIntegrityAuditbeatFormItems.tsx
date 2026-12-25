import React from 'react';
import { CollectorField } from './collectorField';
import { Select, Switch } from 'antd';
import { useTranslation } from '@/utils/i18n';

const { Option } = Select;

const useFileIntegrityAuditbeatFormItems = () => {
  const { t } = useTranslation();

  // 哈希算法选项
  const hashAlgorithmOptions = [
    { value: 'sha256', label: 'SHA256' },
    { value: 'sha1', label: 'SHA1' },
    { value: 'sha512', label: 'SHA512' },
    { value: 'md5', label: 'MD5' }
  ];

  return {
    getCommonFormItems: (
      extra: {
        disabledFormItems?: Record<string, boolean>;
        hiddenFormItems?: Record<string, boolean>;
      } = {}
    ) => {
      const { disabledFormItems = {} } = extra;

      return (
        <>
          {/* 监控路径配置区块 - 标题带*必填 */}
          <div className="font-semibold mb-[8px]">
            <span className="text-red-500 mr-[2px]">*</span>
            {t('log.integration.fileIntegrityPathConfig')}
          </div>
          <div className="text-[var(--color-text-3)] mb-[12px] text-[12px]">
            {t('log.integration.fileIntegrityPathConfigDesc')}
          </div>
          <div className="bg-[var(--color-fill-1)] rounded-md px-[20px] py-[16px] mb-[20px]">
            {/* 监控路径 */}
            <CollectorField
              name="monitor_paths"
              label={t('log.integration.fileIntegrityMonitorPaths')}
              hint={t('log.integration.fileIntegrityMonitorPathsHint')}
            >
              <Select
                mode="tags"
                placeholder={t(
                  'log.integration.fileIntegrityMonitorPathsPlaceholder'
                )}
                disabled={disabledFormItems.monitor_paths}
                suffixIcon={null}
                open={false}
              />
            </CollectorField>
            {/* 排除路径 */}
            <CollectorField
              name="exclude_paths"
              label={t('log.integration.fileIntegrityExcludePaths')}
              hint={t('log.integration.fileIntegrityExcludePathsHint')}
            >
              <Select
                mode="tags"
                placeholder={t(
                  'log.integration.fileIntegrityExcludePathsPlaceholder'
                )}
                disabled={disabledFormItems.exclude_paths}
                suffixIcon={null}
                open={false}
              />
            </CollectorField>
            {/* 哈希算法 */}
            <CollectorField
              name="hash_algorithm"
              label={t('log.integration.fileIntegrityHashAlgorithm')}
              hint={t('log.integration.fileIntegrityHashAlgorithmHint')}
            >
              <Select
                placeholder={t(
                  'log.integration.fileIntegrityHashAlgorithm'
                )}
                disabled={disabledFormItems.hash_algorithm}
              >
                {hashAlgorithmOptions.map((item) => (
                  <Option key={item.value} value={item.value}>
                    {item.label}
                  </Option>
                ))}
              </Select>
            </CollectorField>
            {/* 递归监控 */}
            <CollectorField
              name="recursive_monitor"
              label={t('log.integration.fileIntegrityRecursive')}
              hint={t('log.integration.fileIntegrityRecursiveHint')}
              valuePropName="checked"
              last
            >
              <Switch disabled={disabledFormItems.recursive_monitor} />
            </CollectorField>
          </div>
        </>
      );
    }
  };
};

export { useFileIntegrityAuditbeatFormItems };
