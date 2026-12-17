import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const styles = readFileSync(
  resolve(dirname(fileURLToPath(import.meta.url)), 'index.module.scss'),
  'utf8',
);

const bodyCellRule = styles.match(
  /\.customTable :global\(\.ant-table-tbody > tr > td([^{]*)\)\s*\{([^}]*)\}/,
);

describe('CustomTable body cell overflow contract', () => {
  it('clips body cells so nowrap links cannot paint over the next column', () => {
    expect(bodyCellRule?.[2]).toMatch(/overflow:\s*hidden;/);
  });

  it('leaves fixed-column edges unclipped because their shadow is drawn outside the cell', () => {
    const selector = bodyCellRule?.[1] ?? '';
    for (const edge of [
      'fix-left-first',
      'fix-left-last',
      'fix-right-first',
      'fix-right-last',
    ]) {
      expect(selector).toContain(`:not(.ant-table-cell-${edge})`);
    }
  });
});
