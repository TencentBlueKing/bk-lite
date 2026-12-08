'use client';
import React, { useState, useMemo } from 'react';
import { Steps, Result, Button } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { COLLECTOR_ACTION_LABEL_KEY } from '@/app/node-manager/utils/collectorConfig';
import OperationProgress, { OperationType } from '../operationProgress';

import { useScreenAwareRouter } from '@/console-layout';

export interface CollectorOperationProps {
  operationType: OperationType;
  taskId: string;
  collectorId?: string;
  collectorName?: string;
  collectorPackageId?: number;
  alignAssetUrl?: string;
  cancel: () => void;
}

const CollectorOperation: React.FC<CollectorOperationProps> = ({
  operationType,
  taskId,
  collectorId,
  collectorName,
  collectorPackageId,
  alignAssetUrl,
  cancel
}) => {
  const { t } = useTranslation();
  const router = useScreenAwareRouter();
  const [currentStep, setCurrentStep] = useState(0);

  // 获取操作类型的显示名称
  const operationName = useMemo(() => {
    const nameMap: Record<string, string> = {
      installCollector: t('node-manager.cloudregion.node.installCollector'),
      startProcess: t('node-manager.cloudregion.node.startProcess'),
      pauseProcess: t('node-manager.cloudregion.node.pauseProcess'),
      restartProcess: t('node-manager.cloudregion.node.restartProcess'),
      startComponent: t('node-manager.cloudregion.node.startComponent'),
      stopComponent: t('node-manager.cloudregion.node.stopComponent'),
      uninstallCollector: t('node-manager.cloudregion.node.uninstallCollector'),
      uninstallController: t(
        'node-manager.cloudregion.node.uninstallController'
      )
    };
    Object.entries(COLLECTOR_ACTION_LABEL_KEY).forEach(([action, labelKey]) => {
      nameMap[action] = t(`node-manager.cloudregion.node.${labelKey}`);
    });
    return nameMap[operationType] || operationType;
  }, [operationType, t]);

  const handleNextStep = () => {
    setCurrentStep(1);
  };

  // 步骤条配置
  const steps = useMemo(
    () => [
      {
        title: t('node-manager.controller.operationConfig'),
        component: (
          <OperationProgress
            operationType={operationType}
            taskIds={taskId}
            collectorId={collectorId}
            collectorPackageId={collectorPackageId}
            onNext={handleNextStep}
            cancel={cancel}
          />
        )
      },
      {
        title: t('node-manager.controller.operationComplete'),
        component: (
          <Result
            status="success"
            title={t('node-manager.controller.operationCompleteTitle')}
            subTitle={
              alignAssetUrl
                ? t('node-manager.packetManage.operationCompleteAlignHint')
                : t('node-manager.controller.operationCompleteSubDesc')
            }
            extra={[
              ...(alignAssetUrl
                ? [
                    <Button
                      key="align"
                      onClick={() => router.push(alignAssetUrl)}
                    >
                      {t('node-manager.packetManage.goToStaleAssets')}
                    </Button>
                ]
                : []),
              <Button key="list" type="primary" onClick={cancel}>
                {t('node-manager.controller.viewNodeList')}
              </Button>
            ]}
          />
        )
      }
    ],
    [operationType, taskId, collectorId, collectorPackageId, alignAssetUrl, cancel, router, t]
  );

  return (
    <div className="w-full min-w-0 max-w-full">
      <div className="w-full">
        <div className="p-[10px]">
          <div className="mb-8 px-[20px]">
            <Steps current={currentStep} size="default">
              <Steps.Step
                title={
                  collectorName
                    ? `${operationName}（${collectorName}）`
                    : operationName
                }
              />
              <Steps.Step
                title={t('node-manager.controller.operationComplete')}
              />
            </Steps>
          </div>
          <div>{steps[currentStep].component}</div>
        </div>
      </div>
    </div>
  );
};

export default CollectorOperation;
