import React from 'react';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { FlowDesign } from '../constants/demo-flow';
import { FlowDesigner } from './flow-designer';

const rendered = vi.hoisted(() => ({
  nodes: [] as Array<{ id: string; position: { x: number; y: number }; data: { label: string; nodeType: string } }>,
  edges: [] as Array<{ source: string; target: string; sourceHandle?: string; targetHandle?: string; markerEnd?: { type: string; color?: string }; data?: { feedbackLaneY?: number } }>,
}));

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => ({
  'itsm.node.branch': '分支网关', 'itsm.node.manual': '手动节点',
  'itsm.node.parallel': '并行网关', 'itsm.node.parallel_condition': '并行条件网关', 'itsm.node.converge': '汇聚网关',
}[key] || key) }) }));

vi.mock('./node-settings', async importOriginal => ({
  ...await importOriginal<typeof import('./node-settings')>(),
  NodeSettings: () => null,
}));

vi.mock('@xyflow/react', async importOriginal => {
  const original = await importOriginal<typeof import('@xyflow/react')>();
  return {
    ...original,
    useReactFlow: () => ({ screenToFlowPosition: ({ x, y }: { x: number; y: number }) => ({ x, y }) }),
    useNodeId: () => 'branch_3',
    NodeToolbar: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
    Handle: () => null,
    ReactFlow: ({ nodes, edges, nodeTypes, onNodeClick, onEdgeClick, onNodesChange, onEdgesChange, onDrop, onNodeDragStart, onNodeDragStop, onReconnect, onConnect }: {
      nodes: Array<{ id: string; position: { x: number; y: number }; data: { label: string; nodeType: string } }>;
      edges: Array<{ id: string; source: string; target: string; sourceHandle?: string; targetHandle?: string; markerEnd?: { type: string; color?: string }; data?: { branchName?: string; isBranch?: boolean; feedbackLaneY?: number } }>;
      nodeTypes: Record<string, React.ComponentType<{ id: string; data: object; selected: boolean }>>;
      onNodeClick: (event: React.MouseEvent, node: object) => void;
      onEdgeClick: (event: React.MouseEvent, edge: object) => void;
      onNodesChange: (changes: Array<{ id: string; type: 'select'; selected: boolean } | { id: string; type: 'position'; position: { x: number; y: number }; dragging: boolean }>) => void;
      onEdgesChange: (changes: Array<{ id: string; type: 'select'; selected: boolean }>) => void;
      onDrop: (event: React.DragEvent) => void;
      onNodeDragStart: () => void;
      onNodeDragStop: () => void;
      onReconnect?: (edge: { id: string; source: string; target: string }, connection: { source: string; target: string; sourceHandle: string; targetHandle: string }) => void;
      onConnect: (connection: { source: string; target: string; sourceHandle: string; targetHandle: string }) => void;
    }) => {
      rendered.nodes = nodes;
      rendered.edges = edges;
      return <div>
      <button onClick={onNodeDragStart}>开始拖动</button>
      <button onClick={() => onNodesChange([{ id: 'a', type: 'position', position: { x: 300, y: 80 }, dragging: true }])}>拖动第一步</button>
      <button onClick={() => onNodesChange([{ id: 'a', type: 'position', position: { x: 500, y: 80 }, dragging: true }])}>拖动第二步</button>
      <button onClick={onNodeDragStop}>结束拖动</button>
      <button onClick={() => onReconnect?.(edges[0], { source: edges[0].source, target: edges[0].target, sourceHandle: 'bottom', targetHandle: 'top' })}>拖动连线端点换边</button>
      <button onClick={() => onConnect({ source: 'gateway', target: 'reuse', sourceHandle: 'right', targetHandle: 'left' })}>网关直接拉线到复用节点</button>
      <button onClick={() => onConnect({ source: nodes.find(node => node.data.nodeType === 'branch_route' && node.data.label === '通过')!.id,
        target: 'reuse', sourceHandle: 'right', targetHandle: 'left' })}>分支卡片拉线到复用节点</button>
      <button onClick={() => onConnect({ source: 'gateway', target: 'a', sourceHandle: 'right', targetHandle: 'left' })}>网关直接拉线到A</button>
      <button onClick={event => onEdgeClick(event, edges[0])}>选中首条线</button>
      <button onClick={() => {
        onNodesChange(nodes.filter(node => node.id === 'gateway' || node.id === 'a').map(node => ({ id: node.id, type: 'select', selected: true })));
        onEdgesChange(edges.filter(edge => edge.source === 'gateway').map(edge => ({ id: edge.id, type: 'select', selected: true })));
      }}>框选网关和出口</button>
      <button onClick={() => onNodesChange([{ id: 'a', type: 'select', selected: true }])}>框选单节点</button>
      <button className="react-flow__node" data-id="gateway" onDrop={onDrop}>拖入网关</button>
      {nodes.map(node => <div key={node.id} className="react-flow__node" data-id={node.id} onDrop={onDrop}>
        <button onClick={event => onNodeClick(event, node)}>{node.data.label} {node.id}</button>
        {['branch', 'placeholder', 'branch_route'].includes(node.data.nodeType) ? React.createElement(nodeTypes.itsm, { id: node.id, data: node.data, selected: node.data.nodeType !== 'branch_route' }) : null}
      </div>)}
      {edges.filter(edge => edge.data?.isBranch).map(edge => <button key={edge.id} onClick={event => onEdgeClick(event, edge)}>编辑{edge.data?.branchName}</button>)}
    </div>;
    },
  };
});

it('空分支可拖入节点，删除虚线框时保留出口', () => {
  const base: FlowDesign = { nodes: [{ id: 'gateway', type: 'branch', name: '分支网关' }], edges: [] };
  let latest = base;
  const view = render(<FlowDesigner design={base} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '添加分支' }));
  const placeholder = latest.nodes.find(node => node.type === 'placeholder');
  expect(placeholder).toBeDefined();
  const draft = latest;
  view.unmount();
  render(<FlowDesigner design={draft} onChange={value => { latest = value; }} />);
  expect(screen.getByRole('button', { name: '选择节点类型' })).toBeTruthy();
  expect(latest.edges).toHaveLength(1);
  fireEvent.drop(screen.getByRole('button', { name: '选择节点类型' }), {
    dataTransfer: { getData: () => JSON.stringify({ type: 'approval', label: '审批节点' }) }, clientX: 300, clientY: 100,
  });
  expect(latest.nodes.find(node => node.id === placeholder?.id)?.type).toBe('approval');
  fireEvent.click(screen.getByRole('button', { name: '添加分支' }));
  expect(latest.nodes.filter(node => node.type === 'placeholder')).toHaveLength(1);
  fireEvent.click(screen.getByRole('button', { name: '删除虚线节点' }));
  expect(latest.nodes.filter(node => node.type === 'placeholder')).toHaveLength(0);
  expect(latest.edges).toHaveLength(1);
  expect(latest.settings?.pending_branches).toEqual([expect.objectContaining({ gateway_id: 'gateway' })]);
});

it('删除分支后的处理节点时保留对应出口', () => {
  const design: FlowDesign = { nodes: [
    { id: 'gateway', type: 'branch', name: '审批结果' },
    { id: 'task', type: 'manual', name: '处理' },
    { id: 'end', type: 'end', name: '结束' },
  ], edges: [
    { from: 'gateway', to: 'task', name: '通过' },
    { from: 'gateway', to: 'end', default: true },
    { from: 'task', to: 'end' },
  ] };
  let latest = design;
  render(<FlowDesigner design={design} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '处理 task' }));
  fireEvent.keyDown(window, { key: 'Delete' });
  expect(latest.nodes.some(node => node.id === 'task')).toBe(false);
  expect(latest.nodes.some(node => node.type === 'placeholder')).toBe(false);
  expect(latest.edges.some(edge => edge.from === 'gateway' && edge.name === '通过')).toBe(false);
  expect(latest.edges.filter(edge => edge.from === 'gateway')).toHaveLength(1);
  expect(latest.settings?.pending_branches).toEqual([expect.objectContaining({ gateway_id: 'gateway', name: '通过' })]);
});

it('删除空框后可从原分支卡片连接已有节点', () => {
  const design: FlowDesign = { settings: { pending_branches: [] }, nodes: [
    { id: 'gateway', type: 'branch', name: '审批结果' },
    { id: 'empty', type: 'placeholder', name: '选择节点' },
    { id: 'reuse', type: 'manual', name: '复用节点' },
    { id: 'end', type: 'end', name: '结束' },
  ], edges: [
    { from: 'gateway', to: 'empty', name: '通过' },
    { from: 'gateway', to: 'end', default: true },
  ] };
  let latest = design;
  render(<FlowDesigner design={design} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '删除虚线节点' }));
  expect(latest.edges.some(edge => edge.to === 'empty')).toBe(false);
  expect(latest.settings?.pending_branches).toEqual([expect.objectContaining({ name: '通过' })]);
  fireEvent.click(screen.getByRole('button', { name: '分支卡片拉线到复用节点' }));
  expect(latest.nodes).toHaveLength(design.nodes.length - 1);
  expect(latest.edges.some(edge => edge.from === 'gateway' && edge.to === 'reuse' && edge.name === '通过')).toBe(true);
  expect(latest.settings?.pending_branches).toEqual([]);
});

it('网关出口不提供提单节点，子流程提交仍可选择', async () => {
  const design: FlowDesign = { nodes: [
    { id: 'gateway', type: 'branch', name: '分支网关' },
    { id: 'empty', type: 'placeholder', name: '选择节点' },
  ], edges: [{ from: 'gateway', to: 'empty', default: true }] };
  let latest = design;
  render(<FlowDesigner design={design} onChange={value => { latest = value; }} />);
  await act(async () => fireEvent.click(screen.getByRole('button', { name: '选择节点类型' })));
  expect(screen.queryByRole('menuitem', { name: 'itsm.node.submit' })).toBeNull();
  expect(screen.getByRole('menuitem', { name: 'itsm.node.subprocess_submit' })).toBeTruthy();
  expect(screen.getByRole('menuitem', { name: 'itsm.node.auto_dispatch' })).toBeTruthy();
  expect(screen.getByRole('menuitem', { name: 'itsm.node.subprocess_handle' })).toBeTruthy();
  expect(screen.getByRole('menuitem', { name: 'itsm.node.knowledge' })).toBeTruthy();
  expect(screen.queryByRole('menuitem', { name: 'itsm.node.parallel' })).toBeNull();
  expect(screen.queryByRole('menuitem', { name: 'itsm.node.end' })).toBeNull();
  fireEvent.drop(screen.getByRole('button', { name: '选择节点类型' }), {
    dataTransfer: { getData: () => JSON.stringify({ type: 'submit', label: '提单节点' }) }, clientX: 300, clientY: 100,
  });
  expect(latest.nodes.find(node => node.id === 'empty')?.type).toBe('placeholder');
  fireEvent.drop(screen.getByRole('button', { name: '拖入网关' }), {
    dataTransfer: { getData: () => JSON.stringify({ type: 'submit', label: '提单节点' }) }, clientX: 300, clientY: 100,
  });
  expect(latest.nodes.some(node => node.type === 'submit')).toBe(false);
});

it('复制普通分支会复制条件，按普通分支数量命名并生成独立虚线目标', () => {
  const condition = { logic: 'and' as const, items: [{ field: 'amount', op: '=', value: 1 }] };
  const design: FlowDesign = { nodes: [
    { id: 'gateway', type: 'branch', name: '审批结果' },
    { id: 'a', type: 'manual', name: 'A' },
    { id: 'end', type: 'end', name: '结束' },
  ], edges: [
    { from: 'gateway', to: 'a', name: '自定义名称', condition },
    { from: 'gateway', to: 'end', default: true },
  ] };
  let latest = design;
  render(<FlowDesigner design={design} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '编辑自定义名称' }));
  fireEvent.click(screen.getAllByRole('button', { name: '复制分支' })[0]);
  const outgoing = latest.edges.filter(edge => edge.from === 'gateway');
  expect(outgoing).toHaveLength(3);
  expect(outgoing[1]).toMatchObject({ name: '分支2', condition });
  expect(outgoing[1].default).not.toBe(true);
  expect(latest.nodes.find(node => node.id === outgoing[1].to)?.type).toBe('placeholder');
  expect(outgoing[2]).toMatchObject({ to: 'end', default: true });
});

it('已有三个普通分支时复制得到分支4', () => {
  const design: FlowDesign = { nodes: [
    { id: 'gateway', type: 'branch', name: '审批结果' },
    ...['a', 'b', 'c'].map(id => ({ id, type: 'manual', name: id })),
    { id: 'end', type: 'end', name: '结束' },
  ], edges: [
    ...['a', 'b', 'c'].map((to, index) => ({ from: 'gateway', to, name: `分支${index + 1}` })),
    { from: 'gateway', to: 'end', default: true },
  ] };
  let latest = design;
  render(<FlowDesigner design={design} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '编辑分支2' }));
  fireEvent.click(screen.getAllByRole('button', { name: '复制分支' })[0]);
  expect(latest.edges.filter(edge => edge.from === 'gateway').map(edge => edge.name)).toEqual(['分支1', '分支2', '分支4', '分支3', undefined]);
});

it('复制默认分支只产生普通分支，删除默认分支后末条接替默认', () => {
  const design: FlowDesign = { nodes: [
    { id: 'gateway', type: 'branch', name: '审批结果' },
    { id: 'a', type: 'manual', name: 'A' },
    { id: 'end', type: 'end', name: '结束' },
  ], edges: [
    { from: 'gateway', to: 'a', name: '分支1' },
    { from: 'gateway', to: 'end', default: true },
  ] };
  let latest = design;
  render(<FlowDesigner design={design} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '编辑其他情况' }));
  fireEvent.click(screen.getAllByRole('button', { name: '复制分支' })[0]);
  expect(latest.edges.filter(edge => edge.from === 'gateway' && edge.default)).toHaveLength(1);
  expect(latest.edges.filter(edge => edge.from === 'gateway' && !edge.default).map(edge => edge.name)).toEqual(['分支1', '分支2']);
  fireEvent.click(screen.getByRole('button', { name: '编辑其他情况' }));
  fireEvent.click(screen.getAllByRole('button', { name: '删除分支' })[0]);
  const outgoing = latest.edges.filter(edge => edge.from === 'gateway');
  expect(outgoing).toHaveLength(2);
  expect(outgoing[1]).toMatchObject({ to: latest.nodes.find(node => node.type === 'placeholder')?.id, name: '其他情况', default: true });
});

it('关闭默认开关后由上一条接替，当前分支留在面板里', () => {
  const design: FlowDesign = { nodes: [
    { id: 'gateway', type: 'branch', name: '审批结果' },
    { id: 'a', type: 'manual', name: 'A' }, { id: 'b', type: 'manual', name: 'B' },
    { id: 'end', type: 'end', name: '结束' },
  ], edges: [
    { from: 'gateway', to: 'a', name: '分支1' },
    { from: 'gateway', to: 'b', name: '分支2', condition: { logic: 'and', items: [{ field: '标题', op: 'eq', value: '紧急' }] } },
    { from: 'gateway', to: 'end', name: '分支3', default: true },
  ] };
  let latest = design;
  render(<FlowDesigner design={design} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '编辑分支3' }));
  fireEvent.click(screen.getByRole('switch', { name: '默认分支' }));
  const outgoing = latest.edges.filter(edge => edge.from === 'gateway');
  expect(outgoing.map(edge => edge.to)).toEqual(['a', 'b', 'end']);
  expect(outgoing[1]).toMatchObject({ to: 'b', name: '分支2', default: true });
  expect(outgoing[1].condition).toBeUndefined();
  expect(outgoing[2]).toMatchObject({ to: 'end', name: '分支3' });
  expect(outgoing[2].default).toBeUndefined();
  expect(screen.getByRole('switch', { name: '默认分支' }).getAttribute('aria-checked')).toBe('false');
  expect(screen.getByRole('status').textContent).toBe('默认分支改为「分支2」，其条件已清除');
  expect(screen.getByRole('button', { name: '添加' })).toBeTruthy();
});

it('排序只改变条件优先级，分支名称与画布位置不变，默认分支固定最后', () => {
  const design: FlowDesign = { nodes: [
    { id: 'gateway', type: 'branch', name: '审批结果' },
    { id: 'a', type: 'manual', name: 'A' }, { id: 'b', type: 'manual', name: 'B' },
    { id: 'end', type: 'end', name: '结束' },
  ], edges: [
    { from: 'gateway', to: 'a', name: '分支1' },
    { from: 'gateway', to: 'b', name: '分支2' },
    { from: 'gateway', to: 'end', default: true },
  ] };
  let latest = design;
  const view = render(<FlowDesigner design={design} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '审批结果 gateway' }));
  expect(screen.queryByRole('button', { name: '排序分支' })).toBeNull();
  expect(screen.getByRole('button', { name: '排序分支1' }).parentElement?.textContent).toContain('分支1');
  expect(screen.getByRole('button', { name: '排序分支2' }).parentElement?.textContent).toContain('分支2');
  expect(screen.getByRole('button', { name: '排序分支1' }).parentElement?.textContent).toContain('A');
  expect(screen.getByRole('button', { name: '排序分支2' }).parentElement?.textContent).toContain('B');
  const positions = new Map(rendered.nodes.map(node => [node.id, { ...node.position }]));
  expect(screen.queryByRole('button', { name: '上移1' })).toBeNull();
  expect(screen.getByRole('button', { name: '排序其他情况' })).toBeTruthy();
  expect(screen.getByRole('button', { name: '排序其他情况' }).parentElement?.textContent).toContain('结束');
  expect(rendered.nodes.map(node => [node.id, node.position])).toEqual([...positions].map(([id, position]) => [id, position]));
  view.unmount();
  render(<FlowDesigner design={latest} onChange={() => undefined} />);
  for (const node of rendered.nodes) expect(node.position, node.id).toEqual(positions.get(node.id));
});

it('未手动命名的分支改优先级后仍指向原节点', () => {
  const design: FlowDesign = { nodes: [
    { id: 'gateway', type: 'branch', name: '审批结果' },
    { id: 'work', type: 'auto', name: '逐行校验' },
    { id: 'pending', type: 'placeholder', name: '选择节点' },
    { id: 'end', type: 'end', name: '结束' },
  ], edges: [
    { from: 'gateway', to: 'work' },
    { from: 'gateway', to: 'pending' },
    { from: 'gateway', to: 'end', default: true },
  ] };
  let latest = design;
  const view = render(<FlowDesigner design={design} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '审批结果 gateway' }));
  expect(screen.getByRole('button', { name: '排序分支1' })).toBeTruthy();
  expect(screen.getByRole('button', { name: '排序分支2' })).toBeTruthy();
  view.unmount();
  render(<FlowDesigner design={latest} onChange={() => undefined} />);
  expect(screen.getByRole('button', { name: '编辑分支1' })).toBeTruthy();
  expect(screen.getByRole('button', { name: '编辑分支2' })).toBeTruthy();
});

it('两条出口也能调整顺序，并把兜底改到任意一条', () => {
  const design: FlowDesign = { nodes: [
    { id: 'gateway', type: 'branch', name: '审批结果' },
    { id: 'work', type: 'manual', name: '处理' }, { id: 'end', type: 'end', name: '结束' },
  ], edges: [{ from: 'gateway', to: 'work', name: '分支1' }, { from: 'gateway', to: 'end', default: true }] };
  let latest = design;
  render(<FlowDesigner design={design} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '审批结果 gateway' }));
  expect(screen.getByRole('button', { name: '分支优先级说明' })).toBeTruthy();
  expect(screen.getByRole('button', { name: '排序分支1' })).toBeTruthy();
  expect(screen.getByRole('button', { name: '排序其他情况' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: '上移1' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '设为默认1' }));
  const outgoing = latest.edges.filter(edge => edge.from === 'gateway');
  expect(outgoing.map(edge => edge.to)).toEqual(['work', 'end']);
  expect(outgoing[0]).toMatchObject({ to: 'work', name: '分支1', default: true });
  expect(outgoing[0].condition).toBeUndefined();
  expect(outgoing[1].default).toBeUndefined();
});

it('把基础节点拖到网关上会建立出口并保留所选节点类型', () => {
  const design: FlowDesign = { nodes: [{ id: 'gateway', type: 'branch', name: '审批结果' }], edges: [] };
  let latest = design;
  render(<FlowDesigner design={design} onChange={value => { latest = value; }} />);
  fireEvent.drop(screen.getByRole('button', { name: '拖入网关' }), {
    dataTransfer: { getData: () => JSON.stringify({ type: 'approval', label: '审批节点' }) },
    clientX: 300, clientY: 100,
  });
  const approval = latest.nodes.find(node => node.type === 'approval');
  expect(approval).toBeDefined();
  expect(latest.edges).toEqual([expect.objectContaining({ from: 'gateway', to: approval?.id, default: true })]);
});

it('新建分支网关自动带条件分支和其他情况两个空框', () => {
  const base: FlowDesign = { nodes: [{ id: 'start', type: 'start', name: '开始' }], edges: [] };
  let latest = base;
  render(<FlowDesigner design={base} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '分支网关' }));
  const gateway = latest.nodes.find(node => node.type === 'branch');
  expect(gateway).toBeDefined();
  expect(latest.nodes.filter(node => node.type === 'placeholder')).toHaveLength(2);
  const outgoing = latest.edges.filter(edge => edge.from === gateway?.id);
  expect(outgoing).toHaveLength(2);
  expect(outgoing[0].default).not.toBe(true);
  expect(outgoing[1].default).toBe(true);
  expect(outgoing.every(edge => latest.nodes.some(node => node.id === edge.to && node.type === 'placeholder'))).toBe(true);
  const viewGateway = rendered.nodes.find(node => node.id === gateway?.id);
  const placeholders = rendered.nodes.filter(node => outgoing.some(edge => edge.to === node.id));
  expect((placeholders[0].position.y + 28 + placeholders[1].position.y + 28) / 2).toBe(viewGateway!.position.y + 44);
});

it('拖动连线端点换连接点后保存回显', () => {
  const base: FlowDesign = { nodes: [{ id: 'a', type: 'manual', name: '处理' }, { id: 'b', type: 'end', name: '结束' }], edges: [{ from: 'a', to: 'b' }] };
  let latest = base;
  const view = render(<FlowDesigner design={base} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '拖动连线端点换边' }));
  expect(latest.edges[0]).toMatchObject({ source_handle: 'bottom', target_handle: 'top' });
  view.unmount();
  render(<FlowDesigner design={latest} onChange={() => undefined} />);
  expect(rendered.edges[0]).toMatchObject({ sourceHandle: 'bottom', targetHandle: 'top' });
});

it('选中连线后右侧可直接选择起点和终点方位', () => {
  const base: FlowDesign = { nodes: [{ id: 'a', type: 'manual', name: '处理' }, { id: 'b', type: 'end', name: '结束' }], edges: [{ from: 'a', to: 'b' }] };
  render(<FlowDesigner design={base} onChange={() => undefined} />);
  fireEvent.click(screen.getByRole('button', { name: '选中首条线' }));
  expect(screen.getByRole('combobox', { name: '起点连接点' })).toBeTruthy();
  expect(screen.getByRole('combobox', { name: '终点连接点' })).toBeTruthy();
});

it('分支卡片不显示连接点设置', () => {
  const design: FlowDesign = { nodes: [
    { id: 'gateway', type: 'branch', name: '审批结果' },
    { id: 'task', type: 'manual', name: '处理' },
  ], edges: [{ from: 'gateway', to: 'task', default: true }] };
  render(<FlowDesigner design={design} />);
  fireEvent.click(screen.getByRole('button', { name: '编辑其他情况' }));
  expect(screen.queryByRole('combobox', { name: '起点连接点' })).toBeNull();
  expect(screen.queryByRole('combobox', { name: '终点连接点' })).toBeNull();
});

it.each([
  ['parallel', '并行网关'], ['parallel_condition', '并行条件网关'], ['converge', '汇聚网关'],
])('新建 %s 自带两条方向正确的连线和空框', (type, label) => {
  const base: FlowDesign = { nodes: [{ id: 'start', type: 'start', name: '开始' }], edges: [] };
  let latest = base;
  render(<FlowDesigner design={base} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: label }));
  const gateway = latest.nodes.find(node => node.type === type);
  const placeholders = latest.nodes.filter(node => node.type === 'placeholder');
  expect(gateway).toBeDefined();
  expect(placeholders).toHaveLength(2);
  expect(latest.edges).toHaveLength(2);
  expect(latest.edges.every(edge => type === 'converge'
    ? edge.to === gateway?.id && placeholders.some(node => node.id === edge.from)
    : edge.from === gateway?.id && placeholders.some(node => node.id === edge.to))).toBe(true);
});

it.each(['Delete', 'toolbar'])('删除分支网关时一并移除专属空框与出口（%s）', method => {
  const base: FlowDesign = { nodes: [{ id: 'start', type: 'start', name: '开始' }], edges: [] };
  let latest = base;
  render(<FlowDesigner design={base} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '分支网关' }));
  const gateway = latest.nodes.find(node => node.type === 'branch');
  expect(latest.nodes.filter(node => node.type === 'placeholder')).toHaveLength(2);
  if (method === 'Delete') fireEvent.keyDown(window, { key: 'Delete' });
  else fireEvent.click(screen.getAllByRole('button', { name: 'itsm.common.delete' })[0]);
  expect(latest.nodes.map(node => node.id)).toEqual(['start']);
  expect(latest.edges).toHaveLength(0);
  expect(latest.nodes.some(node => node.id === gateway?.id)).toBe(false);
});

it('框选网关和出口后可一次删除', () => {
  const design: FlowDesign = {
    nodes: [
      { id: 'gateway', type: 'branch', name: '分支网关' },
      { id: 'a', type: 'manual', name: 'A' },
      { id: 'b', type: 'manual', name: 'B' },
    ],
    edges: [
      { from: 'gateway', to: 'a', condition: { logic: 'and', items: [{ field: 'amount', op: '=', value: 1 }] } },
      { from: 'gateway', to: 'b', default: true },
    ],
  };
  let latest = design;
  render(<FlowDesigner design={design} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '框选网关和出口' }));
  fireEvent.keyDown(window, { key: 'Delete' });
  expect(latest.nodes.map(node => node.id)).toEqual(['b']);
  expect(latest.edges).toHaveLength(0);
});

it('折行的反向连线从左侧出发并在右侧目标结束，箭头仍指向目标', () => {
  const nodes = Array.from({ length: 12 }, (_, index) => ({ id: `n${index}`, type: index === 0 ? 'start' : index === 11 ? 'end' : 'manual', name: `节点${index}` }));
  const edges = Array.from({ length: 11 }, (_, index) => ({ from: `n${index}`, to: `n${index + 1}` }));
  render(<FlowDesigner design={{ nodes, edges }} onChange={() => undefined} />);
  const backward = rendered.edges.find(edge => edge.source === 'n2' && edge.target === 'n3');
  expect(backward).toMatchObject({ sourceHandle: 'left', targetHandle: 'right', markerEnd: { type: 'arrowclosed', color: 'var(--color-text-3)' } });
  expect(edges[2]).toEqual({ from: 'n2', to: 'n3' });
});

it('退回到上游节点从双方底部接出，独立回程通道低于所有节点', () => {
  const design: FlowDesign = {
    nodes: [
      { id: 'approve', type: 'approval', name: '运维审批' },
      { id: 'gateway', type: 'branch', name: '审批结果' },
      { id: 'end', type: 'end', name: '结束' },
    ],
    edges: [
      { from: 'approve', to: 'gateway' },
      { from: 'gateway', to: 'approve', condition: { logic: 'and', items: [{ field: 'result', op: '=', value: 'reject' }] } },
      { from: 'gateway', to: 'end', default: true },
    ],
  };
  render(<FlowDesigner design={design} onChange={() => undefined} />);
  const route = rendered.edges.find(edge => edge.source === 'gateway' && rendered.nodes.some(node => node.id === edge.target && node.data.nodeType === 'branch_route' && rendered.edges.some(next => next.source === node.id && next.target === 'approve')));
  const back = rendered.edges.find(edge => edge.source === route?.target && edge.target === 'approve');
  expect(back).toMatchObject({ sourceHandle: 'bottom', targetHandle: 'bottom', markerEnd: { type: 'arrowclosed' } });
  expect(back?.data?.feedbackLaneY).toBeGreaterThan(100);
});

it('回退线手选连接点后不再强制底部自动通道', () => {
  const design: FlowDesign = { nodes: [
    { id: 'a', type: 'approval', name: '审批' }, { id: 'b', type: 'branch', name: '判断' }, { id: 'end', type: 'end', name: '结束' },
  ], edges: [
    { from: 'a', to: 'b' },
    { from: 'b', to: 'a', source_handle: 'top', target_handle: 'left' },
    { from: 'b', to: 'end', default: true },
  ] };
  render(<FlowDesigner design={design} onChange={() => undefined} />);
  const route = rendered.edges.find(edge => edge.source === 'b' && rendered.nodes.some(node => node.id === edge.target && node.data.nodeType === 'branch_route' && rendered.edges.some(next => next.source === node.id && next.target === 'a')));
  const back = rendered.edges.find(edge => edge.source === route?.target && edge.target === 'a');
  expect(back).toMatchObject({ sourceHandle: 'top', targetHandle: 'left' });
  expect(back?.data?.feedbackLaneY).toBeUndefined();
});

it('后创建的源节点连向已有目标且没有回路时保持普通正向线', () => {
  const design: FlowDesign = {
    nodes: [{ id: 'target', type: 'end', name: '目标' }, { id: 'source', type: 'manual', name: '新节点' }],
    edges: [{ from: 'source', to: 'target' }],
  };
  render(<FlowDesigner design={design} onChange={() => undefined} />);
  expect(rendered.edges.find(edge => edge.source === 'source')?.data?.feedbackLaneY).toBeUndefined();
});

it('键盘可删除任意分支，并在删除默认分支后将末条设为默认', () => {
  const design: FlowDesign = {
    nodes: [
      { id: 'start', type: 'start', name: '开始' }, { id: 'gateway', type: 'branch', name: '分支网关' },
      { id: 'a', type: 'end', name: 'A' }, { id: 'b', type: 'end', name: 'B' },
    ],
    edges: [
      { from: 'start', to: 'gateway' },
      { from: 'gateway', to: 'a', name: '条件分支', condition: { logic: 'and', items: [{ field: 'amount', op: '>', value: 10 }] } },
      { from: 'gateway', to: 'b', default: true },
    ],
  };
  let latest = design;
  render(<FlowDesigner design={design} fields={['amount']} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '编辑条件分支' }));
  fireEvent.keyDown(window, { key: 'Delete' });
  expect(latest.edges.filter(edge => edge.from === 'gateway')).toHaveLength(1);
  fireEvent.click(screen.getByRole('button', { name: '网关直接拉线到A' }));
  fireEvent.click(screen.getByRole('button', { name: '编辑其他情况' }));
  fireEvent.keyDown(window, { key: 'Backspace' });
  expect(latest.edges.filter(edge => edge.from === 'gateway' && edge.default)).toHaveLength(1);
  expect(latest.edges.find(edge => edge.from === 'gateway' && edge.default)?.to).toBe('a');
});

afterEach(cleanup);

it('新建分支网关的空框可选类型，新增第三分支保持保存回显', () => {
  const base: FlowDesign = {
    nodes: [{ id: 'start', type: 'start', name: '开始' }, { id: 'end', type: 'end', name: '结束' }],
    edges: [{ from: 'start', to: 'end' }],
  };
  let latest = base;
  const view = render(<FlowDesigner design={base} fields={['amount']} formFields={[{ key: 'amount', type: 'number', label: '金额' }]} onChange={design => { latest = design; }} />);
  fireEvent.click(screen.getByRole('button', { name: '分支网关' }));
  const gateway = latest.nodes.find(node => node.type === 'branch');
  expect(gateway).toBeDefined();
  expect(latest.nodes).toHaveLength(base.nodes.length + 3);
  expect(latest.edges.filter(edge => edge.from === gateway?.id)).toHaveLength(2);
  const firstPlaceholder = latest.nodes.find(node => node.type === 'placeholder');
  expect(firstPlaceholder).toBeDefined();
  expect(latest.edges.some(edge => edge.from === gateway?.id && edge.to === firstPlaceholder?.id)).toBe(true);
  fireEvent.click(screen.getAllByRole('button', { name: '选择节点类型' })[0]);
  fireEvent.click(screen.getByRole('menuitem', { name: '手动节点' }));
  fireEvent.click(screen.getByRole('button', { name: '选择节点类型' }));
  fireEvent.click(screen.getByRole('menuitem', { name: '手动节点' }));
  expect(latest.edges.filter(edge => edge.from === gateway?.id && edge.default)).toHaveLength(1);
  fireEvent.click(screen.getByRole('button', { name: '添加分支' }));
  fireEvent.click(screen.getByRole('button', { name: '选择节点类型' }));
  fireEvent.click(screen.getByRole('menuitem', { name: '手动节点' }));
  expect(latest.edges.filter(edge => edge.from === gateway?.id)).toHaveLength(3);
  expect(rendered.edges.filter(edge => edge.source === gateway?.id).map(edge => edge.sourceHandle)).toEqual(['top', 'right', 'bottom']);
  fireEvent.click(screen.getByRole('button', { name: '编辑分支1' }));
  fireEvent.change(screen.getByRole('textbox', { name: '分支名称' }), { target: { value: '高金额' } });
  fireEvent.change(screen.getAllByPlaceholderText('比较值')[0], { target: { value: '100' } });
  fireEvent.click(screen.getByRole('button', { name: '编辑分支2' }));
  fireEvent.change(screen.getAllByPlaceholderText('比较值')[0], { target: { value: '300' } });
  const conditional = latest.edges.filter(edge => edge.from === gateway?.id && !edge.default);
  expect(conditional.map(edge => edge.condition?.items[0])).toEqual([
    { field: 'amount', op: '=', value: 100 },
    { field: 'amount', op: '=', value: 300 },
  ]);
  expect(conditional[0].name).toBe('高金额');
  expect(screen.queryByText('上移优先级')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: `分支网关 ${gateway?.id}` }));
  expect(screen.queryByRole('button', { name: '上移2' })).toBeNull();
  expect(screen.getByRole('button', { name: '排序分支2' })).toBeTruthy();
  view.unmount();
  render(<FlowDesigner design={latest} fields={['amount']} formFields={[{ key: 'amount', type: 'number', label: '金额' }]} onChange={() => undefined} />);
  fireEvent.click(screen.getByRole('button', { name: '编辑高金额' }));
  expect((screen.getByPlaceholderText('比较值') as HTMLInputElement).value).toBe('100');
  fireEvent.click(screen.getByRole('button', { name: '编辑分支2' }));
  expect((screen.getByPlaceholderText('比较值') as HTMLInputElement).value).toBe('300');
  fireEvent.click(screen.getByRole('button', { name: `分支网关 ${gateway?.id}` }));
  expect(screen.getByText('分支优先级')).toBeTruthy();
});

it('删除所选后 Ctrl+Z 恢复节点和连线，选择变化不占撤销历史', () => {
  const base: FlowDesign = {
    nodes: [{ id: 'gateway', type: 'branch', name: '分支网关' }, { id: 'a', type: 'manual', name: 'A' }],
    edges: [{ from: 'gateway', to: 'a', default: true }],
  };
  let latest = base;
  render(<FlowDesigner design={base} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '框选网关和出口' }));
  fireEvent.keyDown(window, { key: 'Delete' });
  expect(latest.nodes).toHaveLength(0);
  const input = document.createElement('input');
  document.body.append(input);
  fireEvent.keyDown(input, { key: 'z', ctrlKey: true });
  expect(latest.nodes).toHaveLength(0);
  input.remove();
  fireEvent.keyDown(window, { key: 'z', ctrlKey: true });
  expect(latest.nodes.map(node => node.id)).toEqual(['gateway', 'a']);
  expect(latest.edges).toEqual([expect.objectContaining({ from: 'gateway', to: 'a', default: true })]);
});

it('Delete 可以删除框选的单个孤立节点', () => {
  const base: FlowDesign = { nodes: [{ id: 'a', type: 'manual', name: 'A' }], edges: [] };
  let latest = base;
  render(<FlowDesigner design={base} onChange={value => { latest = value; }} />);
  fireEvent.click(screen.getByRole('button', { name: '框选单节点' }));
  fireEvent.keyDown(window, { key: 'Delete' });
  expect(latest.nodes).toHaveLength(0);
});

it('拖动节点的多个位置更新合并为一次撤销', () => {
  const base: FlowDesign = { nodes: [{ id: 'a', type: 'manual', name: 'A' }], edges: [] };
  render(<FlowDesigner design={base} onChange={() => undefined} />);
  const initial = { ...rendered.nodes.find(node => node.id === 'a')!.position };
  fireEvent.click(screen.getByRole('button', { name: '开始拖动' }));
  fireEvent.click(screen.getByRole('button', { name: '拖动第一步' }));
  fireEvent.click(screen.getByRole('button', { name: '拖动第二步' }));
  fireEvent.click(screen.getByRole('button', { name: '结束拖动' }));
  fireEvent.keyDown(window, { key: 'z', metaKey: true });
  expect(rendered.nodes.find(node => node.id === 'a')!.position).toEqual(initial);
});
