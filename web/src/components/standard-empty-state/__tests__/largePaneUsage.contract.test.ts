import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';

const webRoot = path.resolve(__dirname, '../../../..');

const largePaneFiles = [
  'src/app/cmdb/(pages)/views/components/ViewsWorkspaceShell.tsx',
  'src/app/cmdb/(pages)/views/[viewType]/page.tsx',
  'src/app/cmdb/(pages)/assetOverview/page.tsx',
  'src/app/cmdb/(pages)/assetManage/management/page.tsx',
  'src/app/cmdb/(pages)/assetSearch/page.tsx',
  'src/app/cmdb/(pages)/assetSearch/landing.tsx',
  'src/app/cmdb/(pages)/assetData/detail/relationships/networkTopo.tsx',
  'src/app/cmdb/(pages)/assetData/detail/relationships/rackElevation.tsx',
  'src/app/cmdb/(pages)/assetData/detail/ipView/ipamMatrix.tsx',
  'src/app/cmdb/(pages)/assetData/detail/changeRecords/page.tsx',
  'src/app/cmdb/(pages)/assetData/detail/relationships/applicationResourceOverview/index.tsx',
  'src/app/monitor/(pages)/view/page.tsx',
  'src/app/monitor/(pages)/search/page.tsx',
  'src/app/monitor/(pages)/integration/list/page.tsx',
  'src/app/monitor/(pages)/event/template/page.tsx',
  'src/app/monitor/(pages)/integration/list/detail/metric/page.tsx',
  'src/app/monitor/(pages)/integration/asset/page.tsx',
  'src/app/monitor/(pages)/search/searchResultCard.tsx',
  'src/app/monitor/dashboards/objects/flow-common/flow-dashboard-page.tsx',
  'src/app/monitor/(pages)/view/dashboard/[objectKey]/page.tsx',
  'src/app/monitor/(pages)/integration/list/detail/collect/page.tsx',
];

describe('large pane empty states', () => {
  it.each(largePaneFiles)('%s uses StandardEmptyState', (relativePath) => {
    const source = fs.readFileSync(path.join(webRoot, relativePath), 'utf8');
    expect(source).toContain("from '@/components/standard-empty-state'");
    expect(source).not.toContain("from '@/components/compact-empty-state'");
  });

  it('keeps compact empty on the scene sidebar and uses standard empty on the right pane', () => {
    const source = fs.readFileSync(
      path.join(webRoot, 'src/app/cmdb/(pages)/views/scene/page.tsx'),
      'utf8',
    );
    expect(source).toContain("from '@/components/compact-empty-state'");
    expect(source).toContain("from '@/components/standard-empty-state'");
    expect(source).toContain('<CompactEmptyState description={t(\'SceneView.emptyList\')} />');
    expect(source).toContain('SceneView.emptyPick');
    expect(source).toContain('StandardEmptyState');
  });
});
