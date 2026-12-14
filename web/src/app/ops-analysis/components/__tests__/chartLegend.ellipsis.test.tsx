import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import ChartLegend from '@/app/ops-analysis/components/chartLegend';

const longName = '10.11.27.147[default] (10.11.27.147)';

afterEach(() => {
  cleanup();
});

describe('ops-analysis ChartLegend long labels', () => {
  it('grows the vertical column with the label and still ellipsizes past the cap', () => {
    const { container } = render(
      <ChartLegend
        data={[{ name: longName }, { name: '1111' }]}
        colors={['#1677ff', '#52c41a']}
      />,
    );

    const column = container.firstElementChild as HTMLElement;
    expect(column.className).toMatch(/inline-grid/);
    expect(column.className).toMatch(/\bshrink-0\b/);
    expect(column.style.width).toBe('max-content');
    expect(column.style.minWidth).toBe('120px');
    expect(column.style.maxWidth).toBe('180px');

    const label = screen.getByText(longName);
    expect(label.className).toMatch(/overflow-hidden/);
    expect(label.className).toMatch(/text-ellipsis/);
    expect(label.className).toMatch(/whitespace-nowrap/);
  });

  it('scales the min and max column width with the screen scale', () => {
    const { container } = render(
      <ChartLegend
        data={[{ name: '交换机' }]}
        colors={['#1677ff']}
        scale={2}
      />,
    );

    const column = container.firstElementChild as HTMLElement;
    expect(column.style.minWidth).toBe('240px');
    expect(column.style.maxWidth).toBe('360px');
  });

  it('draws a line or a bar mark and keeps a square when mark is absent', () => {
    const { container } = render(
      <ChartLegend
        data={[
          { name: 'bars', mark: 'bar' },
          { name: 'lines', mark: 'line' },
          { name: 'plain' },
        ]}
        colors={['#111111', '#222222', '#333333']}
      />,
    );
    const marks = container.querySelectorAll('span.inline-block');
    expect(marks[0]?.className).toMatch(/rounded-sm/);
    expect((marks[0] as HTMLElement).style.width).toBe('6px');
    expect((marks[0] as HTMLElement).style.height).toBe('10px');
    expect(marks[1]?.className).toMatch(/rounded-full/);
    expect((marks[1] as HTMLElement).style.width).toBe('14px');
    expect((marks[1] as HTMLElement).style.height).toBe('2px');
    expect(marks[2]?.className).toMatch(/rounded-sm/);
    expect((marks[2] as HTMLElement).style.width).toBe('10px');
    expect((marks[2] as HTMLElement).style.height).toBe('10px');
  });

  it('draws a composed bar as the same square as an unmarked series and keeps the line stroke', () => {
    const { container } = render(
      <ChartLegend
        data={[
          { name: '产品需求' },
          { name: '新建工单数', mark: 'line' },
        ]}
        colors={['#5470C6', '#73C0DE']}
      />,
    );
    const marks = container.querySelectorAll('span.inline-block');
    expect((marks[0] as HTMLElement).style.width).toBe('10px');
    expect((marks[0] as HTMLElement).style.height).toBe('10px');
    expect(marks[0]?.className).toMatch(/rounded-sm/);
    expect((marks[1] as HTMLElement).style.width).toBe('14px');
    expect((marks[1] as HTMLElement).style.height).toBe('2px');
    expect(marks[1]?.className).toMatch(/rounded-full/);
  });

  it('scrolls the vertical legend when there are more dimensions than the chart height', () => {
    const { getByTestId } = render(
      <ChartLegend
        data={[{ name: longName }, { name: '1111' }]}
        colors={['#1677ff', '#52c41a']}
      />,
    );

    const scroller = getByTestId('chart-legend-scroll');
    expect(scroller.className).toMatch(/overflow-y-auto/);
    expect(scroller.className).toMatch(/min-h-0/);
    expect(scroller.className).toMatch(/min-w-0/);
    expect(scroller.className).toMatch(/max-w-full/);
  });
});
