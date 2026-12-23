import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { loadObjectConfig } from '../src/app/monitor/hooks/integration/configLoaders';
import { findProfessionalDashboardMetaByKey } from '../src/app/monitor/dashboards/metadata';

const root = process.cwd();
const read = (relativePath: string) =>
  fs.readFileSync(path.join(root, relativePath), 'utf8');
const walk = (directory: string): string[] =>
  fs.readdirSync(path.join(root, directory), { withFileTypes: true }).flatMap(
    (entry) => {
      const relativePath = path.join(directory, entry.name);
      return entry.isDirectory() ? walk(relativePath) : [relativePath];
    }
  );

const objectFiles = [
  'src/app/monitor/hooks/integration/objects/k3s/cluster.tsx',
  'src/app/monitor/hooks/integration/objects/k3s/node.tsx',
  'src/app/monitor/hooks/integration/objects/k3s/pod.tsx',
];
const objectSource = objectFiles.map(read).join('\n');
const dashboardFiles = [
  ...walk('src/app/monitor/dashboards/objects/k3s-cluster'),
  ...walk('src/app/monitor/dashboards/objects/k3s-node'),
  ...walk('src/app/monitor/dashboards/objects/k3s-pod'),
].filter((file) => /\.(ts|tsx)$/.test(file));
const dashboardSource = dashboardFiles.map(read).join('\n');

for (const file of objectFiles) {
  const source = read(file);
  assert.match(source, /metricObject\(\s*'k3s'/);
  assert.match(source, /\{\s*K3S:\s*'k3s'\s*\}/);
}

for (const [routeKey, objectName] of [
  ['k3s-cluster', 'K3SCluster'],
  ['k3s-node', 'K3SNode'],
  ['k3s-pod', 'K3SPod'],
] as const) {
  test(`${routeKey} loads its own metrics, group identity and collector`, async () => {
    assert.equal(findProfessionalDashboardMetaByKey(routeKey)?.objectName, objectName);
    const config = await loadObjectConfig(objectName);
    assert.equal(config?.instance_type, 'k3s');
    assert.equal(config.collectTypes?.K3S, 'k3s');
    const group = { K3SCluster: 'instance_id', K3SNode: 'node', K3SPod: 'pod' }[objectName];
    assert.deepEqual(config.groupIds, { list: [group], default: [group] });
    const counterpart = await loadObjectConfig(objectName.slice(3));
    assert.equal(counterpart?.instance_type, 'k8s');
    assert.notEqual(config.dashboardDisplay, counterpart.dashboardDisplay);
    if (objectName === 'K3SCluster') {
      assert.ok(config.dashboardDisplay?.some((item) => typeof item !== 'string' && item.indexId === 'k3s_cluster'));
    }
    if (objectName === 'K3SPod') assert.deepEqual(counterpart.groupIds?.default, ['uid']);
  });
}

assert.doesNotMatch(dashboardSource, /from ['"][^'"]*k8s-/);
assert.doesNotMatch(dashboardSource, /instance_type=['"]k8s['"]/);
assert.match(dashboardSource, /instance_type=['"]k3s['"]/);
assert.doesNotMatch(objectSource, /(?:instance_type:|metricObject\()\s*'k8s'/);
