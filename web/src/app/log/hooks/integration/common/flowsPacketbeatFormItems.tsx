import React from 'react';
import { CollectorField } from './collectorField';
import { Input, InputNumber, Switch } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { packetbeatHttpFields } from './httpPacketbeatFormItems';

const useFlowsPacketbeatFormItems = () => {
  const { t } = useTranslation();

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
          <div className="font-semibold mb-[8px]">
            {t('log.integration.packetbeatDeviceConfig')}
          </div>
          <div className="text-[var(--color-text-3)] mb-[12px]">
            {t('log.integration.packetbeatDeviceConfigDesc')}
          </div>
          <div className="bg-[var(--color-fill-1)] rounded-md px-[20px] py-[16px] mb-[20px]">
            <CollectorField
              name="device"
              label={t('log.integration.packetbeatDevice')}
              hint={t('log.integration.packetbeatDeviceHint')}
              last
            >
              <Input
                placeholder={t('log.integration.packetbeatDevicePlaceholder')}
                disabled={disabledFormItems.device}
              />
            </CollectorField>
          </div>

          {packetbeatHttpFields('flows', t, disabledFormItems)}

          <div className="font-semibold mb-[8px]">
            {t('log.integration.flowsTrafficCapture')}
          </div>
          <div className="text-[var(--color-text-3)] mb-[12px]">
            {t('log.integration.flowsTrafficCaptureDesc')}
          </div>

          {/* 表单区块 */}
          <div className="bg-[var(--color-fill-1)] rounded-md px-[20px] py-[16px] mb-[20px]">
            <CollectorField
              name="enable_tcp_udp"
              label={t('log.integration.trafficCaptureEnabled')}
              valuePropName="checked"
            >
              <Switch disabled={disabledFormItems.enable_tcp_udp} />
            </CollectorField>
            {/* 统计周期 */}
            <CollectorField
              name="flows_period"
              label={t('log.integration.flowsStatisticsPeriod')}
              hint={t('log.integration.flowsStatisticsPeriodHint')}
            >
              <InputNumber
                className="w-full"
                placeholder="10"
                min={1}
                precision={0}
                addonAfter="s"
                disabled={disabledFormItems.flows_period}
              />
            </CollectorField>

            {/* 超时时间 */}
            <CollectorField
              name="flows_timeout"
              label={t('log.integration.flowsTimeoutLabel')}
              hint={t('log.integration.flowsTimeoutHint')}
              last
            >
              <InputNumber
                className="w-full"
                placeholder="30"
                min={1}
                precision={0}
                addonAfter="s"
                disabled={disabledFormItems.flows_timeout}
              />
            </CollectorField>
          </div>
        </>
      );
    }
  };
};

export { useFlowsPacketbeatFormItems };
