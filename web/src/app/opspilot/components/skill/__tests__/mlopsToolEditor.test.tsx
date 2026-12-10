import React, { createRef } from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import MlopsToolEditor, { MlopsToolEditorHandle, parseMlopsServingLists } from '../mlopsToolEditor';

const { fetchTimeseriesPredictServings, fetchLogClusteringServings } = vi.hoisted(() => ({
  fetchTimeseriesPredictServings: vi.fn(),
  fetchLogClusteringServings: vi.fn(),
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (_key: string, fallback?: string) => fallback || _key }),
}));

vi.mock('@/app/opspilot/api/skill', () => ({
  useSkillApi: () => ({
    fetchTimeseriesPredictServings,
    fetchLogClusteringServings,
  }),
}));

describe('mlops tool editor', () => {
  beforeEach(() => {
    fetchTimeseriesPredictServings.mockReset();
    fetchLogClusteringServings.mockReset();
    fetchTimeseriesPredictServings.mockResolvedValue([{ id: 12, name: 'disk-forecast' }]);
    fetchLogClusteringServings.mockResolvedValue([{ id: 3, name: 'Spell' }]);
  });

  it('reads both integer lists and drops empty values', () => {
    expect(
      parseMlopsServingLists([
        { key: 'serving_ids', value: '[12, 0, "7"]', type: 'string' },
        { key: 'log_clustering_serving_ids', value: '[3]', type: 'string' },
      ]),
    ).toEqual({ servingIds: [12, 7], logClusteringServingIds: [3] });
    expect(parseMlopsServingLists([])).toEqual({ servingIds: [], logClusteringServingIds: [] });
  });

  it('saves every remaining key and omits an empty one', async () => {
    const onSave = vi.fn();
    const ref = createRef<MlopsToolEditorHandle>();
    render(
      <MlopsToolEditor
        ref={ref}
        initialKwargs={[{ key: 'serving_ids', value: '[12]', type: 'string', isRequired: false }]}
        onSave={onSave}
      />,
    );
    await waitFor(() => expect(ref.current).toBeTruthy());
    let saved = false;
    act(() => {
      saved = ref.current?.save() ?? false;
    });
    expect(saved).toBe(true);
    expect(onSave).toHaveBeenCalledWith([
      { key: 'serving_ids', value: '[12]', type: 'string', isRequired: false },
    ]);
  });

  it('rejects a save when both lists are empty', async () => {
    const onSave = vi.fn();
    const ref = createRef<MlopsToolEditorHandle>();
    render(<MlopsToolEditor ref={ref} initialKwargs={[]} onSave={onSave} />);
    await waitFor(() => expect(fetchLogClusteringServings).toHaveBeenCalled());
    let saved = true;
    act(() => {
      saved = ref.current?.save() ?? true;
    });
    expect(saved).toBe(false);
    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByText('请至少选择一个时序预测或日志聚类发布记录')).toBeTruthy();
  });

  it('writes both integer arrays from the grouped options', async () => {
    const onSave = vi.fn();
    const ref = createRef<MlopsToolEditorHandle>();
    render(<MlopsToolEditor ref={ref} initialKwargs={[]} onSave={onSave} />);
    await waitFor(() => expect(fetchLogClusteringServings).toHaveBeenCalled());
    fireEvent.mouseDown(screen.getByRole('combobox'));
    fireEvent.click(await screen.findByText('disk-forecast (12)'));
    fireEvent.click(screen.getByText('Spell (3)'));
    let saved = false;
    act(() => {
      saved = ref.current?.save() ?? false;
    });
    expect(saved).toBe(true);
    expect(onSave).toHaveBeenCalledWith([
      { key: 'serving_ids', value: '[12]', type: 'string', isRequired: false },
      { key: 'log_clustering_serving_ids', value: '[3]', type: 'string', isRequired: false },
    ]);
  });

  it('keeps the log clustering list when the timeseries request fails', async () => {
    fetchTimeseriesPredictServings.mockRejectedValue(new Error('down'));
    render(<MlopsToolEditor ref={createRef()} initialKwargs={[]} onSave={vi.fn()} />);
    await screen.findByText('加载发布记录失败');
    fireEvent.mouseDown(screen.getByRole('combobox'));
    expect(await screen.findByText('Spell (3)')).toBeTruthy();
    expect(screen.queryByText('disk-forecast (12)')).toBeNull();
  });
});
