import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('场景视图模型结果栏', () => {
  it('标题留在左侧，属性搜索与收起按钮靠右分组', () => {
    const source = readFileSync(resolve(here, '../modelResultSection.tsx'), 'utf8');
    const headerStart = source.indexOf('justify-between');
    const headerSource = source.slice(headerStart, source.indexOf('{!collapsed &&'));
    const titleIndex = headerSource.indexOf('{title}');
    const searchIndex = headerSource.indexOf('<ModelAttrSearch');
    const collapseIndex = headerSource.indexOf('SceneView.expand');

    expect(titleIndex).toBeGreaterThan(-1);
    expect(searchIndex).toBeGreaterThan(titleIndex);
    expect(collapseIndex).toBeGreaterThan(searchIndex);
    expect(headerSource).toContain('justify-end gap-x-4');
    expect(headerSource.slice(titleIndex, searchIndex)).not.toContain('<ModelAttrSearch');
  });
});
