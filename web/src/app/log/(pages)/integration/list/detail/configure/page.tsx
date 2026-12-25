'use client';
import React, { useState } from 'react';
import { Spin, Segmented } from 'antd';
import AutomaticConfiguration from './automatic';
import ForwardingConfiguration from './forwardingConfiguration';
import K8sConfiguration from './k8s/k8sConfiguration';
import { useTranslation } from '@/utils/i18n';
import configureStyle from './index.module.scss';
import { useSearchParams } from 'next/navigation';

const Configure: React.FC = () => {
  const { t } = useTranslation();
  const searchParams = useSearchParams();
  const [pageLoading, setPageLoading] = useState<boolean>(false);
  const [activeTab, setActiveTab] = useState<string>('automatic');
  const pluginName = searchParams.get('name');

  const onTabChange = (val: string) => {
    setPageLoading(false);
    setActiveTab(val);
  };

  return (
    <div className={configureStyle.configure}>
      {pluginName === 'kubernetes' ? (
        <K8sConfiguration />
      ) : pluginName === 'snmp_trap' || pluginName === 'syslog' ? (
        <ForwardingConfiguration key={pluginName} protocol={pluginName} />
      ) : (
        <>
          <Segmented
            className="mb-[20px]"
            value={activeTab}
            options={[
              {
                label: t('log.integration.automatic'),
                value: 'automatic',
              },
            ]}
            onChange={onTabChange}
          />
          <Spin spinning={pageLoading}>
            <AutomaticConfiguration />
          </Spin>
        </>
      )}
    </div>
  );
};

export default Configure;
