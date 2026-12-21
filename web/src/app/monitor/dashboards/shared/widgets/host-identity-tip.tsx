'use client';

import React from 'react';
import { Tooltip } from 'antd';
import type { TooltipPlacement } from 'antd/es/tooltip';
import { hostIdentityLines } from '../linked-host';
import { useDashboardText } from '../utils/content-i18n';

export const HOST_IDENTITY_NAME_ID = 'monitor.dashboards.text.hostIdentityName';
export const HOST_IDENTITY_IP_ID = 'monitor.dashboards.text.hostIdentityIp';

/**
 * 侧向悬浮相对触发盒右缘（或翻到左侧后的左缘）再让出 8px。
 * 下拉项锚点铺满整行后，这 8px 能跨过面板外侧的留白，气泡不压本行和第二行。
 */
const SIDE_TIP_OFFSET: [number, number] = [8, 0];

/**
 * 实例下拉和顶栏「所属主机」共用的悬浮内容。
 * 只渲染有值的字段；下拉整行用 right，右侧放不下时由 autoAdjustOverflow 翻到左侧。
 */
export function HostIdentityTooltip({
  hostname,
  ip,
  placement = 'top',
  children
}: {
  hostname: string;
  ip: string;
  placement?: TooltipPlacement;
  children: React.ReactElement;
}) {
  const { t } = useDashboardText();
  const lines = hostIdentityLines(hostname, ip, {
    hostname: t(HOST_IDENTITY_NAME_ID, '主机名：'),
    ip: t(HOST_IDENTITY_IP_ID, 'IP：')
  });
  if (!lines.length) return children;
  const side = placement === 'right' || placement === 'left';
  return (
    <Tooltip
      placement={placement}
      mouseEnterDelay={0}
      autoAdjustOverflow
      align={side ? { offset: SIDE_TIP_OFFSET } : undefined}
      getPopupContainer={() => document.body}
      title={(
        <div
          data-host-identity-tip=""
          data-host-tip-placement={placement}
          data-host-tip-adjust={side ? 'flip-x' : undefined}
        >
          {lines.map((line) => (
            <div key={line.field} data-host-identity-field={line.field}>{line.text}</div>
          ))}
        </div>
      )}
    >
      {children}
    </Tooltip>
  );
}
