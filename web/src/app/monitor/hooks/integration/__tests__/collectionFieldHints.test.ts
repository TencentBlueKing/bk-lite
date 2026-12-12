import { describe, expect, it } from 'vitest';
import en from '@/app/monitor/locales/en.json';
import zh from '@/app/monitor/locales/zh.json';
import {
  appendSentence,
  collectionHintText,
  resolveCollectionFieldHint,
  type CollectionFieldHintCopy
} from '../collectionFieldHints';

const copy: CollectionFieldHintCopy = {
  intervalIntro: zh.monitor.integrations.intervalEmptyIntro,
  intervalSupplement: zh.monitor.integrations.intervalRelationSupplement,
  timeoutSupplement: zh.monitor.integrations.timeoutShorterThanInterval,
  nodeHint: zh.monitor.integrations.nodeIdsColumnTip
};

describe('appendSentence', () => {
  it('在中文说明后直接接下一句，并给没有句号的说明补句号', () => {
    expect(appendSentence('默认 60 秒', copy.intervalSupplement)).toBe(
      `默认 60 秒。${copy.intervalSupplement}`
    );
    expect(appendSentence('采集间隔（单位：秒）。', copy.intervalSupplement)).toBe(
      `采集间隔（单位：秒）。${copy.intervalSupplement}`
    );
  });

  it('在英文句号后补空格，且不重复同一句', () => {
    expect(appendSentence('Defaults to 60 seconds.', 'Keep it no longer than the aggregation period.')).toBe(
      'Defaults to 60 seconds. Keep it no longer than the aggregation period.'
    );
    expect(appendSentence(`已有说明。${copy.timeoutSupplement}`, copy.timeoutSupplement)).toBe(
      `已有说明。${copy.timeoutSupplement}`
    );
  });
});

describe('resolveCollectionFieldHint', () => {
  it('没有说明的采集间隔使用默认引言，再补上与汇聚周期、检测频率的关系', () => {
    const hint = resolveCollectionFieldHint('interval', {}, copy);
    expect(hint.inlineDescription).toBe('');
    expect(hint.guideTip).toBe(`${copy.intervalIntro}${copy.intervalSupplement}`);
  });

  it('保留插件自己的默认值和负载说明，再接补充句', () => {
    const loadNote = '默认 60 秒；过低会增加数据库压力，过高会延误告警。';
    const description = '监控数据的采集时间间隔（单位：秒）';
    const hint = resolveCollectionFieldHint(
      'interval',
      { guideShort: loadNote, description },
      copy
    );
    expect(hint.guideTip).toBe(loadNote);
    expect(hint.inlineDescription).toBe(`${description}。${copy.intervalSupplement}`);
  });

  it('只有一段说明时，把补充句接在这段说明后面，不另起一段重复引言', () => {
    const description = '监控数据的采集时间间隔（单位：秒）。';
    const hint = resolveCollectionFieldHint('interval', { description }, copy);
    expect(hint.guideTip).toBe(`${description}${copy.intervalSupplement}`);
    expect(hint.inlineDescription).toBe('');
    expect(hint.guideTip.startsWith(copy.intervalIntro)).toBe(false);
  });

  it('超时说明后面补上须小于采集间隔；没有说明时只显示这一句', () => {
    const existing = '单次 TCP 连接的超时时间（单位：秒）。';
    expect(
      resolveCollectionFieldHint('timeout', { description: existing }, copy).guideTip
    ).toBe(`${existing}${copy.timeoutSupplement}`);
    expect(resolveCollectionFieldHint('timeout', {}, copy).guideTip).toBe(copy.timeoutSupplement);
  });

  it('节点列没有说明时使用节点提示，有说明时接在后面', () => {
    expect(resolveCollectionFieldHint('node_ids', {}, copy).guideTip).toBe(copy.nodeHint);
    expect(
      resolveCollectionFieldHint('node_ids', { description: '采集节点。' }, copy).guideTip
    ).toBe(`采集节点。${copy.nodeHint}`);
  });

  it('不按字段名给其他参数套通用说明', () => {
    const hint = resolveCollectionFieldHint(
      'username',
      { description: '登录用户' },
      copy
    );
    expect(hint.guideTip).toBe('登录用户');
    expect(hint.inlineDescription).toBe('');
    expect(collectionHintText(hint)).not.toContain(copy.intervalSupplement);
  });
});

describe('monitor hint locales', () => {
  it('中英文都有策略和采集提示，且不再写死多个条件只能 AND', () => {
    expect(zh.monitor.events.conditionDimensionTip).not.toContain('多个条件之间为AND关系');
    expect(en.monitor.events.conditionDimensionTip).not.toContain('AND relationship');
    expect(zh.monitor.events.groupDimensionTip).toContain('未选中的维度将合并聚合');
    expect(en.monitor.events.groupDimensionTip).toContain('aggregated together');
    expect(zh.monitor.events.convergenceCycleTip.startsWith(
      '检测时收集向前覆盖一个汇聚周期的监控数据进行分析。'
    )).toBe(true);
    expect(zh.monitor.events.convergenceMethodTip.startsWith(
      '分析前将收集的汇聚周期内的数据进行汇聚处理。'
    )).toBe(true);
    expect(en.monitor.events.scheduleTip).toContain('5 minutes');
    expect(en.monitor.integrations.nodeIdsColumnTip).toContain('not the monitored object');
    expect(en.monitor.events.recoveryConditionTip).toContain('Clear the field and save');
    expect(zh.monitor.events.noDataWindowTitle).toContain('无数据');
  });
});
