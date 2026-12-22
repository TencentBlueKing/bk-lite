import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, expect, it, vi } from 'vitest';
import type { EdgeData } from '@/app/ops-analysis/types/topology';
import EdgeConfigPanel from '../edgeConfPanel';
import ShapeNodePanel from '../shapeNodePanel';

vi.mock('@/components/model-icons/selectIcon', () => ({ default: () => null }));
vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }),
  });
});

afterEach(cleanup);

it('saves text style and preserves the read-only node actions', async () => {
  const props = {
    nodeType: 'text' as const,
    visible: true,
    editingNodeData: {
      id: 'n1', type: 'text', name: 'Title',
      styleConfig: { fontSize: 16, textColor: '#123456' },
    },
    onConfirm: vi.fn(),
    onClose: vi.fn(),
    onCancel: vi.fn(),
  };
  const view = render(<ShapeNodePanel {...props} />);
  const font = await screen.findByRole('spinbutton');
  expect(font.getAttribute('aria-valuemin')).toBe('10');
  expect(font.getAttribute('aria-valuemax')).toBe('48');
  fireEvent.change(font, { target: { value: '32' } });
  fireEvent.click(screen.getByText('topology.nodeConfig.confirm'));
  await waitFor(() => expect(props.onConfirm).toHaveBeenCalledWith(expect.objectContaining({
    name: 'Title', fontSize: 32, textColor: '#123456',
  })));

  view.rerender(<ShapeNodePanel {...props} readonly />);
  expect(screen.getByRole('spinbutton').hasAttribute('disabled')).toBe(true);
  expect(screen.queryByText('topology.nodeConfig.confirm')).toBeNull();
  fireEvent.click(screen.getByText('topology.nodeConfig.close'));
  expect(props.onCancel).toHaveBeenCalledOnce();
  expect(props.onClose).not.toHaveBeenCalled();
});

it('resets line styles to defaults when switching from a configured edge', async () => {
  const edge: EdgeData = {
    lineType: 'common_line',
    sourceNode: { id: 'a', name: 'A' },
    targetNode: { id: 'b', name: 'B' },
  };
  const styled = { ...edge, styleConfig: { lineColor: '#654321', lineWidth: 6 } };
  const props = { visible: true, onClose: vi.fn(), onConfirm: vi.fn() };
  const view = render(<EdgeConfigPanel {...props} edgeData={styled} />);
  await screen.findByDisplayValue('6');
  view.rerender(<EdgeConfigPanel {...props} edgeData={edge} />);
  await screen.findByDisplayValue('1');
  fireEvent.click(screen.getByText('common.confirm'));
  await waitFor(() => expect(props.onConfirm).toHaveBeenCalledOnce());
  const { styleConfig } = props.onConfirm.mock.calls[0][0];
  expect(styleConfig.lineWidth).toBe(1);
  expect(styleConfig.lineColor).not.toBe('#654321');
});
