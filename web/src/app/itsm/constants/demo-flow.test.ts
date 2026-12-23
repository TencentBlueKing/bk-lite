import { describe, expect, it } from 'vitest';
import en from '../locales/en.json';
import { canvasFromDesign, createDemoFlow, designFromCanvas, type FlowDesign } from './demo-flow';

it('新建流程的示例节点名称跟随界面语言', () => {
  const translate = (id: string, fallback?: string) => {
    const value = id.split('.').reduce<unknown>((current, part) =>
      current && typeof current === 'object' ? (current as Record<string, unknown>)[part] : undefined,
    en);
    return typeof value === 'string' ? value : fallback || id;
  };
  expect(createDemoFlow(translate).nodes.map(node => node.name)).toEqual([
    'Start', 'Submit request', 'Department approval', 'Handle request', 'End',
  ]);
});

it('未命名的分支在英文画布显示英文且不写入流程配置', () => {
  const design: FlowDesign = { nodes: [{ id: 'gateway', type: 'branch', name: 'Gateway' }, { id: 'target', type: 'manual', name: 'Handle' }], edges: [{ from: 'gateway', to: 'target', default: true }] };
  const canvas = canvasFromDesign(design, (key, fallback) => key === 'itsm.branch.other' ? 'Otherwise' : fallback || key);
  expect(canvas.nodes.find(node => node.data.nodeType === 'branch_route')?.data.label).toBe('Otherwise');
  expect(designFromCanvas(canvas.nodes, canvas.edges).edges[0]).toMatchObject(design.edges[0]);
  expect(designFromCanvas(canvas.nodes, canvas.edges).edges[0].name).toBeUndefined();
});

describe('流程配置往返', () => {
  it('保存完整画布坐标后重开，所有节点和分支卡片一起恢复位置', () => {
    const design: FlowDesign = { nodes: [
      { id: 'gateway', type: 'branch', name: '审批结果' }, { id: 'target', type: 'manual', name: '处理' },
    ], edges: [{ from: 'gateway', to: 'target', name: '通过' }] };
    const canvas = canvasFromDesign(design);
    canvas.nodes.find(node => node.id === 'gateway')!.position = { x: 200, y: 300 };
    canvas.nodes.find(node => node.id === 'target')!.position = { x: 780, y: 160 };
    canvas.nodes.find(node => node.data.nodeType === 'branch_route')!.position = { x: 480, y: 160 };
    const saved = designFromCanvas(canvas.nodes, canvas.edges, undefined, true);
    const restored = canvasFromDesign(saved);
    expect(restored.nodes.map(node => [node.id, node.position])).toEqual(canvas.nodes.map(node => [node.id, node.position]));
  });
  it('删除分支目标后保留可重新连接的分支和条件', () => {
    const design: FlowDesign = { nodes: [
      { id: 'gateway', type: 'branch', name: '审批结果' },
      { id: 'target', type: 'placeholder', name: '选择节点' },
      { id: 'reuse', type: 'manual', name: '复用节点' },
    ], edges: [{ from: 'gateway', to: 'target', name: '通过', condition: { logic: 'and', items: [{ field: 'result', op: '=', value: 'approve' }] } }] };
    const canvas = canvasFromDesign(design);
    const branch = canvas.nodes.find(node => node.data.nodeType === 'branch_route')!;
    expect(branch).toBeDefined();
    const detached = designFromCanvas(canvas.nodes.filter(node => node.id !== 'target'), canvas.edges.filter(edge => edge.target !== 'target'));
    expect(detached.edges).toHaveLength(0);
    expect(detached.settings?.pending_branches).toEqual([expect.objectContaining({ gateway_id: 'gateway', id: branch.id, name: '通过' })]);
    const restored = canvasFromDesign(detached);
    expect(restored.nodes.some(node => node.id === branch.id)).toBe(true);
    const reconnected = designFromCanvas(restored.nodes, [...restored.edges, { id: 'new', source: branch.id, target: 'reuse' }]);
    expect(reconnected.edges).toEqual([expect.objectContaining({ from: 'gateway', to: 'reuse', name: '通过' })]);
  });

  it('分支卡片拖动后保存再加载保留位置，发布边仍从网关直达目标', () => {
    const design: FlowDesign = { nodes: [
      { id: 'gateway', type: 'branch', name: '审批结果' }, { id: 'target', type: 'manual', name: '处理' },
    ], edges: [{ from: 'gateway', to: 'target', default: true }] };
    const canvas = canvasFromDesign(design);
    const route = canvas.nodes.find(node => node.data.nodeType === 'branch_route')!;
    route.position = { x: 420, y: -120 };
    const saved = designFromCanvas(canvas.nodes, canvas.edges);
    expect(saved.edges).toEqual([expect.objectContaining({ from: 'gateway', to: 'target', branch_id: route.id,
      branch_x: 420, branch_y: -120 })]);
    expect(saved.nodes).toHaveLength(2);
    expect(canvasFromDesign(saved).nodes.find(node => node.id === route.id)?.position).toEqual({ x: 420, y: -120 });
  });
  it('编辑画布不丢失字段权限和自动节点配置', () => {
    const design: FlowDesign = { nodes: [
      { id: 'approval_1', type: 'approval', name: '审批', field_perm: { secret: 'read' }, actions: ['approve', 'reject'] },
      { id: 'auto_1', type: 'auto', name: '写表', auto: { kind: 'table', table_key: 'result' } },
    ], edges: [{ from: 'approval_1', to: 'auto_1' }] };
    const canvas = canvasFromDesign(design);
    expect(designFromCanvas(canvas.nodes, canvas.edges)).toEqual(design);
  });

  it('连线手选的四侧连接点保存后可回显', () => {
    const design: FlowDesign = { nodes: [
      { id: 'a', type: 'manual', name: '处理' }, { id: 'b', type: 'end', name: '结束' },
    ], edges: [{ from: 'a', to: 'b', source_handle: 'bottom', target_handle: 'top' }] };
    const canvas = canvasFromDesign(design);
    expect(canvas.edges[0]).toMatchObject({ sourceHandle: 'bottom', targetHandle: 'top' });
    expect(designFromCanvas(canvas.nodes, canvas.edges)).toEqual(design);
  });

  it('分支线拖动位置保存后可回显', () => {
    const design: FlowDesign = { nodes: [
      { id: 'gateway', type: 'branch', name: '分支网关' }, { id: 'target', type: 'manual', name: '处理' },
    ], edges: [{ from: 'gateway', to: 'target', name: '通过', route_offset_x: 48, route_offset_y: -24 }] };
    const canvas = canvasFromDesign(design);
    expect(canvas.edges[0].data?.routeOffsetY).toBe(-24);
    expect(canvas.edges[0].data?.routeOffsetX).toBe(48);
    expect(designFromCanvas(canvas.nodes, canvas.edges)).toMatchObject({ nodes: design.nodes,
      edges: [expect.objectContaining(design.edges[0])] });
  });
});
