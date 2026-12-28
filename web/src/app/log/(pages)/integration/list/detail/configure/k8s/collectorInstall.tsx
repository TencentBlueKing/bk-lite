'use client';

import React from 'react';
import { useTranslation } from '@/utils/i18n';
import useIntegrationApi from '@/app/log/api/integration';
import CollectorInstallView from '@/components/integration-k8s-configuration-shell/collector-install';
import { K8sCommandData } from './k8sConfiguration';

interface CollectorInstallProps {
  onNext: (data?: K8sCommandData) => void;
  onPrev: () => void;
  commandData: K8sCommandData | null;
}

const CollectorInstall: React.FC<CollectorInstallProps> = ({
  onNext,
  onPrev,
  commandData,
}) => {
  const { t } = useTranslation();
  const { checkK8sCollectStatus } = useIntegrationApi();
  const label = (key: string) => t(`log.integration.k8s.${key}`);

  return (
    <CollectorInstallView
      command={commandData?.command || ''}
      label={label}
      previous={t('common.pre')}
      reasonLabel={label('reasonLabel')}
      solutionLabel={label('solutionLabel')}
      onVerify={() => checkK8sCollectStatus({
        instance_id: commandData?.instance_id,
      })}
      onNext={onNext}
      successDelayMs={1500}
      onPrev={onPrev}
      issues={[
        {
          id: 1,
          title: label('commonIssuePendingTitle'),
          reason: label('commonIssuePendingReason'),
          solutions: [
            label('commonIssuePendingSolution1'),
            label('commonIssuePendingSolution2'),
          ],
        },
        {
          id: 2,
          title: label('commonIssueNatsTitle'),
          reason: label('commonIssueNatsReason'),
          solutions: [
            label('commonIssueNatsSolution1'),
            label('commonIssueNatsSolution2'),
          ],
        },
        {
          id: 3,
          title: label('commonIssueMountTitle'),
          reason: label('commonIssueMountReason'),
          solutions: [
            label('commonIssueMountSolution1'),
            label('commonIssueMountSolution2'),
          ],
        },
      ]}
    />
  );
};

export default CollectorInstall;
