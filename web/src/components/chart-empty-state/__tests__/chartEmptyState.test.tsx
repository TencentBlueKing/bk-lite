import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import ChartEmptyState from '../index';

afterEach(() => {
  cleanup();
});

describe('ChartEmptyState', () => {
  it('在绘图区内居中，默认短说明', () => {
    const { container } = render(
      <div style={{ height: 100, width: 480 }}>
        <ChartEmptyState compact description="暂无数据" />
      </div>,
    );

    const root = container.firstElementChild?.firstElementChild as HTMLElement;
    expect(root.className).toContain('items-center');
    expect(root.className).toContain('justify-center');
    expect(screen.getByText('暂无数据')).toBeTruthy();
    expect(container.innerHTML).not.toContain('translateY');
  });
});
