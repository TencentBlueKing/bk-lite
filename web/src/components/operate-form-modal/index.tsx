import React from 'react';
import OperateModal from '@/components/operate-modal';
import {
  type FormFeedbackFooterProps,
  splitFormFeedbackProps,
  renderFormFeedbackFooter,
} from '@/components/form-feedback-footer';

type OperateModalProps = React.ComponentProps<typeof OperateModal>;

export interface OperateFormModalProps
  extends Omit<OperateModalProps, 'footer' | 'onCancel'>,
  FormFeedbackFooterProps {
  hideFooter?: boolean;
}

const OperateFormModal: React.FC<OperateFormModalProps> = (props) => {
  const { containerProps, footerProps } = splitFormFeedbackProps(props);
  const { confirmPopconfirm, ...modalProps } = containerProps;
  const footer = footerProps && renderFormFeedbackFooter({ ...footerProps, confirmPopconfirm });
  return <OperateModal {...modalProps} onCancel={props.onCancel} footer={footer} />;
};

export default OperateFormModal;
