import { expect, it } from 'vitest';
import en from '../locales/en.json';
import { nodeActionLabel, runningNodeLabel, ticketActionLabel } from './node-catalog';

const translate = (id: string, fallback?: string) => {
  const parts = id.split('.');
  const value = parts.reduce<unknown>((current, part) =>
    current && typeof current === 'object' ? (current as Record<string, unknown>)[part] : undefined,
  en);
  return typeof value === 'string' ? value : fallback || id;
};

it('节点和工单动作按当前语言显示，未配置的动作保留原值', () => {
  expect(nodeActionLabel('approve', translate)).toBe('Approve');
  expect(ticketActionLabel('reject', translate)).toBe('Reject');
  expect(nodeActionLabel('custom_action', translate)).toBe('custom_action');
  expect(runningNodeLabel('subprocess', translate)).toBe('Waiting for subprocess');
  expect(runningNodeLabel('auto', translate)).toBe('Running');
});
