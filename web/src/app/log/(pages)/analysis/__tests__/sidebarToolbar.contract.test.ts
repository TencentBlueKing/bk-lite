import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('日志分析侧栏收起按钮位置', () => {
  it('树栏顶距 16px、左右和底 12px，搜索与列表共用栏内边距', () => {
    const source = readFileSync(resolve(here, '../page.tsx'), 'utf8');

    expect(source).toContain('<SidebarToolbar');
    expect(source).toContain('pt-4 pb-3 pl-3');
    expect(source).toContain('mb-3 shrink-0');
    expect(source).toContain('overflow-y-auto pr-2');
    expect(source).not.toContain('px-3 pb-2 pt-3');
    expect(source).not.toContain('overflow-y-auto px-1 pb-2');
  });

  it('目录文字跟 CMDB 树节点一样是 14px / 20px', () => {
    const source = readFileSync(resolve(here, '../page.tsx'), 'utf8');

    expect(source).toContain('text-[14px]');
    expect(source).toContain('leading-5');
    expect(source).not.toContain('text-xs leading-tight');
  });

  it('目录项上下内边距收到 4px，行高贴近 32px', () => {
    const source = readFileSync(resolve(here, '../page.tsx'), 'utf8');

    expect(source).toContain('px-2 py-1 rounded-lg');
    expect(source).not.toContain('px-2 py-2 rounded-lg');
  });
});
