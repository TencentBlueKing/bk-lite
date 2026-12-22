import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const assetPage = readFileSync(
  resolve('src/app/monitor/(pages)/integration/asset/page.tsx'),
  'utf8'
);

const objectChange = assetPage.match(
  /const handleObjectChange = \(id: string\) => \{[\s\S]*?\n  \};/
);
assert.ok(objectChange, '应能定位切换监控对象的处理函数');
assert.match(
  objectChange[0],
  /setPagination\(\(prev\) => \(\{ \.\.\.prev, current: 1 \}\)\)/,
  '切换监控对象时应把分页重置到第 1 页'
);

assert.match(
  assetPage,
  /const reloadFromFirstPage = \(type\?: string\) => \{[\s\S]*?pagination\.current !== 1[\s\S]*?setPagination\(\(prev\) => \(\{ \.\.\.prev, current: 1 \}\)\)/,
  '非第 1 页搜索或清空时应先回到第 1 页'
);
assert.match(
  assetPage,
  /onPressEnter=\{\(\) => reloadFromFirstPage\(\)\}/,
  '搜索回车应走回到第 1 页的查询'
);
assert.match(
  assetPage,
  /const clearText = \(\) => \{\s*setSearchText\(''\);\s*reloadFromFirstPage\('clear'\);/,
  '清空搜索应回到第 1 页并按空关键字查询'
);

console.log('monitor asset page reset validation passed');
