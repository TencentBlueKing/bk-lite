import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('专业采集工具栏', () => {
  it('视图切换留在左侧，搜索与操作靠右', () => {
    const source = readFileSync(resolve(here, '../page.tsx'), 'utf8');
    const toolbarStart = source.indexOf('<ToolbarSplitShell');
    const toolbarSource = source.slice(toolbarStart, source.indexOf('{taskScope === \'catalog\' ? ('));
    const leadingStart = toolbarSource.indexOf('leading={(');
    const trailingStart = toolbarSource.indexOf('trailing={(');
    const leadingSource = toolbarSource.slice(leadingStart, trailingStart);
    const trailingSource = toolbarSource.slice(trailingStart);

    expect(leadingSource).toContain('<Segmented');
    expect(leadingSource).not.toContain('<KeywordSearch');
    expect(trailingSource).toContain('<KeywordSearch');
    expect(trailingSource.indexOf('<KeywordSearch')).toBeLessThan(
      trailingSource.indexOf("t('Collection.nodeMgmtSync.entry')"),
    );
  });
});
