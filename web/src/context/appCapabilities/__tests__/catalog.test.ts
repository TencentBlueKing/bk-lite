import { describe, expect, it } from 'vitest';

import { APP_CAPABILITY_LOADERS, APP_CAPABILITY_NAMES } from '../catalog';
import { APP_WIDGET_KEYS, appNameForWidgetKey, resolveWidgetLoader } from '../widgets';

describe('product capability entry points', () => {
  it.each(APP_CAPABILITY_NAMES)('loads the declared widgets for %s without rendering them', async (name) => {
    const api = await APP_CAPABILITY_LOADERS[name]();
    const expected = APP_WIDGET_KEYS.filter((key) => appNameForWidgetKey(key) === name);
    expect(Object.keys(api.widgets ?? {}).sort()).toEqual(expected.sort());
    for (const key of expected) {
      expect(resolveWidgetLoader(api, key)).toBeTypeOf('function');
    }
  });
});
