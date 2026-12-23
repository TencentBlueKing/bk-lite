import React from 'react';
import ContentDrawer from '@/components/content-drawer';
import {
  type FormFeedbackFooterProps,
  splitFormFeedbackProps,
  renderFormFeedbackFooter,
} from '@/components/form-feedback-footer';

type ContentDrawerProps = React.ComponentProps<typeof ContentDrawer>;

export interface ContentFormDrawerProps
  extends Omit<ContentDrawerProps, 'footer' | 'title' | 'content'>,
  FormFeedbackFooterProps {
  title?: React.ReactNode;
  content?: React.ReactNode;
  headerExtra?: React.ReactNode;
  hideFooter?: boolean;
  loading?: boolean;
}

const ContentFormDrawer: React.FC<ContentFormDrawerProps> = ({ headerExtra, ...props }) => {
  const { containerProps, footerProps } = splitFormFeedbackProps(props);
  const footer = footerProps && renderFormFeedbackFooter(footerProps);
  return <ContentDrawer {...containerProps} extra={headerExtra} footer={footer} />;
};

export default ContentFormDrawer;
