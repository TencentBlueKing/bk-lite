import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const dashboardCanvasSource = readFileSync(
  fileURLToPath(new URL('../dashboardCanvas.tsx', import.meta.url)),
  'utf8',
);

test('分组内组件改高度时同步子网格，不只改分组外框', () => {
  const sync = dashboardCanvasSource.match(
    /const syncGroupPresentation = useCallback\([\s\S]*?\n  \);/,
  );
  assert.ok(sync, '必须能定位分组外观同步');
  assert.match(sync[0], /subGrid\.update\(/);
  assert.match(sync[0], /h:\s*child\.h/);
});

test('分组子网格列数与根栅格显式对齐，禁止 auto 回落默认 12', () => {
  const init = dashboardCanvasSource.match(
    /const initGridHost\s*=[\s\S]*?return GridStack\.init\(\{([\s\S]*?)\},\s*host\);/,
  );
  assert.ok(init, '必须能定位共享网格初始化配置');
  assert.match(dashboardCanvasSource, /const rootGrid = initGridHost\(gridRootRef\.current\)/);
  assert.match(dashboardCanvasSource, /const subGrid = initGridHost\(subGridRoot\)/);
  assert.match(init[1], /column:\s*DASHBOARD_GRID_COLS\b/);
  assert.equal(
    (init[1].match(/\bcolumn\s*:/g) || []).length,
    1,
    '共享网格只能配置一次 column',
  );
});
