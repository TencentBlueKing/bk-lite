import { describe, expect, it } from 'vitest';
import {
  buildPermissionCatalog,
  catalogFromStoredRules,
  filterPermissionCatalog,
  listCatalogLeaves,
  listPermissionLeaves,
} from '../permissionTreeUtils';

const cmdbTree = {
  model: {
    name: 'model',
    display_name: 'Model',
    children: [{ name: 'host', display_name: 'Host' }],
  },
  instances: {
    name: 'instances',
    display_name: 'Instance',
    children: [{
      name: 'host_cls',
      display_name: '主机管理',
      children: [{ name: 'linux', display_name: 'Linux' }],
    }],
  },
};

describe('permission catalog', () => {
  it('keeps nested groups instead of flattening path labels', () => {
    const catalog = buildPermissionCatalog(['instances', 'model'], cmdbTree);
    expect(catalog.map((node) => node.title)).toEqual(['Instance', 'Model']);
    expect(catalog[0].children[0].title).toBe('主机管理');
    expect(catalog[0].children[0].children[0]).toMatchObject({
      title: 'Linux',
      leaf: { module: 'instances', subModule: 'linux', label: 'Instance / 主机管理 / Linux' },
    });
    expect(listCatalogLeaves(catalog).map((leaf) => leaf.label)).toEqual([
      'Instance / 主机管理 / Linux',
      'Model / Host',
    ]);
  });

  it('keeps parent groups when a nested type matches the search', () => {
    const catalog = buildPermissionCatalog(['instances', 'model'], cmdbTree);
    const filtered = filterPermissionCatalog(catalog, 'Linux');
    expect(filtered).toHaveLength(1);
    expect(filtered[0].title).toBe('Instance');
    expect(filtered[0].children[0].title).toBe('主机管理');
    expect(filtered[0].children[0].children[0].title).toBe('Linux');
  });

  it('rebuilds a preview catalog from stored nested and flat rules', () => {
    expect(catalogFromStoredRules({
      instances: {
        host: {
          linux: [{ id: 'h1', name: 'host-1', permission: ['View'] }],
        },
      },
      skill: [{ id: '12', name: 'Kubernetes 数据汇总', permission: ['View', 'Operate'] }],
    })).toEqual([
      {
        name: 'instances',
        display_name: 'instances',
        children: [{
          name: 'host',
          display_name: 'host',
          children: [{ name: 'linux', display_name: 'linux' }],
        }],
      },
      { name: 'skill', display_name: 'skill' },
    ]);
  });

  it.each([
    ['instance', '采集实例', 'file', '文件采集'],
    ['policy', '日志策略', 'file', '文件采集'],
    ['instance', '节点', '7', '云区域'],
  ])('keeps %s / %s selectable with empty children', (module, title, id, name) => {
    const tree = {
      [module]: {
        name: module,
        display_name: title,
        children: [{ name: id, display_name: name, children: [] }],
      },
    };
    const expected = [{ module, subModule: id, path: [module, id], label: `${title} / ${name}` }];
    expect(listPermissionLeaves([module], tree)).toEqual(expected);
    expect(listCatalogLeaves(buildPermissionCatalog([module], tree))).toEqual(expected);
  });

  it('does not treat an empty collect-task group as a selectable leaf', () => {
    const tree = {
      task: {
        name: 'task',
        display_name: '采集任务',
        children: [
          { name: 'custom_script', display_name: '自定义', children: [] },
          {
            name: 'k8s',
            display_name: '容器',
            children: [{ name: 'docker', display_name: 'Docker' }],
          },
        ],
      },
    };
    expect(listCatalogLeaves(buildPermissionCatalog(['task'], tree)).map((leaf) => leaf.subModule)).toEqual(['docker']);
    expect(listPermissionLeaves(['task'], tree).map((leaf) => leaf.subModule)).toEqual(['docker']);
  });

  it('does not treat an empty instance classification as a selectable leaf', () => {
    const catalog = buildPermissionCatalog(['instances'], {
      instances: {
        name: 'instances',
        display_name: 'Instance',
        children: [
          { name: 'empty_cls', display_name: '空分组', children: [] },
          {
            name: 'host_cls',
            display_name: '主机管理',
            children: [{ name: 'linux', display_name: 'Linux' }],
          },
        ],
      },
    });
    expect(listCatalogLeaves(catalog).map((leaf) => leaf.subModule)).toEqual(['linux']);
    expect(listPermissionLeaves(['instances'], {
      instances: {
        name: 'instances',
        display_name: 'Instance',
        children: [
          { name: 'empty_cls', display_name: '空分组', children: [] },
          {
            name: 'host_cls',
            display_name: '主机管理',
            children: [{ name: 'linux', display_name: 'Linux' }],
          },
        ],
      },
    }).map((leaf) => leaf.subModule)).toEqual(['linux']);
  });

  it('does not change the leaf list used by grant editing', () => {
    expect(listPermissionLeaves(['studio', 'instance'], {
      studio: { name: 'studio', display_name: 'Studio' },
      instance: {
        name: 'instance',
        display_name: 'Instance',
        children: [{
          name: 'host',
          display_name: 'Host',
          children: [{ name: 'linux', display_name: 'Linux' }],
        }],
      },
    })).toEqual([
      { module: 'studio', path: ['studio'], label: 'Studio' },
      { module: 'instance', subModule: 'linux', path: ['instance', 'host', 'linux'], label: 'Instance / Host / Linux' },
    ]);
  });
});
