import { act, renderHook } from '@testing-library/react';
import { useState } from 'react';
import type { Edge, Node } from '@xyflow/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useNodeDrop } from './useNodeDrop';

vi.mock('antd', () => ({ message: { error: vi.fn() } }));

afterEach(() => { vi.useRealTimers(); });

const setup = () => {
  const onSave = vi.fn();
  const t = vi.fn((key: string) => key);
  const { result } = renderHook(() => {
    const [nodes, setNodes] = useState<Node[]>([]);
    const drop = useNodeDrop({
      reactFlowInstance: { screenToFlowPosition: ({ x, y }: { x: number; y: number }) => ({ x, y }) },
      setNodes,
      edges: [] as Edge[],
      onSave,
      t,
    });
    return { nodes, drop };
  });
  const wrapper = { current: { getBoundingClientRect: () => ({ left: 10, top: 20, width: 500, height: 500 }) } };
  const drop = (type: string) => act(() => result.current.drop.onDrop({
    preventDefault: () => {},
    clientX: 100,
    clientY: 120,
    dataTransfer: { getData: () => type },
  } as React.DragEvent, wrapper as React.RefObject<HTMLDivElement>));
  return { result, drop, onSave, t };
};

describe('chatflow node drop', () => {
  it('uses the node label and default config without changing position or save timing', () => {
    vi.useFakeTimers();
    const { result, drop, onSave, t } = setup();
    drop('intent_classification');
    expect(result.current.nodes[0]).toMatchObject({
      type: 'intent_classification',
      position: { x: -20, y: 60 },
      data: {
        label: 'chatflow.intentClassification',
        config: { intents: [{ name: 'chatflow.nodeConfig.defaultIntent' }] },
      },
    });
    expect(t).toHaveBeenCalledWith('chatflow.intentClassification');
    expect(onSave).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(50));
    expect(onSave).toHaveBeenCalledWith(result.current.nodes, []);
  });

  it('keeps NATS names unique and unknown type translation fallback', () => {
    const { result, drop } = setup();
    drop('nats');
    drop('nats');
    drop('unknown');
    expect(result.current.nodes.map(({ data }) => data.label)).toEqual([
      'chatflow.nats', 'chatflow.nats 1', 'chatflow.unknown',
    ]);
  });
});
