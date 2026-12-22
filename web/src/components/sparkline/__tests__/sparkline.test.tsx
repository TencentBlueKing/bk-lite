import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import Sparkline from '@/components/sparkline';

describe('Sparkline', () => {
  it('omits empty and non-finite series', () => {
    const { container, rerender } = render(<Sparkline data={[]} />);
    expect(container.firstChild).toBeNull();
    rerender(<Sparkline data={[null, NaN, Infinity, -Infinity]} />);
    expect(container.firstChild).toBeNull();
  });

  it('keeps area fills and outlines separate across gaps and uses a dot for an isolated sample', () => {
    const { container } = render(
      <Sparkline data={[-2, 2, NaN, 0, null, 2, -2]} kind="area" width={62} height={12} fit="fixed" />,
    );
    expect((container.firstChild as HTMLElement).style.width).toBe('62px');
    expect(Array.from(container.querySelectorAll('path'), (path) => path.getAttribute('d'))).toEqual([
      'M 1 11 L 11 1 L 11 11 L 1 11 Z',
      'M 51 1 L 61 11 L 61 11 L 51 11 Z',
      'M 1 11 L 11 1',
      'M 51 1 L 61 11',
    ]);
    expect(container.querySelector('circle')?.getAttribute('cx')).toBe('31');
    expect(container.querySelector('circle')?.getAttribute('cy')).toBe('6');
  });

  it('keeps a continuous series as one line and breaks missing buckets', () => {
    const continuous = render(<Sparkline data={[1, 2, 3]} />);
    expect(continuous.container.querySelectorAll('path')).toHaveLength(1);
    expect(continuous.container.querySelectorAll('circle')).toHaveLength(0);

    const gapped = render(<Sparkline data={[1, null, 3]} />);
    expect(gapped.container.querySelectorAll('path')).toHaveLength(0);
    expect(gapped.container.querySelectorAll('circle')).toHaveLength(2);

    const broken = render(<Sparkline data={[1, 2, null, 4, 5]} />);
    expect(broken.container.querySelectorAll('path')).toHaveLength(2);

    const dot = render(<Sparkline data={[null, 5, null]} />);
    expect(dot.container.querySelectorAll('circle')).toHaveLength(1);
    expect(dot.container.querySelectorAll('path')).toHaveLength(0);
  });
});
