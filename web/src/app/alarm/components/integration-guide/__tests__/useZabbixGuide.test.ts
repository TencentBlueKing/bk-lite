import { renderHook } from '@testing-library/react';
import { expect, it } from 'vitest';
import { useZabbixGuide } from '../useZabbixGuide';

it('keeps the display mask separate from the selected team value and rewrites only the webhook origin', () => {
  const guide = {
    source_type: 'zabbix',
    source_id: '42',
    webhook_url: 'https://example.invalid/hook?a=1#event',
    headers: { SECRET: 'source-placeholder' },
    script_template: 'https://example.invalid/hook?a=1#event source-placeholder',
    parameter_mapping: [{ parameter: 'secret', value: 'source-placeholder' }],
  };
  const { result, rerender } = renderHook(
    (selected: string) => useZabbixGuide(guide, selected, (key) => key),
    { initialProps: '' }
  );
  const secret = () => result.current.parameterRows.find((row) => row.name === 'SECRET');
  expect(secret()).toMatchObject({ copyable: false, displayValue: '<integration.selectTeamPlaceholder>' });
  expect(result.current.canCopyScript).toBe(false);
  rerender('team-placeholder');
  expect(secret()).toMatchObject({ copyable: true, value: 'team-placeholder', displayValue: '******************' });
  expect(result.current.canCopyScript).toBe(true);
  expect(result.current.script).toBe(`${window.location.origin}/hook?a=1#event team-placeholder`);
});
