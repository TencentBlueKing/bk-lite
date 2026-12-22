import { describe, expect, it } from 'vitest';
import { Node } from '@antv/x6';
import { createNodeByType, updateNodeAttributes } from '../registerNode';

describe('single-value node initial load state', () => {
  it('starts a count-only node in the loading state', () => {
    const created = createNodeByType({
      id: 'node-count',
      type: 'single-value',
      name: '主机数',
      valueConfig: {
        dataSource: 209,
        selectedFields: [],
        scalarCalc: { method: 'count' },
      },
    });

    expect(created.data?.isLoading).toBe(true);
    expect(created.attrs?.label?.text).toBe('loading');
  });

  it('keeps a node without a source on the empty mark', () => {
    const created = createNodeByType({
      id: 'node-empty',
      type: 'single-value',
      name: '空',
      valueConfig: {
        selectedFields: [],
      },
    });

    expect(created.data?.isLoading).toBe(false);
    expect(created.attrs?.label?.text).toBe('--');
  });
});

describe('single-value node style updates', () => {
  it.each([
    { isLoading: true, fetchError: false, text: 'loading', expected: 'loading' },
    { isLoading: false, fetchError: true, text: 'No data', expected: 'No data' },
    { isLoading: false, fetchError: false, text: 'No data', expected: 'CPU' },
    { isLoading: false, fetchError: false, text: '42%', expected: '42%' },
  ])('keeps active values and error state when editing $text', ({ isLoading, fetchError, text, expected }) => {
    const config = { type: 'single-value', name: 'CPU' };
    const node = new Node(createNodeByType(config));
    node.setData({ isLoading, fetchError });
    node.setAttrByPath('label/text', text);
    updateNodeAttributes(node, config);
    expect(node.getAttrByPath('label/text')).toBe(expected);
    expect(node.getAttrByPath('errorIcon/display')).toBe(fetchError ? 'block' : 'none');
    expect(node.getAttrByPath('label/display')).toBe(fetchError ? 'none' : 'block');
  });

  it('rebuilds stable port ids on resize with different center gaps along each axis', () => {
    const config = { type: 'single-value', name: 'CPU' };
    const node = new Node(createNodeByType(config));
    const resized = { ...config, styleConfig: { width: 135, height: 135 } };
    updateNodeAttributes(node, resized);
    const ids = node.getPorts().map(({ id }) => id);
    expect(ids).toEqual(createNodeByType(resized).ports?.items.map(({ id }) => id));
    expect(ids.slice(0, 4)).toEqual(['top', 'bottom', 'left', 'right']);
    expect(ids).toContain('top-4');
    expect(ids).not.toContain('left-4');
    expect(ids).toContain('top-6');
    expect(ids).not.toContain('left-6');
    expect(ids).toContain('left-7');
  });
});
