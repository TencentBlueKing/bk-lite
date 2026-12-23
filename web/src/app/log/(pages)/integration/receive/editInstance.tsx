'use client';

import React, { forwardRef } from 'react';
import useLogApi from '@/app/log/api/integration';
import { ModalRef, Organization } from '@/app/log/types';
import IntegrationInstanceEditModal from '@/components/integration-instance-edit-modal';
import { useTranslation } from '@/utils/i18n';

interface ModalProps {
  onSuccess: () => void;
  organizationList: Organization[];
}

const EditInstance = forwardRef<ModalRef, ModalProps>(({ onSuccess }, ref) => {
  const { updateMonitorInstance, setInstancesGroup } = useLogApi();
  const { t } = useTranslation();

  return (
    <div>
      <IntegrationInstanceEditModal
        ref={ref}
        onSuccess={onSuccess}
        nameField="name"
        nameLabel={t('log.integration.instanceName')}
        groupLabel={t('log.group')}
        submitEdit={(source, values) =>
          updateMonitorInstance({ ...values, instance_id: source.id })
        }
        setInstancesGroup={setInstancesGroup}
        onError={(error) => console.log(error)}
      />
    </div>
  );
});
EditInstance.displayName = 'EditInstance';
export default EditInstance;
