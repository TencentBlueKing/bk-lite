import React from 'react';
import { Form, Input, InputNumber, Select, Switch } from 'antd';
import { CollectorField, multilineHint } from './collectorField';
import { useConditionModeList } from './other';

const { Option } = Select;

export function useVectorMultiline(source: 'docker' | 'file', t: (key: string) => string) {
  const conditionModeList = useConditionModeList();
  const docker = source === 'docker';

  const renderMultiline = (disabledFormItems: Record<string, boolean>) => (
    <>
      <Form.Item layout="vertical" className="mb-[8px]">
        <div className="flex items-center">
          <span className="mr-[10px] font-semibold">
            {t(docker ? 'log.integration.dockerLogProcessConfig' : 'log.integration.multiline')}
          </span>
          <Form.Item noStyle name={['multiline', 'enabled']}>
            <Switch disabled={disabledFormItems.multiline_enabled} />
          </Form.Item>
        </div>
      </Form.Item>
      <div className="text-[var(--color-text-3)] mb-[12px]">
        {t(docker ? 'log.integration.dockerMultilineMergeDesc' : 'log.integration.fileMultilineDesc')}
      </div>
      <Form.Item
        className="mb-[0]"
        shouldUpdate={(prevValues, curValues) =>
          prevValues?.multiline?.enabled !== curValues?.multiline?.enabled
        }
      >
        {({ getFieldValue }) => {
          const multilineEnabled = getFieldValue(['multiline', 'enabled']);
          return (
            <div
              className={`bg-[var(--color-fill-1)] rounded-md px-[20px] py-[16px] mb-[20px] ${
                !multilineEnabled ? 'hidden' : ''
              }`}
            >
              {multilineEnabled && (
                <>
                  <CollectorField
                    name={['multiline', 'mode']}
                    label={t('log.integration.dockerMergeMode')}
                    hint={multilineHint(t('log.integration.dockerMergeModeTooltip'))}
                    wide={docker}
                  >
                    <Select
                      placeholder={t('log.integration.dockerMergeMode')}
                      disabled={disabledFormItems.multiline_mode}
                    >
                      {conditionModeList.map((item) => (
                        <Option key={item.value} value={item.value}>
                          {item.title}
                        </Option>
                      ))}
                    </Select>
                  </CollectorField>
                  <CollectorField
                    name={['multiline', 'condition_pattern']}
                    label={t('log.integration.dockerMatchRegex')}
                    hint={multilineHint(t('log.integration.dockerMatchRegexTooltip'))}
                    wide={docker}
                  >
                    <Input
                      placeholder="^[\s]+"
                      disabled={
                        disabledFormItems.multiline_condition_pattern
                      }
                    />
                  </CollectorField>
                  <CollectorField
                    name={['multiline', 'start_pattern']}
                    label={t(docker ? 'log.integration.dockerStartPattern' : 'log.integration.startPattern')}
                    hint={multilineHint(t(docker ? 'log.integration.dockerStartPatternTooltip' : 'log.integration.startPatternTips'))}
                    wide={docker}
                  >
                    <Input
                      placeholder={docker ? '^[^\\s]' : '^\\d{4}-\\d{2}-\\d{2}'}
                      disabled={
                        disabledFormItems.multiline_start_pattern
                      }
                    />
                  </CollectorField>
                  <CollectorField
                    name={['multiline', 'timeout_ms']}
                    label={t('log.integration.dockerTimeoutMs')}
                    hint={t('log.integration.dockerTimeoutMsTooltip')}
                    wide={docker}
                    last
                  >
                    <InputNumber
                      className="w-full"
                      placeholder="1000"
                      min={1}
                      precision={0}
                      addonAfter="ms"
                      disabled={disabledFormItems.multiline_timeout_ms}
                    />
                  </CollectorField>
                </>
              )}
            </div>
          );
        }}
      </Form.Item>
    </>
  );

  return renderMultiline;
}
