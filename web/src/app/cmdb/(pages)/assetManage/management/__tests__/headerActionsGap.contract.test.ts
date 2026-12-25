import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('模型管理页头操作间距', () => {
  it('把搜索和操作交给 ListPageHeader，查询与操作靠右分组', () => {
    const pageSource = readFileSync(resolve(here, '../page.tsx'), 'utf8');
    const headerSource = readFileSync(
      resolve(here, '../../../../../../components/list-page-header/index.tsx'),
      'utf8',
    );
    const filtersStart = pageSource.indexOf('filters={(');
    const actionsStart = pageSource.indexOf('actions={(');
    const filtersSource = pageSource.slice(filtersStart, actionsStart);
    const actionsSource = pageSource.slice(actionsStart, pageSource.indexOf('</ListPageHeader>'));

    expect(headerSource).toContain('justify-end gap-x-4');
    expect(headerSource).toContain('justify-end gap-2');
    expect(filtersSource).toContain('<KeywordSearch');
    expect(actionsSource).not.toContain('<KeywordSearch');
    expect(actionsSource).toContain("{t('Model.addGroup')}");
    expect(actionsSource).not.toContain('gap-4');
    expect(actionsSource).not.toContain('gap-2');
    expect(actionsSource.indexOf('<ManageToolbar')).toBeLessThan(actionsSource.indexOf("t('seeMore')"));
    expect(actionsSource.indexOf("t('seeMore')")).toBeLessThan(actionsSource.indexOf("{t('Model.addGroup')}"));
    expect(actionsSource.indexOf("{t('Model.addGroup')}")).toBeLessThan(actionsSource.indexOf("{t('common.new')}"));
  });

  it('管理布局贴齐后右栏仍保留 16px 内边距', () => {
    const pageSource = readFileSync(resolve(here, '../page.tsx'), 'utf8');
    const styleSource = readFileSync(resolve(here, '../index.module.scss'), 'utf8');
    const rightPaneStart = pageSource.indexOf('右栏：选中分类下的模型');
    const rightPaneSource = pageSource.slice(rightPaneStart, pageSource.indexOf('<CustomTable', rightPaneStart));

    expect(styleSource).toMatch(/\.managementLayout\s*\{[^}]*gap:\s*0;/);
    expect(rightPaneSource).toContain('p-4');
  });

  it('更多按钮用按钮自己的尾部图标，不再套一层 Space', () => {
    const pageSource = readFileSync(resolve(here, '../page.tsx'), 'utf8');
    const moreStart = pageSource.indexOf("t('seeMore')");
    const moreSource = pageSource.slice(moreStart - 120, moreStart + 40);

    expect(moreSource).toContain('icon={<DownOutlined />}');
    expect(moreSource).toContain('iconPosition="end"');
    expect(moreSource).not.toContain('<Space>');
  });
});
