import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('日志分析侧栏收起按钮位置', () => {
  it('把搜索放进 SidebarToolbar，顶距与树栏一样是 12px', () => {
    const source = readFileSync(resolve(here, '../page.tsx'), 'utf8');

    expect(source).toContain('<SidebarToolbar');
    expect(source).toContain('pt-3');
    expect(source).not.toContain('pt-4');
  });
});
