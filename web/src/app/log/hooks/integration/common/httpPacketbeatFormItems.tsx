import React from 'react';
import { Select, Switch, type FormItemProps } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { CollectorField } from './collectorField';
import { arePacketbeatPortsValid, hasPacketbeatPorts } from './packetbeatPortValidation';

export function packetbeatHttpFields(
  source: 'http' | 'flows',
  t: (key: string) => string,
  disabled: Record<string, boolean>
) {
  const optional = source === 'flows';
  const validate = (_: unknown, value: unknown) => {
    if (!hasPacketbeatPorts(value)) return Promise.reject(new Error(t('common.required')));
    if (!arePacketbeatPortsValid(value)) return Promise.reject(new Error(t('log.integration.httpPortsInvalid')));
    return Promise.resolve();
  };
  const rules: FormItemProps['rules'] = optional
    ? [({ getFieldValue }) => ({
      validator: (rule, value) => getFieldValue('enable_http') ? validate(rule, value) : Promise.resolve()
    })]
    : [{ validator: validate }];

  return (
    <>
      <div className="font-semibold mb-[8px]">{t('log.integration.httpTrafficCapture')}</div>
      <div className="text-[var(--color-text-3)] mb-[12px]">
        {t('log.integration.httpTrafficCaptureDesc')}
      </div>
      <div className="bg-[var(--color-fill-1)] rounded-md px-[20px] py-[16px] mb-[20px]">
        {optional && (
          <CollectorField
            name="enable_http"
            label={t('log.integration.trafficCaptureEnabled')}
            valuePropName="checked"
          >
            <Switch disabled={disabled.enable_http} />
          </CollectorField>
        )}
        <CollectorField
          name="ports"
          label={t('log.integration.httpListenPorts')}
          hint={t('log.integration.httpListenPortsHint')}
          requiredMark="beforeHint"
          rules={rules}
        >
          <Select
            mode="tags"
            placeholder={t('log.integration.httpPortsPlaceholder')}
            disabled={disabled.ports}
            suffixIcon={null}
            open={false}
          />
        </CollectorField>
        <CollectorField
          name="capture_body"
          label={t('log.integration.httpCaptureBody')}
          hint={t('log.integration.httpCaptureBodyHint')}
          valuePropName="checked"
          last
        >
          <Switch disabled={disabled.capture_body} />
        </CollectorField>
      </div>
    </>
  );
}

export const useHttpPacketbeatFormItems = () => {
  const { t } = useTranslation();
  return {
    getCommonFormItems: (extra: {
      disabledFormItems?: Record<string, boolean>;
      hiddenFormItems?: Record<string, boolean>;
    } = {}) => {
      const { disabledFormItems = {} } = extra;
      return packetbeatHttpFields('http', t, disabledFormItems);
    }
  };
};
