import React, { forwardRef } from 'react';
import OperateDrawer from '@/components/operate-drawer';
import Password from '@/components/password';
import { normalizePasswordFields } from '@/components/password/normalizePasswordWhitespace';
import { useCollectionBatchEdit, type BatchEditProps, type BatchEditRef } from '@/components/collection-batch-edit';

const BatchEditModal = forwardRef<BatchEditRef, BatchEditProps>((props, ref) => {
  const { visible, cancel, title, fields, footer } = useCollectionBatchEdit(ref, props, {
    render: (input) => <Password {...input} clickToEdit={false} trimOuterWhitespace />,
    normalize: (values, columns) => normalizePasswordFields(values, columns, { includeReadOnly: true }),
  });
  return (
    <OperateDrawer title={title} visible={visible} onClose={cancel} width={600} footer={footer}>
      {fields}
    </OperateDrawer>
  );
});

BatchEditModal.displayName = 'BatchEditModal';
export default BatchEditModal;
