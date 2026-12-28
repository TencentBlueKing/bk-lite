import React from 'react';
import { CollectorField, multilineHint } from './collectorField';
import { Form, InputNumber, Select } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useVectorMultiline } from './vectorMultiline';
const { Option } = Select;

const useFileVectorFormItems = () => {
  const { t } = useTranslation();
  const multiline = useVectorMultiline('file', t);

  // 编码选项
  const encodingOptions = [
    { value: 'utf-8', label: 'UTF-8' },
    { value: 'gbk', label: 'GBK' },
    { value: 'gb2312', label: 'GB2312' },
    { value: 'utf-16le', label: 'UTF-16LE' },
    { value: 'iso-8859-1', label: 'ISO-8859-1' }
  ];

  // 读取位置选项
  const readFromOptions = [
    { value: 'beginning', label: t('log.integration.fileReadFromBeginning') },
    { value: 'end', label: t('log.integration.fileReadFromEnd') }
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
          {/* 文件路径配置区块 */}
          <div className="font-semibold mb-[8px]">
            {t('log.integration.filePathConfig')}
          </div>
          <div className="text-[var(--color-text-3)] mb-[12px]">
            {t('log.integration.filePathConfigDesc')}
          </div>
          <div className="bg-[var(--color-fill-1)] rounded-md px-[20px] py-[16px] mb-[20px]">
            {/* 日志路径 */}
            <CollectorField
              name="include"
              label={t('log.integration.filePaths')}
              hint={multilineHint(t('log.integration.filePathsHint'))}
              requiredMark="afterHint"
              rules={[{ required: true, message: t('common.required') }]}
            >
              <Select
                mode="tags"
                placeholder={t('log.integration.filePathsPlaceholder')}
                disabled={disabledFormItems.include}
                suffixIcon={null}
                open={false}
              />
            </CollectorField>
            {/* 排除路径 */}
            <CollectorField
              name="exclude"
              label={t('log.integration.fileExcludePaths')}
              hint={multilineHint(t('log.integration.fileExcludePathsHint'))}
              last
            >
              <Select
                mode="tags"
                placeholder={t(
                  'log.integration.fileExcludePathsPlaceholder'
                )}
                disabled={disabledFormItems.exclude}
                suffixIcon={null}
                open={false}
              />
            </CollectorField>
          </div>

          {/* parser_type - 隐藏字段，默认不解析 */}
          <Form.Item noStyle name="parser_type" initialValue="">
            <input type="hidden" />
          </Form.Item>

          {/* 多行合并配置 */}
          {multiline(disabledFormItems)}

          {/* 高级配置区块 */}
          <div className="font-semibold mb-[8px]">
            {t('log.integration.fileAdvancedConfig')}
          </div>
          <div className="text-[var(--color-text-3)] mb-[12px]">
            {t('log.integration.fileAdvancedConfigDesc')}
          </div>
          <div className="bg-[var(--color-fill-1)] rounded-md px-[20px] py-[16px] mb-[20px]">
            {/* 读取位置 */}
            <CollectorField
              name="read_from"
              label={t('log.integration.fileReadFrom')}
              hint={t('log.integration.fileReadFromHint')}
            >
              <Select
                placeholder={t('log.integration.fileReadFrom')}
                disabled={disabledFormItems.read_from}
              >
                {readFromOptions.map((item) => (
                  <Option key={item.value} value={item.value}>
                    {item.label}
                  </Option>
                ))}
              </Select>
            </CollectorField>
            {/* 文件编码 */}
            <CollectorField
              name="encoding_charset"
              label={t('log.integration.fileEncoding')}
              hint={t('log.integration.fileEncodingHint')}
            >
              <Select
                placeholder={t('log.integration.fileEncoding')}
                disabled={disabledFormItems.encoding_charset}
              >
                {encodingOptions.map((item) => (
                  <Option key={item.value} value={item.value}>
                    {item.label}
                  </Option>
                ))}
              </Select>
            </CollectorField>
            {/* 忽略过旧文件 */}
            <CollectorField
              name="ignore_older_secs"
              label={t('log.integration.fileIgnoreOlderSecs')}
              hint={t('log.integration.fileIgnoreOlderSecsHint')}
              last
            >
              <InputNumber
                className="w-full"
                placeholder="86400"
                min={1}
                precision={0}
                addonAfter="s"
                disabled={disabledFormItems.ignore_older_secs}
              />
            </CollectorField>
          </div>
        </>
      );
    }
  };
};

export { useFileVectorFormItems };
