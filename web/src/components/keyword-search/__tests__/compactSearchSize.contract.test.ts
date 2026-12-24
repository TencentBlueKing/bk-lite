import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));
const srcRoot = resolve(here, '../../..');

const read = (...segments: string[]) =>
  readFileSync(resolve(srcRoot, ...segments), 'utf8');

describe('tree and list search size', () => {
  it('keeps system manager tree search compact', () => {
    expect(read('app/system-manager/components/user/GroupTree.tsx')).toMatch(
      /<KeywordSearch[\s\S]*size="small"/,
    );
    expect(read('app/system-manager/components/system-manager-group-tree/index.tsx')).toMatch(
      /<KeywordSearch[\s\S]*size="small"/,
    );
  });

  it('uses compact search in CMDB and monitor tree sidebars', () => {
    expect(read('app/cmdb/(pages)/assetData/page.tsx')).toMatch(
      /<KeywordSearch\s+size="small"[\s\S]*Model\.searchModelPlaceholder/,
    );
    expect(read('app/monitor/components/treeSelector/index.tsx')).toMatch(
      /<KeywordSearch\s+size="small"/,
    );
    expect(read('components/tree-selector-panel/index.tsx')).toMatch(
      /<KeywordSearch\s+size="small"/,
    );
  });

  it('keeps ordinary list toolbar searches on the standard size', () => {
    expect(read('app/monitor/(pages)/view/viewList.tsx')).not.toMatch(
      /<KeywordSearch[\s\S]{0,80}size="small"/,
    );
    expect(read('app/cmdb/(pages)/assetManage/management/page.tsx')).toMatch(
      /<KeywordSearch\s+allowClear\s+className="w-60"/,
    );
    expect(read('components/search-action-bar/index.tsx')).not.toContain('size="small"');
  });
});
