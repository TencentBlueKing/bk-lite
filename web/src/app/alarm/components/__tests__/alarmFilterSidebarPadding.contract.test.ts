import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('告警筛选侧栏收起按钮位置', () => {
  it('两套筛选栏都把标题放进 SidebarToolbar，顶距与树栏一样是 12px', () => {
    const incidentFilters = readFileSync(resolve(here, '../alarm-filters/index.tsx'), 'utf8');
    const alarmFilters = readFileSync(resolve(here, '../alarmFilters/index.tsx'), 'utf8');
    const incidentStyle = readFileSync(resolve(here, '../alarm-filters/index.module.scss'), 'utf8');
    const alarmStyle = readFileSync(resolve(here, '../alarmFilters/index.module.scss'), 'utf8');

    expect(incidentFilters).toContain('<SidebarToolbar');
    expect(alarmFilters).toContain('<SidebarToolbar');
    expect(incidentStyle).toContain('padding: 12px 0 12px 12px;');
    expect(alarmStyle).toContain('padding: 12px 0 12px 12px;');
  });
});
