import React from 'react';
import { CollectorField } from './collectorField';
import { Form, Input, Select, Switch, Tooltip } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { QuestionCircleOutlined } from '@ant-design/icons';
import { useVectorMultiline } from './vectorMultiline';


const useDockerVectorFormItems = () => {
  const { t } = useTranslation();
  const multiline = useVectorMultiline('docker', t);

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
          {/* 端点 */}
          <Form.Item
            label={
              <span>
                {t('log.integration.endpoint')}
                <Tooltip
                  title={
                    <div style={{ whiteSpace: 'pre-line' }}>
                      {t('log.integration.dockerEndpointTooltip')}
                    </div>
                  }
                >
                  <QuestionCircleOutlined className="text-[var(--ant-color-text-description)] ml-[4px]" />
                </Tooltip>
              </span>
            }
            required={true}
            name="endpoint"
            rules={[
              {
                required: true,
                message: t('common.required')
              }
            ]}
          >
            <Input
              placeholder="unix:///var/run/docker.sock"
              disabled={disabledFormItems.endpoint}
            />
          </Form.Item>

          {/* 容器过滤条件 */}
          <Form.Item layout="vertical" className="mb-[8px]">
            <div className="flex items-center">
              <span className="mr-[10px] font-semibold">
                {t('log.integration.dockerContainerFilterCondition')}
              </span>
              <Form.Item noStyle name={['containerFilter', 'enabled']}>
                <Switch disabled={disabledFormItems.containerFilter_enabled} />
              </Form.Item>
            </div>
          </Form.Item>
          <div className="text-[var(--color-text-3)] mb-[12px]">
            {t('log.integration.dockerContainerFilterDesc')}
          </div>
          <Form.Item
            className="mb-[0]"
            shouldUpdate={(prevValues, curValues) =>
              prevValues?.containerFilter?.enabled !==
              curValues?.containerFilter?.enabled
            }
          >
            {({ getFieldValue }) => {
              const containerFilterEnabled = getFieldValue([
                'containerFilter',
                'enabled'
              ]);
              return (
                <div
                  className={`bg-[var(--color-fill-1)] rounded-md px-[20px] py-[16px] mb-[20px] ${
                    !containerFilterEnabled ? 'hidden' : ''
                  }`}
                >
                  {containerFilterEnabled && (
                    <>
                      <CollectorField
                        name="container_name_contains"
                        label={t('log.integration.dockerContainerNameContains')}
                        hint={t('log.integration.dockerContainerNameContainsTooltip')}
                        wide
                      >
                        <Select
                          mode="tags"
                          placeholder={t(
                            'log.integration.dockerContainerPlaceholder'
                          )}
                          disabled={
                            disabledFormItems.container_name_contains
                          }
                          suffixIcon={null}
                          open={false}
                        />
                      </CollectorField>
                      <CollectorField
                        name="container_name_exclude"
                        label={t('log.integration.dockerContainerNameExclude')}
                        hint={t('log.integration.dockerContainerNameExcludeTooltip')}
                        wide
                        last
                      >
                        <Select
                          mode="tags"
                          placeholder={t(
                            'log.integration.dockerContainerPlaceholder'
                          )}
                          disabled={
                            disabledFormItems.container_name_exclude
                          }
                          suffixIcon={null}
                          open={false}
                        />
                      </CollectorField>
                    </>
                  )}
                </div>
              );
            }}
          </Form.Item>

          {/* 日志处理配置 - 多行合并 */}
          {multiline(disabledFormItems)}
        </>
      );
    }
  };
};

export { useDockerVectorFormItems };
