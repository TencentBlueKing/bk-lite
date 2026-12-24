import { Tag } from 'antd';

function chipColor(status: string) {
  if (/(?<!未)(完成|关闭|解决)/.test(status) || /\b(completed|closed|resolved|finished)\b/i.test(status)) return 'success';
  if (/终止|失败|拒绝|驳回/.test(status) || /\b(terminated|failed|rejected|declined)\b/i.test(status)) return 'error';
  if (/挂起|暂停/.test(status) || /\b(suspended|paused)\b/i.test(status)) return 'purple';
  if (/处理|进行|审批/.test(status) || /\b(processing|in progress|approval|approving)\b/i.test(status)) return 'warning';
  if (/新|草稿/.test(status) || /\b(new|draft)\b/i.test(status)) return 'processing';
  return 'default';
}

export function StatusChip({ status, color }: { status: string; color?: string }) {
  return <Tag bordered={false} color={color || chipColor(status)}>{status}</Tag>;
}
