import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('监控集成资产搜索宽度', () => {
  it('列表关键词搜索固定 w-60，不随对象切换宽度', () => {
    const pageSource = readFileSync(resolve(here, '../page.tsx'), 'utf8');

    expect(pageSource).toContain('className="w-60 max-w-full min-w-0"');
    expect(pageSource).not.toContain('getAssetSearchWidthClass');
    expect(pageSource).not.toContain('w-80');
  });
});
