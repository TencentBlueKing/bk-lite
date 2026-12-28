import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));
const style = readFileSync(resolve(here, '../index.module.scss'), 'utf8');

describe('CMDB asset tree node alignment', () => {
  it('keeps node rows on the default tree height and vertically centers titles', () => {
    const treeWrapper = style.slice(style.indexOf('.treeWrapper {'));

    expect(treeWrapper).toMatch(
      /\.ant-tree-node-content-wrapper\) \{\s*display:\s*flex;\s*flex:\s*1 1 auto;\s*align-items:\s*center;/,
    );
    expect(treeWrapper).toMatch(/\.ant-tree-title\) \{\s*flex:\s*1;/);
    expect(treeWrapper).not.toMatch(/min-height:\s*28px/);
    expect(treeWrapper).not.toMatch(/line-height:\s*28px/);
  });
});
