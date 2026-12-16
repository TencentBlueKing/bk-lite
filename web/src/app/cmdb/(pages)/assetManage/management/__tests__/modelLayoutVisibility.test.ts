import { describe, expect, it } from 'vitest';
import {
  groupVisibilityDiffers,
  modelVisibilityDiffers,
  withAllGroupsVisible,
  withGroupModelsVisible,
} from '../modelLayoutVisibility';

const layout = [
  {
    classification_id: 'cloud',
    is_visible: true,
    models: [
      { model_id: 'aliyun_ecs', is_visible: true },
      { model_id: 'tencent_cvm', is_visible: false },
    ],
  },
  {
    classification_id: 'host',
    is_visible: false,
    models: [{ model_id: 'host', is_visible: true }],
  },
];

describe('model layout visibility', () => {
  it('changes only the selected group models and leaves the group itself', () => {
    const hidden = withGroupModelsVisible(layout, 'cloud', false);
    expect(hidden[0].models.map((model) => model.is_visible)).toEqual([false, false]);
    expect(hidden[1].models.map((model) => model.is_visible)).toEqual([true]);
    expect(hidden.map((group) => group.is_visible)).toEqual([true, false]);

    const shown = withGroupModelsVisible(hidden, 'cloud', true);
    expect(shown[0].models.every((model) => model.is_visible)).toBe(true);
    expect(shown[1].models.map((model) => model.is_visible)).toEqual([true]);
  });

  it('shows or hides every classification without changing its models', () => {
    const hidden = withAllGroupsVisible(layout, false);
    expect(hidden.map((group) => group.is_visible)).toEqual([false, false]);
    expect(hidden[0].models.map((model) => model.is_visible)).toEqual([true, false]);
    expect(hidden[1].models.map((model) => model.is_visible)).toEqual([true]);

    const shown = withAllGroupsVisible(hidden, true);
    expect(shown.every((group) => group.is_visible)).toBe(true);
    expect(groupVisibilityDiffers(layout, shown)).toBe(true);
    expect(groupVisibilityDiffers(layout, layout)).toBe(false);
  });

  it('reports whether any model switch changed', () => {
    expect(modelVisibilityDiffers(layout, withGroupModelsVisible(layout, 'cloud', false))).toBe(true);
    expect(modelVisibilityDiffers(layout, layout)).toBe(false);
    expect(modelVisibilityDiffers(layout, withGroupModelsVisible(layout, 'missing', false))).toBe(false);
  });
});
