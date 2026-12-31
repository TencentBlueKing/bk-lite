import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));
const page = readFileSync(resolve(here, '../page.tsx'), 'utf8');
const tree = readFileSync(resolve(here, '../../../../components/treeSelector/index.tsx'), 'utf8');

describe('对象页左侧类型栏', () => {
  it('去掉对象类型标题，搜索和目录操作同一行', () => {
    const sidebar = page.slice(
      page.indexOf('monitor.integration.object.sidebarCollapsed'),
      page.indexOf('右侧对象列表'),
    );

    expect(page).not.toContain("t('monitor.object.objectType')");
    expect(sidebar).toContain('toolbarActions={typeToolbarActions}');
    expect(sidebar).toContain("t('monitor.object.searchType')");
    expect(page).toContain("t('monitor.object.addType')");
    expect(page).toContain("t('monitor.object.editType')");
    expect(page).toContain("t('monitor.object.deleteType')");
    expect(tree).toContain('toolbarActions');
    expect(tree).not.toContain('size="small"');
  });

  it('一层类型按列表展示，去掉树缩进和展开箭头', () => {
    const sidebar = page.slice(
      page.indexOf('monitor.integration.object.sidebarCollapsed'),
      page.indexOf('右侧对象列表'),
    );

    expect(sidebar).toContain('flat');
    expect(sidebar).toContain('draggable');
    expect(tree).toContain('flat = false');
    expect(tree).toContain('styles.flatList');
  });
});
