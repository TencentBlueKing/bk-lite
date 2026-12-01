'use client';

import { Tag } from 'antd';
import dayjs from 'dayjs';

import {
  ALERT_CREATED_AFTER,
  ALERT_CREATED_BEFORE,
  type AlertCreatedWindow
} from '@/app/monitor/utils/alertCreatedRange';

export const formatAlertCreatedStamp = (ms: number) => dayjs(ms).format('MM-DD HH:mm');

/** 去掉链接上的创建时间窗，其余查询参数保持原样。 */
export const stripAlertCreatedRange = (params: { toString(): string }) => {
  const next = new URLSearchParams(params.toString());
  next.delete(ALERT_CREATED_AFTER);
  next.delete(ALERT_CREATED_BEFORE);
  return next;
};

export function AlertCreatedRangeTag({
  window,
  text,
  onClear
}: {
  window: AlertCreatedWindow | null;
  text: string;
  onClear: () => void;
}) {
  if (!window) return null;
  return (
    <Tag
      closable
      className="!mr-0"
      data-alert-created-range=""
      onClose={(event) => {
        event.preventDefault();
        onClear();
      }}
    >
      {text}
    </Tag>
  );
}
