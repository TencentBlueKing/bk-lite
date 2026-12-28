import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('监控视图列表搜索宽度', () => {
  it('进程和拨测多字段搜索走 helper，主机和数据库仍由 helper 保持默认宽度', () => {
    const source = readFileSync(resolve(here, '../viewList.tsx'), 'utf8');
    const toolbarStart = source.indexOf('mb-4 flex shrink-0 flex-wrap items-center justify-between');
    const toolbar = source.slice(toolbarStart, source.indexOf('<OperateModal'));

    expect(toolbar).toContain('getAssetSearchWidthClass(currentMonitorObject)');
    expect(toolbar).toContain('getAssetSearchPlaceholderKey(currentMonitorObject)');
    expect(toolbar).not.toContain('className="w-80"');
    expect(toolbar).not.toContain('className="w-60"');
  });
});
