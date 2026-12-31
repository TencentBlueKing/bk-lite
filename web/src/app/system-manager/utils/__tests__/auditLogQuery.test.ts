import { describe, expect, it } from 'vitest';
import {
  countAppliedMoreFilters,
  isAuditLogFilterableValue,
  resolveAuditLogTimeRange,
} from '../auditLogQuery';

describe('auditLogQuery', () => {
  it('recalculates a bounded selector value and treats an empty selector value as unbounded', () => {
    expect(resolveAuditLogTimeRange([10, 20], [1, 2])).toEqual([10, 20]);
    expect(resolveAuditLogTimeRange([], [1, 2])).toEqual([]);
    expect(resolveAuditLogTimeRange(null, [1, 2])).toEqual([1, 2]);
  });

  it('hides quick filter for empty, placeholder, and unrecorded cells', () => {
    expect(isAuditLogFilterableValue('alice')).toBe(true);
    expect(isAuditLogFilterableValue('')).toBe(false);
    expect(isAuditLogFilterableValue('--')).toBe(false);
    expect(isAuditLogFilterableValue('unrecorded')).toBe(false);
  });

  it('counts only applied more-filter fields', () => {
    expect(countAppliedMoreFilters(
      { actionType: 'create', outcome: '', username: 'alice' },
      ['actionType', 'outcome'],
    )).toBe(1);
  });
});
