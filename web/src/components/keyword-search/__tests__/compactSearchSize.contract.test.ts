import { readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));
const srcRoot = resolve(here, '../../..');

const read = (...segments: string[]) =>
  readFileSync(resolve(srcRoot, ...segments), 'utf8');

describe('tree and list search size', () => {
  it('keeps transfer tree search compact', () => {
    expect(read('app/system-manager/components/user/TransferRightTree.tsx')).toMatch(
      /<KeywordSearch[\s\S]*size="small"/,
    );
  });

  it('uses ordinary search height in page tree sidebars', () => {
    expect(read('app/system-manager/components/user/GroupTree.tsx')).not.toMatch(
      /<KeywordSearch[\s\S]*size="small"/,
    );
    expect(read('app/cmdb/(pages)/assetData/page.tsx')).toMatch(
      /<KeywordSearch[\s\S]*Model\.searchModelPlaceholder/,
    );
    expect(read('app/cmdb/(pages)/assetData/page.tsx')).not.toMatch(
      /<KeywordSearch\s+size="small"[\s\S]*Model\.searchModelPlaceholder/,
    );
    expect(read('app/monitor/components/treeSelector/index.tsx')).not.toMatch(
      /<KeywordSearch\s+size="small"/,
    );
    expect(read('app/log/components/tree-selector/index.tsx')).not.toMatch(
      /<KeywordSearch\s+size="small"/,
    );
    expect(read('app/log/(pages)/analysis/page.tsx')).not.toMatch(
      /<KeywordSearch\s+size="small"/,
    );
    expect(read('app/ops-analysis/components/sidebar.tsx')).not.toMatch(
      /<KeywordSearch[\s\S]{0,160}size="small"/,
    );
    expect(read('app/opspilot/components/wiki/WikiDirectoryTree.tsx')).not.toMatch(
      /<KeywordSearch[\s\S]{0,160}size="small"/,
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

function readTree(relativePath: string) {
  const root = resolve(srcRoot, relativePath);
  const chunks: string[] = [];
  const walk = (current: string) => {
    for (const entry of readdirSync(current)) {
      const fullPath = join(current, entry);
      if (statSync(fullPath).isDirectory()) {
        if (entry === '__tests__' || entry === 'node_modules') continue;
        walk(fullPath);
        continue;
      }
      if (!/\.(tsx|ts|json)$/.test(entry)) continue;
      chunks.push(readFileSync(fullPath, 'utf8'));
    }
  };
  walk(root);
  return chunks.join('\n');
}

describe('search copy in the three standardized modules', () => {
  const modules = ['app/system-manager', 'app/cmdb', 'app/monitor'];

  it('does not append an ellipsis to ordinary search placeholders', () => {
    for (const modulePath of modules) {
      const source = readTree(modulePath);
      expect(source, modulePath).not.toMatch(/\$\{t\([^)]*search[^)]*\)\}\.\.\./);
      expect(source, modulePath).not.toContain("placeholder={`${t('common.search')}...`}");
      expect(source, modulePath).not.toContain('placeholder={`${t("common.search")}...`}');
      expect(source, modulePath).not.toMatch(/搜索\.\.\.|Search\.\.\./);
    }
  });

  it('distinguishes the organization tree search from the user list search', () => {
    expect(read('app/system-manager/components/user/GroupTree.tsx')).toContain(
      "t('system.group.searchPlaceholder')",
    );
    expect(read('app/system-manager/(pages)/user/structure/page.tsx')).toContain(
      "t('system.user.table.searchPlaceholder')",
    );
  });
});
