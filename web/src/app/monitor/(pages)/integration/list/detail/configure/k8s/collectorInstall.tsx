'use client';
import React from 'react';
import { useTranslation } from '@/utils/i18n';
import CollectorInstallView from '@/components/integration-k8s-configuration-shell/collector-install';
import useIntegrationApi from '@/app/monitor/api/integration';
import { CollectorInstallProps } from '@/app/monitor/types/integration';

const CollectorInstall: React.FC<CollectorInstallProps> = ({
  onNext,
  onPrev,
  commandData
}) => {
  const { t } = useTranslation();
  const { checkCollectStatus } = useIntegrationApi();
  const label = (key: string) => t(`monitor.integrations.k8s.${key}`);

  return (
    <CollectorInstallView
      command={commandData?.command || ''}
      label={label}
      previous={t('common.pre')}
      reasonLabel="原因："
      solutionLabel="解决方案："
      onVerify={() => checkCollectStatus({
        instance_id: commandData?.instance_id,
        monitor_object_id: commandData?.monitor_object_id
      })}
      onNext={onNext}
      successDelayMs={2000}
      onPrev={onPrev}
      issues={[
        {
          id: 1,
          title: 'Pod 一直处于 Pending 状态',
          reason: '集群资源不足',
          solutions: [
            '检查节点资源使用情况：kubectl top nodes',
            '调整资源请求或增加集群节点',
          ],
        },
        {
          id: 2,
          title: 'Pod 无法连接 NATS 服务',
          reason: '网络不通或认证证书错误',
          solutions: ['查看 Pod 日志获取详细错误信息'],
        },
      ]}
    />
  );
};

export default CollectorInstall;
