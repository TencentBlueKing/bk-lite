import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('策略组工具栏', () => {
  it('视图切换留在左侧，搜索与操作靠右', () => {
    const source = readFileSync(resolve(here, '../page.tsx'), 'utf8');
    const rulesStart = source.indexOf("viewMode === 'rules' && currentGroup");
    const groupsStart = source.indexOf('leading={viewSwitch}');
    const rulesSource = source.slice(rulesStart, groupsStart);
    const groupsSource = source.slice(groupsStart, source.indexOf('<CustomTable', groupsStart));

    expect(rulesSource).toContain('{viewSwitch}');
    expect(rulesSource.indexOf('{viewSwitch}')).toBeLessThan(rulesSource.indexOf('<KeywordSearch'));
    expect(rulesSource.slice(rulesSource.indexOf('trailing={('))).toContain('<KeywordSearch');
    expect(rulesSource.slice(rulesSource.indexOf('leading={('), rulesSource.indexOf('trailing={('))).not.toContain('<KeywordSearch');

    expect(groupsSource).toContain('leading={viewSwitch}');
    expect(groupsSource.slice(0, groupsSource.indexOf('trailing={('))).not.toContain('<KeywordSearch');
    expect(groupsSource.slice(groupsSource.indexOf('trailing={('))).toContain('<KeywordSearch');
  });
});
