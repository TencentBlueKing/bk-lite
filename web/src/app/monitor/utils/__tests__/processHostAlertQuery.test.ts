import { describe, expect, it } from 'vitest';
import {
  applyProcessHostAlertScope,
  processNameFromAlertRow,
} from '../processHostAlertQuery';

describe('process host alert query', () => {
  it('drops the host instance scope when listing every process on the host', () => {
    expect(applyProcessHostAlertScope({
      monitor_instance_id: "('host',)",
      monitor_object_id: 3,
      status_in: 'new',
    }, "('host',)")).toEqual({
      process_host_id: "('host',)",
      status_in: 'new',
    });
  });

  it('leaves a single-instance query unchanged', () => {
    const params = {
      monitor_instance_id: "('host', 'nginx')",
      monitor_object_id: 8,
    };
    expect(applyProcessHostAlertScope(params, '')).toEqual(params);
    expect(applyProcessHostAlertScope(params)).toBe(params);
  });

  it('reads the process name from the instance id tuple', () => {
    expect(processNameFromAlertRow({
      instance_id_values: ['zone_os_10.0.0.1', 'nginx'],
    })).toBe('nginx');
    expect(processNameFromAlertRow({})).toBe('');
  });
});
