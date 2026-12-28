import React, { forwardRef } from 'react';
import OperateModal from '@/components/operate-modal';
import { useCollectionBatchEdit, type BatchEditProps, type BatchEditRef } from '@/components/collection-batch-edit';

const BatchEditModal = forwardRef<BatchEditRef, BatchEditProps>((props, ref) => {
  const { visible, cancel, title, fields, footer } = useCollectionBatchEdit(ref, props);
  return (
    <OperateModal title={title} open={visible} onCancel={cancel} width={600} footer={footer}>
      {fields}
    </OperateModal>
  );
});

BatchEditModal.displayName = 'BatchEditModal';
export default BatchEditModal;
