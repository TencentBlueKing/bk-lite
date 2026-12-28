import { describe, expect, it } from 'vitest';
import {
  applySuccessfulItemsToBaseline,
  catalogEditableDimensionNames,
  collectInlineChanges,
  fieldErrorMessage,
  findInlineDimensionIssue,
  parseMetricBatchUpdateErrors
} from '../metricInlineEdit';

const metric = {
  display_name: 'CPU',
  metric_group: 7,
  data_type: 'Number',
  unit: 'none',
  description: '',
  dimensions: ['service', 'node']
};

describe('指标目录批量修改', () => {
  it('从枚举切回数字时始终带单位，未改的单位不高亮也不计数', () => {
    const baseline = { ...metric, data_type: 'Enum' };
    const result = collectInlineChanges({ 1: metric }, { 1: baseline }, new Set());
    expect(result).toEqual({
      dirty: { 1: { data_type: 'Number' } },
      count: 1,
      items: [{ id: 1, data_type: 'Number', unit: 'none' }]
    });
    const reset = { ...baseline, unit: 'ms' };
    expect(collectInlineChanges({ 1: reset }, { 1: baseline }, new Set()).items).toEqual([]);
  });

  it('忽略只读项、首尾空白和已提交的批次，保留维度顺序', () => {
    const baseline = { 1: metric, 2: metric, 3: metric };
    const drafts = {
      1: { ...metric, display_name: ' CPU ', description: 'new' },
      2: { ...metric, dimensions: ['node', 'service'] },
      3: { ...metric, display_name: 'Read only' }
    };
    expect(collectInlineChanges(drafts, baseline, new Set([3])).count).toBe(2);
    const saved = applySuccessfulItemsToBaseline(baseline, drafts, [1]);
    expect(collectInlineChanges(drafts, saved, new Set([3])).items).toEqual([
      { id: 2, dimensions: ['node', 'service'] }
    ]);
    expect(baseline[1].description).toBe('');
  });

  it('脚本保留维度不区分大小写，其他插件可用，重复项均拦截', () => {
    const names = ['HOST', 'bklite_SCRIPT_X', 'agent_ID', 'node'];
    const dims = names.map((name) => ({ name }));
    expect(catalogEditableDimensionNames(dims, true)).toEqual(['node']);
    expect(catalogEditableDimensionNames(dims, false)).toEqual(names);
    expect(findInlineDimensionIssue(names, true)?.code).toBe('reserved');
    expect(findInlineDimensionIssue(['node', ' NODE '], false)?.code).toBe('duplicate');
  });

  it('字段错误优先，整行错误只回落到名称列', () => {
    const errors = parseMetricBatchUpdateErrors({
      response: { data: { data: { errors: [
        { id: 1, detail: 'unknown' },
        { id: 1, field: 'dimensions', message: 'invalid' }
      ] } } }
    });
    expect(fieldErrorMessage(errors, 'dimensions')).toBe('invalid');
    expect(fieldErrorMessage(errors, 'display_name')).toBe('unknown');
    expect(fieldErrorMessage(errors, 'unit')).toBe('');
  });
});
