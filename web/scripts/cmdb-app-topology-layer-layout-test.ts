import assert from 'node:assert/strict';
import {
  CANVAS_PAD_X,
  COL_STRIDE,
  DEFAULT_LANE_WIDTH,
  LAYER_KEYS,
  LAYOUT_NODE,
  ORIGIN_X,
  columnsForLaneWidth,
  packLayeredNodes,
  resolveBandIndex,
} from '../src/app/cmdb/(pages)/assetData/detail/relationships/applicationResourceOverview/layerLayout';
import { peerLaneExtra } from '../src/components/network-topology/applicationTopologyPeerLane';

assert.equal(columnsForLaneWidth(200), 1);
assert.equal(columnsForLaneWidth(576), 2);
assert.equal(columnsForLaneWidth(848), 3);
assert.equal(ORIGIN_X - LAYOUT_NODE.width / 2, CANVAS_PAD_X);
assert.ok(columnsForLaneWidth(DEFAULT_LANE_WIDTH) >= 3);

const twoCol = packLayeredNodes({
  layers: {
    root: [{ id: 'sys' }],
    service: [{ id: 'app-a' }, { id: 'app-b' }, { id: 'app-c' }],
    host: Array.from({ length: 5 }, (_, index) => ({ id: `host-${index}` })),
    appService: [],
    infrastructure: [],
  },
  laneWidth: 600,
});

assert.deepEqual(twoCol.bands.map((band) => band.key), [...LAYER_KEYS]);
assert.equal(twoCol.bands.length, 5);

const hosts = twoCol.positions.filter((node) => node.layer === 'host');
assert.equal(hosts.length, 5);
assert.equal(new Set(hosts.map((node) => node.x)).size, 2);
assert.equal(new Set(hosts.map((node) => node.y)).size, 3);
assert.ok(Math.max(...hosts.map((node) => node.x)) - Math.min(...hosts.map((node) => node.x)) === COL_STRIDE);

const root = twoCol.positions.find((node) => node.id === 'sys');
assert.ok(root);
assert.equal(root.x, ORIGIN_X + COL_STRIDE / 2);

const hostBand = twoCol.bands.find((band) => band.key === 'host');
assert.ok(hostBand);
hosts.forEach((host) => {
  assert.equal(resolveBandIndex(host.y, twoCol.bands), LAYER_KEYS.indexOf('host'));
  assert.ok(host.y >= hostBand.top && host.y <= hostBand.bottom);
});

const sysEcom = packLayeredNodes({
  layers: {
    root: [{ id: 'sys-ecom' }],
    service: Array.from({ length: 6 }, (_, index) => ({ id: `app-${index}` })),
    host: Array.from({ length: 30 }, (_, index) => ({ id: `host-${index}` })),
    appService: [],
    infrastructure: [],
  },
  laneWidth: 1400,
});

const ecomHosts = sysEcom.positions.filter((node) => node.layer === 'host');
const maxX = Math.max(...sysEcom.positions.map((node) => node.x));
const hostRows = new Set(ecomHosts.map((node) => node.y)).size;
assert.equal(ecomHosts.length, 30);
assert.ok(hostRows >= 5, `expected wrapped host rows, got ${hostRows}`);
assert.ok(maxX < 1600, `expected packed width under 1600px, got ${maxX}`);

const plainServices = packLayeredNodes({
  layers: {
    root: [],
    service: [],
    host: [],
    appService: [{ id: 'kafka' }, { id: 'mon' }, { id: 'mongo' }],
    infrastructure: [],
  },
  laneWidth: 1400,
});
const peerServices = packLayeredNodes({
  layers: {
    root: [],
    service: [],
    host: [],
    appService: [{ id: 'kafka' }, { id: 'mon' }, { id: 'mongo' }],
    infrastructure: [],
  },
  laneWidth: 1400,
  peerLaneCounts: { appService: [2] },
});
const plainBand = plainServices.bands.find((band) => band.key === 'appService');
const peerBand = peerServices.bands.find((band) => band.key === 'appService');
assert.ok(plainBand && peerBand);
assert.ok(peerBand.bottom - peerBand.top > plainBand.bottom - plainBand.top);
peerServices.positions
  .filter((node) => node.layer === 'appService')
  .forEach((node) => {
    assert.ok(peerBand.bottom - (node.y + LAYOUT_NODE.height / 2) >= peerLaneExtra(2));
  });

const shallowLayers = {
  root: [{ id: 'sys' }],
  service: [{ id: 'app-a' }],
  host: [] as Array<{ id: string }>,
  appService: [] as Array<{ id: string }>,
  infrastructure: [] as Array<{ id: string }>,
};

const omittedDepth = packLayeredNodes({
  layers: shallowLayers,
  laneWidth: 900,
});
assert.deepEqual(omittedDepth.bands.map((band) => band.key), [...LAYER_KEYS]);

[0, 6, 1.5].forEach((depth) => {
  const packed = packLayeredNodes({
    layers: shallowLayers,
    laneWidth: 900,
    depth,
  });
  assert.deepEqual(packed.bands.map((band) => band.key), [...LAYER_KEYS]);
});

const depth1 = packLayeredNodes({
  layers: shallowLayers,
  laneWidth: 900,
  depth: 1,
});
assert.deepEqual(depth1.bands.map((band) => band.key), ['root', 'service']);
assert.equal(depth1.positions.length, 2);

const depth2 = packLayeredNodes({
  layers: {
    ...shallowLayers,
    host: [{ id: 'host-01' }],
  },
  laneWidth: 900,
  depth: 2,
});
assert.deepEqual(depth2.bands.map((band) => band.key), ['root', 'service', 'host']);
const depth2Host = depth2.positions.find((node) => node.id === 'host-01');
assert.ok(depth2Host);
assert.equal(resolveBandIndex(depth2Host.y, depth2.bands), 2);

const depth3 = packLayeredNodes({
  layers: {
    ...shallowLayers,
    host: [{ id: 'host-01' }],
    appService: [{ id: 'redis-01' }],
  },
  laneWidth: 900,
  depth: 3,
});
assert.deepEqual(depth3.bands.map((band) => band.key), ['root', 'service', 'host', 'appService']);

[4, 5].forEach((depth) => {
  const packed = packLayeredNodes({
    layers: shallowLayers,
    laneWidth: 900,
    depth,
  });
  assert.deepEqual(packed.bands.map((band) => band.key), [...LAYER_KEYS]);
});

const crossLayer = packLayeredNodes({
  layers: {
    ...shallowLayers,
    host: [{ id: 'host-cross' }],
  },
  laneWidth: 900,
  depth: 1,
});
assert.deepEqual(crossLayer.bands.map((band) => band.key), ['root', 'service', 'host']);
assert.ok(crossLayer.positions.some((node) => node.id === 'host-cross'));
const crossHost = crossLayer.positions.find((node) => node.id === 'host-cross');
assert.ok(crossHost);
assert.equal(resolveBandIndex(crossHost.y, crossLayer.bands), 2);
assert.ok(crossHost.y >= crossLayer.bands[2].top && crossHost.y <= crossLayer.bands[2].bottom);

const expandedBeyond = packLayeredNodes({
  layers: {
    ...shallowLayers,
    host: [{ id: 'host-01' }],
    appService: [{ id: 'redis-expand' }],
    infrastructure: [{ id: 'rack-expand' }],
  },
  laneWidth: 900,
  depth: 2,
});
assert.deepEqual(
  expandedBeyond.bands.map((band) => band.key),
  ['root', 'service', 'host', 'appService', 'infrastructure'],
);
assert.ok(expandedBeyond.positions.some((node) => node.id === 'redis-expand'));
assert.ok(expandedBeyond.positions.some((node) => node.id === 'rack-expand'));
expandedBeyond.positions.forEach((node) => {
  const band = expandedBeyond.bands.find((item) => item.key === node.layer);
  assert.ok(band);
  assert.ok(node.y >= band.top && node.y <= band.bottom);
  assert.equal(resolveBandIndex(node.y, expandedBeyond.bands), expandedBeyond.bands.indexOf(band));
});

console.log('cmdb-app-topology-layer-layout test passed');
