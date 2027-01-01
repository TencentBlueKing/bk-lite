import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { createVitest } from 'vitest/node';

const related = process.argv.slice(2).map((file) => resolve(file));
const context = await createVitest('test', { dir: 'src', watch: false, cache: false, related });
const nodeTests = [];
const vitestTests = [];
try {
  // Vitest 能找到 node:test 的依赖，但不会把其中失败的断言计入退出码。
  for (const { moduleId } of await context.getRelevantTestSpecifications()) {
    const source = readFileSync(moduleId, 'utf8');
    if (/['"]node:test['"]/.test(source) || (moduleId.endsWith('.mjs') && source.includes('node:assert'))) {
      nodeTests.push(moduleId);
    } else {
      vitestTests.push(moduleId);
    }
  }
  if (vitestTests.length) await context.start(vitestTests);
} finally {
  await context.close();
}
if (nodeTests.length) {
  const result = spawnSync(process.execPath, ['--import', 'tsx', '--test', ...nodeTests], { stdio: 'inherit' });
  if (result.error) throw result.error;
  if (result.status !== 0) process.exitCode = 1;
}
