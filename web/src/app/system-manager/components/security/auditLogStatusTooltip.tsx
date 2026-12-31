'use client';

import React from 'react';
import { Tooltip } from 'antd';

interface AuditLogStatusTooltipProps {
  enabled: boolean;
  title: React.ReactNode;
  children: React.ReactNode;
}

const AuditLogStatusTooltip: React.FC<AuditLogStatusTooltipProps> = ({
  enabled,
  title,
  children,
}) => {
  if (!enabled) {
    return <>{children}</>;
  }
  return <Tooltip title={title}>{children}</Tooltip>;
};

export default AuditLogStatusTooltip;
