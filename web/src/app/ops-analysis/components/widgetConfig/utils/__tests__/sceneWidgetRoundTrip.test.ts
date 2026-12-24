import { describe, expect, it } from 'vitest';
import type { SceneWidgetType } from '@/app/ops-analysis/types/sceneWidget';
import type { ValueConfig } from '@/app/ops-analysis/types/dashBoard';
import {
  applyOpenedValueConfigToFormValues,
  buildOpenedWidgetFormValues,
} from '../widgetConfigFormState';
import {
  buildWidgetDraftConfig,
  buildWidgetSubmitConfig,
  type WidgetConfigFormValues,
} from '../submitConfig';

const commonInput = {
  showChartThemeMode: false,
  showTableFilterFields: false,
  selectedFields: [],
  thresholdColors: [],
  filterBindings: {},
  displayColumns: [],
  filterFields: [],
};

const cases: Array<{
  type: SceneWidgetType;
  values: WidgetConfigFormValues;
  keys: string[];
}> = [
  {
    type: 'application3D',
    values: { name: '场景', chartType: 'application3D', sceneWidgetType: 'application3D' },
    keys: ['application3DWall', 'appearance'],
  },
  {
    type: 'relatedTopology',
    values: {
      name: '场景', chartType: 'relatedTopology', sceneWidgetType: 'relatedTopology',
      relatedTopology: { modelId: 'host', instUuid: 'instance-1' },
    },
    keys: ['relatedTopology', 'appearance'],
  },
  {
    type: 'applicationTopology',
    values: {
      name: '场景', chartType: 'applicationTopology', sceneWidgetType: 'applicationTopology',
      applicationTopology: { depth: 4 },
    },
    keys: ['applicationTopology', 'filterBindings', 'appearance'],
  },
  {
    type: 'room3D',
    values: {
      name: '场景', chartType: 'room3D', sceneWidgetType: 'room3D',
      room3D: { rackTopLine1: 'name', rackTopLine2: '' },
    },
    keys: ['room3D', 'filterBindings', 'appearance'],
  },
  {
    type: 'networkStatusTopology',
    values: {
      name: '场景', chartType: 'networkStatusTopology', sceneWidgetType: 'networkStatusTopology',
      networkStatusTopology: { instUuids: ['instance-1'], nodeLimit: 20, linkTrafficDisplays: [] },
    },
    keys: ['networkStatusTopology', 'appearance'],
  },
];

describe('scene widget preview, save, and reopen', () => {
  it.each(cases)('$type preserves the submitted shape and field order', ({ type, values, keys }) => {
    const input = { ...commonInput, chartType: type, values: { ...values, description: '场景说明' } };
    const preview = buildWidgetDraftConfig(input);
    const saved = buildWidgetSubmitConfig(input);
    expect(saved.error).toBeUndefined();
    expect(preview).toEqual(saved.config);
    expect(Object.keys(saved.config!)).toEqual([
      'name', 'description', 'chartType', 'sceneWidgetType', ...keys,
    ]);
    expect(saved.config).not.toHaveProperty('dataSource');

    const valueConfig = saved.config as ValueConfig;
    const reopened = buildOpenedWidgetFormValues({
      i: 'scene-1', x: 0, y: 0, w: 4, h: 4, name: values.name,
      description: input.values.description, valueConfig,
    }, { showChartThemeMode: false });
    applyOpenedValueConfigToFormValues(reopened, valueConfig, undefined);
    const resaved = buildWidgetSubmitConfig({ ...commonInput, chartType: type, values: reopened });
    expect(resaved.config).toEqual(saved.config);
  });
});
