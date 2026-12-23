import React from 'react';
import { CollectorField } from './collectorField';
import { Form, Input, Select, Switch } from 'antd';
import { useTranslation } from '@/utils/i18n';

const { Option } = Select;

const useKafkaSubscribeVectorFormItems = () => {
  const { t } = useTranslation();
  const offsetOptions = [
    {
      value: 'latest',
      label: t('log.integration.kafkaSubscribeOffsetLatest')
    },
    {
      value: 'earliest',
      label: t('log.integration.kafkaSubscribeOffsetEarliest')
    }
  ];
  const saslMechanisms = ['PLAIN', 'SCRAM-SHA-256', 'SCRAM-SHA-512'];

  return {
    getCommonFormItems: (
      extra: {
        disabledFormItems?: Record<string, boolean>;
      } = {}
    ) => {
      const { disabledFormItems = {} } = extra;

      return (
        <>
          <div className="font-semibold mb-[8px]">
            {t('log.integration.kafkaSubscribeConfig')}
          </div>
          <div className="text-[var(--color-text-3)] mb-[12px]">
            {t('log.integration.kafkaSubscribeConfigDesc')}
          </div>
          <div className="bg-[var(--color-fill-1)] rounded-md px-[20px] py-[16px] mb-[20px]">
            <CollectorField
              name="topics"
              label={t('log.integration.kafkaSubscribeTopics')}
              hint={t('log.integration.kafkaSubscribeTopicsHint')}
              requiredMark="afterHint"
              rules={[{ required: true, message: t('common.required') }]}
            >
              <Select
                mode="tags"
                placeholder={t(
                  'log.integration.kafkaSubscribeTopicsPlaceholder'
                )}
                disabled={disabledFormItems.topics}
                suffixIcon={null}
                open={false}
              />
            </CollectorField>
            <CollectorField
              name="group_id"
              label={t('log.integration.kafkaSubscribeGroup')}
              hint={t('log.integration.kafkaSubscribeGroupHint')}
              last
            >
              <Input
                placeholder={t(
                  'log.integration.kafkaSubscribeGroupPlaceholder'
                )}
                disabled={disabledFormItems.group_id}
              />
            </CollectorField>
          </div>

          <div className="font-semibold mb-[8px]">
            {t('log.integration.kafkaSubscribeServerConfig')}
          </div>
          <div className="text-[var(--color-text-3)] mb-[12px]">
            {t('log.integration.kafkaSubscribeServerConfigDesc')}
          </div>
          <div className="bg-[var(--color-fill-1)] rounded-md px-[20px] py-[16px] mb-[20px]">
            <CollectorField
              name="bootstrap_servers"
              label={t('log.integration.kafkaSubscribeBrokers')}
              hint={t('log.integration.kafkaSubscribeBrokersHint')}
              requiredMark="afterHint"
              rules={[{ required: true, message: t('common.required') }]}
              last
            >
              <Select
                mode="tags"
                placeholder={t(
                  'log.integration.kafkaSubscribeBrokersPlaceholder'
                )}
                disabled={disabledFormItems.bootstrap_servers}
                suffixIcon={null}
                open={false}
              />
            </CollectorField>
          </div>

          <div className="font-semibold mb-[8px]">
            {t('log.integration.kafkaSubscribeAdvancedConfig')}
          </div>
          <div className="text-[var(--color-text-3)] mb-[12px]">
            {t('log.integration.kafkaSubscribeAdvancedConfigDesc')}
          </div>
          <div className="bg-[var(--color-fill-1)] rounded-md px-[20px] py-[16px] mb-[20px]">
            <CollectorField
              name="auto_offset_reset"
              label={t('log.integration.kafkaSubscribeOffset')}
              hint={t('log.integration.kafkaSubscribeOffsetHint')}
            >
              <Select
                placeholder={t('log.integration.kafkaSubscribeOffset')}
                disabled={disabledFormItems.auto_offset_reset}
              >
                {offsetOptions.map((item) => (
                  <Option key={item.value} value={item.value}>
                    {item.label}
                  </Option>
                ))}
              </Select>
            </CollectorField>
            <CollectorField
              name="tls_enabled"
              label={t('log.integration.kafkaSubscribeTls')}
              hint={t('log.integration.kafkaSubscribeTlsHint')}
              valuePropName="checked"
            >
              <Switch disabled={disabledFormItems.tls_enabled} />
            </CollectorField>
            <CollectorField
              name={['sasl', 'enabled']}
              label={t('log.integration.kafkaSubscribeSasl')}
              hint={t('log.integration.kafkaSubscribeSaslHint')}
              valuePropName="checked"
              last
            >
              <Switch disabled={disabledFormItems.sasl_enabled} />
            </CollectorField>
          </div>

          <Form.Item
            className="mb-[0]"
            shouldUpdate={(prevValues, curValues) =>
              prevValues?.sasl?.enabled !== curValues?.sasl?.enabled
            }
          >
            {({ getFieldValue }) => {
              const saslEnabled = getFieldValue(['sasl', 'enabled']);
              return (
                <div
                  className={`bg-[var(--color-fill-1)] rounded-md px-[20px] py-[16px] mb-[20px] ${
                    !saslEnabled ? 'hidden' : ''
                  }`}
                >
                  {saslEnabled && (
                    <>
                      <CollectorField
                        name={['sasl', 'mechanism']}
                        label={t('log.integration.kafkaSubscribeSaslMechanism')}
                      >
                        <Select
                          disabled={disabledFormItems.sasl_mechanism}
                        >
                          {saslMechanisms.map((item) => (
                            <Option key={item} value={item}>
                              {item}
                            </Option>
                          ))}
                        </Select>
                      </CollectorField>
                      <CollectorField
                        name={['sasl', 'username']}
                        label={t('log.integration.kafkaSubscribeSaslUsername')}
                        requiredMark="afterHint"
                        rules={[{ required: true, message: t('common.required') }]}
                      >
                        <Input
                          disabled={disabledFormItems.sasl_username}
                        />
                      </CollectorField>
                      <CollectorField
                        name={['sasl', 'password']}
                        label={t('log.integration.kafkaSubscribeSaslPassword')}
                        requiredMark="afterHint"
                        rules={[{ required: true, message: t('common.required') }]}
                        last
                      >
                        <Input.Password
                          disabled={disabledFormItems.sasl_password}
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
    }
  };
};

export { useKafkaSubscribeVectorFormItems };
