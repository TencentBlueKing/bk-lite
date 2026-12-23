import { expect, it } from 'vitest';
import type { CanvasEdge, CanvasNode } from '../constants/demo-flow';
import { canvasFromDesign, designFromCanvas } from '../constants/demo-flow';
import { getStraightPath, Position } from '@xyflow/react';
import { balanceGatewayTargets, branchBypassLane, branchSourceHandle, edgePathGeometry, layoutNodes } from './flow-designer';

it('多分支含回流时主链仍从左到右且出口与目标可辨认', () => {
  const types = ['start', 'submit', 'parallel_condition', 'branch_route', 'branch_route', 'handle', 'handle', 'converge', 'end'];
  const ids = ['start', 'submit', 'gateway', 'route_a', 'route_b', 'task_a', 'task_b', 'join', 'end'];
  const nodes: CanvasNode[] = ids.map((id, index) => ({
    id, position: { x: index * 180, y: 0 },
    data: { label: id, nodeType: types[index], assignees: [], orSign: false },
  }));
  const pairs = [
    ['start', 'submit'], ['submit', 'task_b'], ['task_b', 'gateway'],
    ['gateway', 'route_a'], ['gateway', 'route_b'],
    ['route_a', 'task_a'], ['route_b', 'join'], ['join', 'end'],
    ['task_a', 'task_b'],
  ];
  const edges: CanvasEdge[] = pairs.map(([source, target], index) => ({ id: `e${index}`, source, target }));
  const arranged = layoutNodes(nodes, edges, 1150);
  const x = (id: string) => arranged.find(node => node.id === id)!.position.x;
  expect(x('start')).toBeLessThan(x('submit'));
  expect(x('submit')).toBeLessThan(x('task_b'));
  expect(x('task_b')).toBeLessThan(x('gateway'));
  expect(x('gateway')).toBeLessThan(x('route_a'));
  expect(x('gateway')).toBeLessThan(x('route_b'));
  expect(x('route_a')).toBeLessThan(x('task_a'));
  expect(x('route_b')).toBeLessThan(x('join'));
  expect(x('join')).toBeLessThan(x('end'));
});

it('包容分支流程整理后保持从左到右的流转顺序', () => {
  const design = {
    nodes: [
      { id: 'start', type: 'start', name: '开始' },
      { id: 'submit', type: 'submit', name: '提单' },
      { id: 'approve', type: 'approval', name: '审批' },
      { id: 'inclusive', type: 'parallel_condition', name: '并行条件' },
      { id: 'task_a', type: 'handle', name: '条件任务甲' },
      { id: 'task_b', type: 'handle', name: '条件任务乙' },
      { id: 'join', type: 'converge', name: '条件汇聚' },
      { id: 'end', type: 'end', name: '结束' },
    ],
    edges: [
      { from: 'start', to: 'submit' }, { from: 'submit', to: 'approve' },
      { from: 'approve', to: 'inclusive' },
      { from: 'inclusive', to: 'task_a', name: '甲' },
      { from: 'inclusive', to: 'task_b', name: '乙' },
      { from: 'inclusive', to: 'end', name: '其他情况', default: true },
      { from: 'task_a', to: 'join' }, { from: 'task_b', to: 'join' },
      { from: 'join', to: 'end' },
    ],
  };
  const canvas = canvasFromDesign(design);
  const arranged = layoutNodes(canvas.nodes, canvas.edges, 1000);
  const x = (id: string) => arranged.find(node => node.id === id)!.position.x;
  expect(x('submit')).toBeGreaterThan(x('start'));
  expect(x('approve')).toBeGreaterThan(x('submit'));
  expect(x('inclusive')).toBeGreaterThan(x('approve'));
  expect(x('task_a')).toBeGreaterThan(x('inclusive'));
  expect(x('task_b')).toBeGreaterThan(x('inclusive'));
  expect(x('join')).toBeGreaterThan(x('task_a'));
  expect(x('join')).toBeGreaterThan(x('task_b'));
  expect(x('end')).toBeGreaterThan(x('join'));
});

it('新增分支时各出口及其独立目标一起外移，目标之间不重叠且连接保持水平', () => {
  const nodes: CanvasNode[] = [
    { id: 'gateway', position: { x: 100, y: 300 }, data: { label: '审批结果', nodeType: 'branch', assignees: [], orSign: false } },
    ...Array.from({ length: 4 }, (_, index) => ({ id: `route${index}`, position: { x: 400, y: 310 },
      data: { label: `分支${index}`, nodeType: 'branch_route', assignees: [], orSign: false } })),
    ...Array.from({ length: 3 }, (_, index) => ({ id: `target${index}`, position: { x: 600, y: 300 },
      data: { label: index ? '选择节点' : '逐行校验', nodeType: index ? 'placeholder' : 'auto', assignees: [], orSign: false } })),
  ];
  const edges: CanvasEdge[] = [
    ...Array.from({ length: 4 }, (_, index) => ({ id: `e${index}`, source: 'gateway', target: `route${index}` })),
    ...Array.from({ length: 3 }, (_, index) => ({ id: `t${index}`, source: `route${index}`, target: `target${index}` })),
  ];
  const arranged = balanceGatewayTargets(nodes, edges);
  const center = (id: string) => {
    const node = arranged.find(candidate => candidate.id === id)!;
    return node.position.y + (node.data.nodeType === 'branch_route' ? 18 : 28);
  };
  for (let index = 0; index < 3; index += 1) expect(center(`route${index}`)).toBe(center(`target${index}`));
  expect(center('route0') + center('route3')).toBe(2 * (300 + 44));
  expect(center('route1') + center('route2')).toBe(2 * (300 + 44));
  expect(center('target1') + 28).toBeLessThan(center('target2') - 28);
});

it('分支出口不会朝目标反方向穿过网关', () => {
  expect(branchSourceHandle(100, 200, 0, 2)).toBe(Position.Right);
  expect(branchSourceHandle(200, 100, 1, 2)).toBe(Position.Right);
  expect(branchSourceHandle(200, 100, 0, 2)).toBe(Position.Top);
  expect(branchSourceHandle(100, 200, 1, 2)).toBe(Position.Bottom);
  expect(branchSourceHandle(100, 80, 0, 2)).toBe(Position.Right);
  expect(branchSourceHandle(100, 120, 1, 2)).toBe(Position.Right);
});

it('同一水平线的默认分支从上方绕开前一分支目标节点', () => {
  expect(branchBypassLane(500, 1100, 100, [{ x: 800, y: 100 }], 40)).toBe(-36);
  expect(branchBypassLane(500, 800, 100, [{ x: 1100, y: 100 }], 170)).toBeUndefined();
});

it('同水平和同垂直轴的连线直接画直线', () => {
  const horizontal = { sourceX: 20, sourceY: 100, targetX: 220, targetY: 100, sourcePosition: Position.Right, targetPosition: Position.Left };
  const vertical = { sourceX: 100, sourceY: 20, targetX: 100, targetY: 220, sourcePosition: Position.Bottom, targetPosition: Position.Top };
  expect(edgePathGeometry(horizontal)[0]).toBe(getStraightPath(horizontal)[0]);
  expect(edgePathGeometry(vertical)[0]).toBe(getStraightPath(vertical)[0]);
});

it.each([
  [{ sourceX: 300, sourceY: 100, targetX: 600, targetY: 106, sourcePosition: Position.Right, targetPosition: Position.Left }, [600, 106]],
  [{ sourceX: 100, sourceY: 300, targetX: 106, targetY: 600, sourcePosition: Position.Bottom, targetPosition: Position.Top }, [106, 600]],
])('端点略微错位时只画水平和垂直线段 %#', (geometry, endpoint) => {
  const path = edgePathGeometry(geometry)[0];
  const points = [...path.matchAll(/[ML]\s*(-?\d+(?:\.\d+)?)[,\s]+(-?\d+(?:\.\d+)?)/g)]
    .map(match => [Number(match[1]), Number(match[2])]);
  expect(points.length).toBeGreaterThan(2);
  const curves = [...path.matchAll(/Q\s*(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)/g)];
  for (const curve of curves) expect(curve.slice(1, 3)).toEqual(curve.slice(3, 5));
  for (let index = 1; index < points.length; index += 1) {
    expect(points[index][0] === points[index - 1][0] || points[index][1] === points[index - 1][1]).toBe(true);
  }
  expect(points.at(-1)).toEqual(endpoint);
});

it('手选不同方向的连接点即使坐标接近也保留终点入线方向', () => {
  const path = edgePathGeometry({ sourceX: 100, sourceY: 40, targetX: 300, targetY: 40,
    sourcePosition: Position.Right, targetPosition: Position.Top })[0];
  expect(path).not.toBe(getStraightPath({ sourceX: 100, sourceY: 40, targetX: 300, targetY: 40 })[0]);
});

it('条件分支卡片到目标节点始终位于同一水平线', () => {
  const [path, cardX, cardY] = edgePathGeometry({
    sourceX: 300, sourceY: 80, targetX: 620, targetY: 200,
    sourcePosition: Position.Top, targetPosition: Position.Left, isBranch: true,
  });
  expect(cardX).toBeGreaterThan(300);
  expect(cardX).toBeLessThan(620);
  expect(cardY).toBe(200);
  expect(path).toMatch(/L 620 200$/);
});

it('拖动条件分支线时水平段和分支框一起移动且两端仍连接节点', () => {
  const [path, cardX, cardY] = edgePathGeometry({
    sourceX: 300, sourceY: 80, targetX: 620, targetY: 200,
    sourcePosition: Position.Top, targetPosition: Position.Left, isBranch: true, routeOffsetY: -40,
  });
  expect(path).toBe('M 300 80 L 300 160 L 620 160 L 620 200');
  expect([cardX, cardY]).toEqual([460, 160]);
});

it('分支线可沿横纵两个方向拖动控制点', () => {
  const [path, cardX, cardY] = edgePathGeometry({
    sourceX: 300, sourceY: 80, targetX: 620, targetY: 200,
    sourcePosition: Position.Top, targetPosition: Position.Left, isBranch: true,
    routeOffsetX: 48, routeOffsetY: -40,
  });
  expect(path).toBe('M 300 80 L 508 80 L 508 160 L 620 160 L 620 200');
  expect([cardX, cardY]).toEqual([508, 160]);
});

it('长流程在给定画布宽度内折行，反向行仍保持原有流转方向', () => {
  const nodes: CanvasNode[] = Array.from({ length: 12 }, (_, index) => ({
    id: `node_${index}`,
    position: { x: index * 250, y: 0 },
    data: { label: `节点${index}`, nodeType: index === 0 ? 'start' : index === 11 ? 'end' : 'manual', assignees: [], orSign: false },
  }));
  const edges: CanvasEdge[] = Array.from({ length: 11 }, (_, index) => ({
    id: `edge_${index}`, source: `node_${index}`, target: `node_${index + 1}`,
  }));
  const arranged = layoutNodes(nodes, edges, 800);
  expect(Math.max(...arranged.map(node => node.position.x + 148))).toBeLessThanOrEqual(800);
  expect(new Set(arranged.map(node => node.position.y)).size).toBeGreaterThan(1);
  expect(arranged.find(node => node.id === 'node_4')!.position.x).toBeGreaterThan(arranged.find(node => node.id === 'node_5')!.position.x);
  expect(designFromCanvas(arranged, edges).edges.map(edge => [edge.from, edge.to])).toEqual(edges.map(edge => [edge.source, edge.target]));
});

it('短流程保持审批与分支网关邻接，即使画布较窄也不从两者之间折行', () => {
  const types = ['start', 'submit', 'approval', 'branch', 'manual', 'manual', 'end'];
  const nodes: CanvasNode[] = types.map((type, index) => ({
    id: `node_${index}`, position: { x: index * 200, y: 0 },
    data: { label: type, nodeType: type, assignees: [], orSign: false },
  }));
  const edges: CanvasEdge[] = [
    { id: 'e0', source: 'node_0', target: 'node_1' },
    { id: 'e1', source: 'node_1', target: 'node_2' },
    { id: 'e2', source: 'node_2', target: 'node_3' },
    { id: 'e3', source: 'node_3', target: 'node_4' },
    { id: 'e4', source: 'node_3', target: 'node_5', data: { isDefault: true } },
    { id: 'e5', source: 'node_4', target: 'node_6' },
    { id: 'e6', source: 'node_5', target: 'node_6' },
  ];
  const arranged = layoutNodes(nodes, edges, 480);
  const approval = arranged.find(node => node.id === 'node_2')!;
  const gateway = arranged.find(node => node.id === 'node_3')!;
  const firstBranch = arranged.find(node => node.id === 'node_4')!;
  expect(approval.position.x).toBeLessThan(gateway.position.x);
  expect(gateway.position.x).toBeLessThan(firstBranch.position.x);
  expect(Math.abs(approval.position.y - gateway.position.y)).toBeLessThan(220);
});

it('长分支流程保持主链方向，避免蛇形折返造成分支交叉', () => {
  const nodes: CanvasNode[] = Array.from({ length: 11 }, (_, index) => ({
    id: `n${index}`, position: { x: index * 200, y: 0 },
    data: { label: `节点${index}`, nodeType: index === 4 ? 'branch' : index === 0 ? 'start' : index === 10 ? 'end' : 'manual', assignees: [], orSign: false },
  }));
  const edges: CanvasEdge[] = Array.from({ length: 10 }, (_, index) => ({ id: `e${index}`, source: `n${index}`, target: `n${index + 1}` }));
  const arranged = layoutNodes(nodes, edges, 800);
  expect(arranged.find(node => node.id === 'n3')!.position.x).toBeLessThan(arranged.find(node => node.id === 'n4')!.position.x);
  expect(arranged.find(node => node.id === 'n4')!.position.x).toBeLessThan(arranged.find(node => node.id === 'n5')!.position.x);
  expect(arranged.every((node, index) => index === 0 || node.position.x >= arranged[index - 1].position.x)).toBe(true);
});

it('分支汇入结束时两个出口在网关上下对称', () => {
  const types = ['start', 'branch', 'auto', 'end'];
  const nodes: CanvasNode[] = types.map((type, index) => ({
    id: type, position: { x: index * 200, y: 0 },
    data: { label: type, nodeType: type, assignees: [], orSign: false },
  }));
  const edges: CanvasEdge[] = [
    { id: 'e1', source: 'start', target: 'branch' },
    { id: 'e2', source: 'branch', target: 'auto' },
    { id: 'e3', source: 'branch', target: 'end', data: { isDefault: true } },
    { id: 'e4', source: 'auto', target: 'end' },
  ];
  const arranged = layoutNodes(nodes, edges, 900);
  const center = (type: string) => arranged.find(node => node.id === type)!.position.y + (type === 'branch' ? 88 : 56) / 2;
  expect(center('auto')).toBeLessThan(center('branch'));
  expect(center('end')).toBe(center('branch'));
});

it('独立分支卡片的上下两路和后续处理节点保持对齐', () => {
  const types = ['branch', 'branch_route', 'branch_route', 'auto', 'end'];
  const nodes: CanvasNode[] = types.map((type, index) => ({
    id: ['gateway', 'upper', 'lower', 'work', 'end'][index], position: { x: index * 200, y: 0 },
    data: { label: type, nodeType: type, assignees: [], orSign: false },
  }));
  const edges: CanvasEdge[] = [
    { id: 'upper-in', source: 'gateway', target: 'upper' },
    { id: 'upper-out', source: 'upper', target: 'work' },
    { id: 'lower-in', source: 'gateway', target: 'lower', data: { isDefault: true } },
    { id: 'lower-out', source: 'lower', target: 'end' },
    { id: 'work-end', source: 'work', target: 'end' },
  ];
  const arranged = layoutNodes(nodes, edges, 1000);
  const center = (id: string) => {
    const node = arranged.find(candidate => candidate.id === id)!;
    return node.position.y + (node.data.nodeType === 'branch' ? 44 : node.data.nodeType === 'branch_route' ? 18 : 28);
  };
  expect(center('upper')).toBe(center('work'));
  expect((center('upper') + center('lower')) / 2).toBe(center('gateway'));
  expect(center('end')).toBe(center('gateway'));
});

it('多分支的待选择节点在窄画布内排布并与各自分支对齐', () => {
  const nodes: CanvasNode[] = [
    { id: 'start', type: 'itsm', position: { x: 0, y: 0 }, data: { label: '开始', nodeType: 'start', assignees: [], orSign: false } },
    { id: 'gateway', type: 'itsm', position: { x: 200, y: 0 }, data: { label: '审批结果', nodeType: 'branch', assignees: [], orSign: false } },
    ...Array.from({ length: 4 }, (_, index) => ({ id: `route${index}`, type: 'itsm', position: { x: 400, y: index * 100 },
      data: { label: `分支${index}`, nodeType: 'branch_route', assignees: [], orSign: false } })),
    ...Array.from({ length: 4 }, (_, index) => ({ id: `target${index}`, type: 'itsm', position: { x: 600, y: index * 100 },
      data: { label: '选择节点', nodeType: 'placeholder', assignees: [], orSign: false } })),
  ];
  const edges: CanvasEdge[] = [
    { id: 'entry', source: 'start', target: 'gateway' },
    ...Array.from({ length: 4 }, (_, index) => ({ id: `branch${index}`, source: 'gateway', target: `route${index}` })),
    ...Array.from({ length: 4 }, (_, index) => ({ id: `out${index}`, source: `route${index}`, target: `target${index}` })),
  ];
  const arranged = layoutNodes(nodes, edges, 800);
  expect(Math.max(...arranged.map(node => node.position.x + (node.data.nodeType === 'branch' ? 160 : node.data.nodeType === 'branch_route' ? 88 : 148)))).toBeLessThanOrEqual(800);
  for (let index = 0; index < 4; index += 1) {
    const route = arranged.find(node => node.id === `route${index}`)!;
    const target = arranged.find(node => node.id === `target${index}`)!;
    expect(route.position.y + 18).toBe(target.position.y + 28);
  }
});

it('上路处理节点进入汇合节点上方时只有一个直角', () => {
  const [path] = edgePathGeometry({ sourceX: 200, sourceY: 100, targetX: 420, targetY: 180,
    sourcePosition: Position.Right, targetPosition: Position.Top });
  expect(path).toBe('M 200 100 L 420 100 L 420 180');
  const [lowerPath] = edgePathGeometry({ sourceX: 200, sourceY: 260, targetX: 420, targetY: 180,
    sourcePosition: Position.Right, targetPosition: Position.Bottom });
  expect(lowerPath).toBe('M 200 260 L 420 260 L 420 180');
});

it.each([2, 3, 4, 5])('%i 条分支按优先级围绕网关中心线对称排布', (count) => {
  const nodes: CanvasNode[] = ['branch', ...Array.from({ length: count }, (_, index) => `target${index}`)].map((id, index) => ({
    id, position: { x: index ? 400 : 100, y: 0 },
    data: { label: id, nodeType: index ? 'manual' : 'branch', assignees: [], orSign: false },
  }));
  const edges: CanvasEdge[] = Array.from({ length: count }, (_, index) => ({
    id: `e${index}`, source: 'branch', target: `target${index}`, data: index === count - 1 ? { isDefault: true } : undefined,
  }));
  const arranged = layoutNodes(nodes, edges, 900);
  const gateway = arranged.find(node => node.id === 'branch')!;
  const centerY = gateway.position.y + 88 / 2;
  const offsets = Array.from({ length: count }, (_, index) => arranged.find(node => node.id === `target${index}`)!.position.y + 56 / 2 - centerY);
  expect(offsets).toEqual([...offsets].sort((a, b) => a - b));
  offsets.forEach((offset, index) => expect(offset + offsets[count - 1 - index]).toBe(0));
  if (count % 2) expect(offsets[Math.floor(count / 2)]).toBe(0);
  else expect(offsets).not.toContain(0);
});

it('普通审批节点连接菱形网关时按中心线对齐', () => {
  const nodes: CanvasNode[] = ['approval', 'branch'].map((type, index) => ({
    id: type, position: { x: index * 200, y: 0 },
    data: { label: type, nodeType: type, assignees: [], orSign: false },
  }));
  const arranged = layoutNodes(nodes, [{ id: 'e', source: 'approval', target: 'branch' }], 900);
  const approval = arranged.find(node => node.id === 'approval')!;
  const branch = arranged.find(node => node.id === 'branch')!;
  expect(approval.position.y + 56 / 2).toBe(branch.position.y + 88 / 2);
});
