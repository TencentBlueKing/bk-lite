import './test-mocks';

import type { PropsWithChildren } from 'react';
import { Position } from '@xyflow/react';
import { render, screen } from '@testing-library/react';
import { vi } from 'vitest';

vi.mock('@xyflow/react', async () => {
  const actual = await vi.importActual<typeof import('@xyflow/react')>('@xyflow/react');
  return {
    ...actual,
    useNodeConnections: () => [{ sourceHandle: 'true' }],
    Handle: () => null,
    NodeToolbar: () => null,
    EdgeLabelRenderer: ({ children }: PropsWithChildren) => <>{children}</>,
  };
});

import { WorkflowCanvasNode } from '../components/workflow-canvas-node';
import { WorkflowCanvasEdge } from '../components/workflow-canvas-edge';

describe('WorkflowCanvasEdge 分支标签', () => {
  it('已连接分支只在源节点出线处展示一次正向文案', () => {
    render(
      <WorkflowCanvasNode
        id="a"
        type="workflowCanvas"
        data={{ kind: 'control', taskType: 'SWITCH', title: '条件', meta: '' }}
        selected={false}
        dragging={false}
        draggable
        selectable
        deletable
        isConnectable
        positionAbsoluteX={0}
        positionAbsoluteY={0}
        zIndex={0}
      />,
    );
    render(
      <WorkflowCanvasEdge
        id="e1"
        source="a"
        target="b"
        sourceX={100}
        sourceY={80}
        targetX={280}
        targetY={120}
        sourcePosition={Position.Right}
        targetPosition={Position.Left}
        selected={false}
        data={{ branchLabel: '满足' }}
      />,
    );

    const label = screen.getByText('满足');
    expect(label.getAttribute('class') || '').toContain('text-xs');
    expect(label.className).toContain('whitespace-nowrap');
    expect(parseFloat(label.style.top)).toBeCloseTo(100 / 3);
    expect(label.style.transform).not.toContain('rotate');
    expect(screen.queryByRole('button', { name: '从 满足 分支添加节点' })).toBeNull();
    expect(screen.getByRole('button', { name: '从 不匹配 分支添加节点' })).toBeTruthy();
  });
});
