import { describe, expect, it } from 'vitest';

import {
  applyDashboardWidgetEdit,
  buildAddedDashboardWidgetValueConfig,
} from '@/app/ops-analysis/components/widgetConfig/utils/submitConfig';
import type { WidgetConfig } from '@/app/ops-analysis/types/dashBoard';

describe('dashboard relatedTopology persist mapping', () => {
  it('writes relatedTopology on add and edit so confirm can land instUuid', () => {
    const config: WidgetConfig = {
      name: '关联拓扑',
      chartType: 'relatedTopology',
      sceneWidgetType: 'relatedTopology',
      relatedTopology: { modelId: 'host', instUuid: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa' },
    };
    const valueConfig = buildAddedDashboardWidgetValueConfig(config);
    expect(valueConfig.relatedTopology).toEqual({
      modelId: 'host',
      instUuid: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
    });

    const item = { i: 'topology', x: 0, y: 0, w: 4, h: 3, name: config.name, valueConfig };
    const edited = applyDashboardWidgetEdit([item], item.i, {
      ...config,
      relatedTopology: { modelId: 'switch', instUuid: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb' },
    });
    expect(edited?.[0]).toMatchObject({
      i: 'topology',
      valueConfig: {
        chartType: 'relatedTopology',
        relatedTopology: { modelId: 'switch', instUuid: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb' },
      },
    });
    expect(item.valueConfig.relatedTopology?.instUuid).toBe('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa');
  });
});
