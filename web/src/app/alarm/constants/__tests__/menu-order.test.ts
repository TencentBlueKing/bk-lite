import { describe, expect, it } from 'vitest';
import menu from '../menu.json';

describe('alarm side menu', () => {
  it('lands on alarms and lists incidents under it', () => {
    for (const locale of ['zh', 'en'] as const) {
      expect(menu[locale][0].url).toBe('/alarm/alarms');
      expect(menu[locale][1].url).toBe('/alarm/incidents');
    }
  });
});
