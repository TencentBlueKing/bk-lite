import React from 'react';
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import ToolbarSplitShell from '../index';

afterEach(() => {
  cleanup();
});

describe('ToolbarSplitShell gap override', () => {
  it('keeps default leading gap when caller does not pass a gap class', () => {
    const { container } = render(
      <ToolbarSplitShell leading={<span>筛选</span>} trailing={<button type="button">新建</button>} />,
    );
    const leading = container.firstElementChild?.children[0];
    expect(leading?.className).toContain('gap-2');
  });

  it('lets caller gap replace the default leading gap', () => {
    const { container } = render(
      <ToolbarSplitShell
        leading={<span>筛选</span>}
        leadingClassName="gap-2"
        trailing={<button type="button">新建</button>}
      />,
    );
    const leading = container.firstElementChild?.children[0];
    expect(leading?.className).toContain('gap-2');
    expect(leading?.className).not.toContain('gap-3');
    expect(leading?.className).toContain('gap-2');
  });
});
