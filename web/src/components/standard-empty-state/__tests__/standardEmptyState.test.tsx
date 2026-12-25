import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import StandardEmptyState from '../index';

afterEach(() => {
  cleanup();
});

describe('StandardEmptyState', () => {
  it('renders the standard graphic and caller description', () => {
    const { container } = render(
      <StandardEmptyState description="没有符合当前筛选的接入项" />,
    );

    expect(screen.getByText('没有符合当前筛选的接入项')).toBeTruthy();
    expect(container.querySelector('.ant-empty-image')).toBeTruthy();
    expect(container.querySelector('.ant-empty-normal')).toBeNull();
  });

  it('centers in the remaining pane when fill is set', () => {
    const { container } = render(
      <div className="flex h-80 flex-col">
        <StandardEmptyState fill description="请选择左侧监控对象" />
      </div>,
    );

    const root = container.querySelector('.flex.h-full');
    expect(root).toBeTruthy();
  });
});
