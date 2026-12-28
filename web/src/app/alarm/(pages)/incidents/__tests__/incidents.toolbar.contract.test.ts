import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));
const page = readFileSync(resolve(here, '../page.tsx'), 'utf8');

describe('事故列表工具栏', () => {
  it('内容区无标题说明 Tab，查询靠左、刷新靠右', () => {
    const toolbar = page.slice(
      page.indexOf('<SearchActionBar'),
      page.indexOf('<CustomTable'),
    );

    expect(toolbar).toContain('layout="split"');
    expect(toolbar).toContain("t('common.search')");
    expect(toolbar).toContain('onlyRefresh');
    expect(toolbar.indexOf('searchProps')).toBeLessThan(toolbar.indexOf('onlyRefresh'));
  });
});
