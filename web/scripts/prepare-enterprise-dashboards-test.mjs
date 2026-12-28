import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import fs from 'fs-extra';

const web = fileURLToPath(new URL('../', import.meta.url));
const root = await mkdtemp(path.join(os.tmpdir(), 'dashboard-overlay-'));

try {
  const scripts = path.join(root, 'scripts');
  const monitor = path.join(root, 'src/app/monitor');
  const metadata = path.join(monitor, 'dashboards/objects/(enterprise)-metadata.ts');
  await fs.ensureDir(path.dirname(monitor));
  await fs.ensureSymlink(path.join(web, 'node_modules'), path.join(root, 'node_modules'), 'junction');
  await fs.writeJSON(path.join(root, 'tsconfig.json'), { compilerOptions: { paths: {} } });
  for (const file of ['prepare-enterprise.mjs', 'generate-ai-pilots.mjs', 'generate-ai-pilots-lib.mjs']) {
    await fs.copy(path.join(web, 'scripts', file), path.join(scripts, file));
  }
  const { prepareEnterpriseRoutes } = await import(pathToFileURL(path.join(scripts, 'prepare-enterprise.mjs')));
  await prepareEnterpriseRoutes();
  assert.equal(await fs.pathExists(monitor), false, '单装其他产品不能生成监控代码');

  await fs.outputFile(path.join(monitor, 'dashboards/shared/types.ts'), 'export type ProfessionalDashboardMetaItem = object;');
  await prepareEnterpriseRoutes();
  assert.match(await fs.readFile(metadata, 'utf8'), /ENTERPRISE_PROFESSIONAL_DASHBOARD_METADATA/);

  await fs.remove(path.join(monitor, 'dashboards/shared'));
  await prepareEnterpriseRoutes();
  assert.equal(await fs.pathExists(metadata), false, '移除监控后必须清除上次构建的占位文件');
} finally {
  await rm(root, { recursive: true, force: true });
}
