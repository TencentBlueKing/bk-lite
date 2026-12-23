import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import RuleRangeSummary from '../ruleRangeSummary';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string, values?: Record<string, string>) => {
      const template = fallback || key;
      if (!values) {
        return template;
      }
      return template.replace(/\{(\w+)\}/g, (_, name: string) => values[name] ?? `{${name}}`);
    },
  }),
}));

describe('RuleRangeSummary', () => {
  beforeAll(() => {
    class ResizeObserverStub {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    Object.defineProperty(window, 'ResizeObserver', { writable: true, value: ResizeObserverStub });
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: (query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addListener: () => undefined,
        removeListener: () => undefined,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
        dispatchEvent: () => false,
      }),
    });
  });

  afterEach(() => {
    cleanup();
  });

  it('shows a plain summary without an arrow when there is no grant', () => {
    render(
      <RuleRangeSummary
        parts={[]}
        rules={{}}
        emptyText="未配置授权范围"
      />,
    );
    expect(screen.getByText('未配置授权范围')).toBeTruthy();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('opens the existing detail overlay from the triangle and pins it on click', async () => {
    render(
      <RuleRangeSummary
        parts={[{ objectType: '资产实例', resourceName: '主机', scope: '6 个实例', text: '资产实例 · 主机 · 6 个实例' }]}
        rules={{ instance: [{ id: 'a', permission: ['View'] }] }}
      />,
    );

    expect(screen.queryByText('详情')).toBeNull();
    fireEvent.mouseEnter(screen.getByText('1 个类型，1 个实例'));
    expect(screen.queryByText('主机')).toBeNull();
    const trigger = screen.getByRole('button', { name: '详情' });
    expect(trigger.querySelector('.anticon-caret-down')).toBeTruthy();
    fireEvent.mouseEnter(trigger);
    const hostCell = await screen.findByText('主机');
    const panel = hostCell.closest('.max-h-72');
    expect(panel).toBeTruthy();
    fireEvent.mouseLeave(trigger);
    fireEvent.mouseEnter(panel as HTMLElement);
    await new Promise((resolve) => setTimeout(resolve, 220));
    expect(screen.getByText('主机')).toBeTruthy();
    fireEvent.click(trigger);
    fireEvent.mouseLeave(panel as HTMLElement);
    await new Promise((resolve) => setTimeout(resolve, 220));
    expect(screen.getByText('主机')).toBeTruthy();
    fireEvent.mouseDown(document.body);
    await waitFor(() => {
      expect(trigger.getAttribute('aria-expanded')).toBe('false');
    });
  });
});
