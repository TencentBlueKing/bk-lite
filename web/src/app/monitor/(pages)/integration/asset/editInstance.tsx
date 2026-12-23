'use client';

import React, { forwardRef } from 'react';
import useIntegrationApi from '@/app/monitor/api/integration';
import { ModalRef, Organization } from '@/app/monitor/types';
import IntegrationInstanceEditModal from '@/components/integration-instance-edit-modal';
import { useTranslation } from '@/utils/i18n';

interface ModalProps {
  onSuccess: () => void;
  organizationList: Organization[];
}

const EditInstance = forwardRef<ModalRef, ModalProps>(({ onSuccess }, ref) => {
  const { updateMonitorInstance, setInstancesGroup } = useIntegrationApi();
  const { t } = useTranslation();

  return (
    <IntegrationInstanceEditModal
      ref={ref}
      onSuccess={onSuccess}
      nameField="instance_name"
      nameLabel={t('monitor.integrations.instanceName')}
      groupLabel={t('monitor.group')}
      submitEdit={(source, values) =>
        updateMonitorInstance({ ...values, instance_id: source.instance_id })
      }
      setInstancesGroup={setInstancesGroup}
    />
  );
});
EditInstance.displayName = 'EditInstance';
export default EditInstance;
