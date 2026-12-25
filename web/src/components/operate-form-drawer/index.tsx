import React from 'react';
import OperateDrawer from '@/components/operate-drawer';
import {
  type FormFeedbackFooterProps,
  splitFormFeedbackProps,
  renderFormFeedbackFooter,
} from '@/components/form-feedback-footer';

type OperateDrawerProps = React.ComponentProps<typeof OperateDrawer>;

export interface OperateFormDrawerProps
  extends Omit<OperateDrawerProps, 'footer'>,
  FormFeedbackFooterProps {
  hideFooter?: boolean;
}

const OperateFormDrawer: React.FC<OperateFormDrawerProps> = (props) => {
  const { containerProps, footerProps } = splitFormFeedbackProps(props);
  const footer = footerProps && renderFormFeedbackFooter(footerProps);
  return <OperateDrawer {...containerProps} footer={footer} />;
};

export default OperateFormDrawer;
