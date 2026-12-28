import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import { nodeCategories, nodeConfig, TRIGGER_NODE_TYPES } from '@/app/opspilot/constants/chatflow';
import { nodeComponents } from './index';

vi.mock('./BaseNode', () => ({
  BaseNode: (props: Record<string, unknown>) => (
    <div data-node={JSON.stringify({
      icon: props.icon,
      color: props.color,
      hasInput: props.hasInput,
      hasOutput: props.hasOutput,
      hasMultipleOutputs: props.hasMultipleOutputs,
      multipleOutputsCount: props.multipleOutputsCount,
      outputLabels: props.outputLabels,
      outputHandleIds: props.outputHandleIds,
    })} />
  ),
}));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (_key: string, fallback: string) => fallback }) }));

const categories = [
  ['triggers', 'chatflow.triggers', ['celery', 'nats', 'restful', 'openai', 'agui']],
  ['applications', 'chatflow.applications', ['embedded_chat', 'web_chat', 'mobile', 'enterprise_wechat', 'enterprise_wechat_aibot', 'dingtalk', 'wechat_official']],
  ['agents', 'chatflow.agents', ['agents']],
  ['logic', 'chatflow.logicNodes', ['condition', 'intent_classification']],
  ['memory', 'chatflow.memoryNodes', ['memory_read', 'memory_write']],
  ['actions', 'chatflow.actionNodes', ['http', 'notification']],
] as const;

const renderNode = (type: keyof typeof nodeComponents, config?: object, hasInput?: boolean) => {
  const html = renderToStaticMarkup(React.createElement(nodeComponents[type], {
    id: 'node-1',
    data: { type, label: type, config },
    onConfig: () => {},
    hasInput,
  }));
  const encoded = html.match(/data-node="([^"]+)"/)?.[1];
  return JSON.parse(encoded!.replaceAll('&quot;', '"'));
};

describe('chatflow node registry', () => {
  it('preserves category order, labels, icons, and trigger membership', () => {
    expect(nodeCategories.map(({ key, labelKey, items }) => [key, labelKey, items.map(({ type }) => type)])).toEqual(categories);
    expect(nodeCategories.flatMap(({ items }) => items.map(({ type, icon, labelKey }) => [type, icon, labelKey]))).toEqual([
      ['celery', 'a-icon-dingshichufa1x', 'chatflow.celery'],
      ['nats', 'WebSphereMQ', 'chatflow.nats'],
      ['restful', 'RESTfulAPI', 'chatflow.restful'],
      ['openai', 'icon-test2', 'chatflow.openai'],
      ['agui', 'huifu-copy', 'chatflow.agui'],
      ['embedded_chat', 'wendaduihua', 'chatflow.embeddedChat'],
      ['web_chat', 'WebSphereMQ', 'chatflow.webChat'],
      ['mobile', 'zhuji', 'chatflow.mobile'],
      ['enterprise_wechat', 'qiwei2', 'chatflow.enterpriseWechat'],
      ['enterprise_wechat_aibot', 'qiwei2', 'chatflow.enterpriseWechatAibot'],
      ['dingtalk', 'dingding', 'chatflow.dingtalk'],
      ['wechat_official', 'weixingongzhonghao', 'chatflow.wechatOfficial'],
      ['agents', 'zhinengti', 'chatflow.agents'],
      ['condition', 'tiaojianfenzhi', 'chatflow.condition'],
      ['intent_classification', 'question-circle-fill', 'chatflow.intentClassification'],
      ['memory_read', 'zhishiku2', 'chatflow.memoryRead'],
      ['memory_write', 'zhishiku', 'chatflow.memoryWrite'],
      ['http', 'HTTP', 'chatflow.http'],
      ['notification', 'alarm', 'chatflow.notification'],
    ]);
    expect(TRIGGER_NODE_TYPES).toEqual([...categories[0][2], ...categories[1][2]]);
    expect(nodeCategories.flatMap(({ items }) => items).find(({ type }) => type === 'agui')).toEqual({
      type: 'agui', icon: 'huifu-copy', labelKey: 'chatflow.agui',
    });
    expect(nodeConfig.agui).toEqual({ icon: 'zhinengti', color: 'teal' });
    expect(Object.keys(nodeComponents)).toEqual(Object.keys(nodeConfig));
  });

  it('keeps handles and canvas appearance for every node type', () => {
    for (const [type, component] of Object.entries(nodeComponents)) {
      expect(component).toBeDefined();
      const rendered = renderNode(type as keyof typeof nodeComponents);
      expect([rendered.icon, rendered.color]).toEqual([
        nodeConfig[type as keyof typeof nodeConfig].icon,
        nodeConfig[type as keyof typeof nodeConfig].color,
      ]);
      expect(rendered.hasOutput).toBe(type === 'condition' || type === 'intent_classification' ? false : true);
      expect(rendered.hasInput).toBe(TRIGGER_NODE_TYPES.includes(type as typeof TRIGGER_NODE_TYPES[number]) ? undefined : true);
    }
  });

  it('keeps caller input override and dynamic branch outputs', () => {
    expect(renderNode('celery', undefined, true).hasInput).toBe(true);
    expect(renderNode('condition')).toMatchObject({ hasMultipleOutputs: true, hasOutput: false });
    expect(renderNode('intent_classification', { intents: [{ name: 'A'.repeat(17) }, { name: 'second' }] })).toMatchObject({
      hasMultipleOutputs: true,
      multipleOutputsCount: 2,
      outputLabels: ['A'.repeat(16) + '...', 'second'],
      outputHandleIds: ['A'.repeat(17), 'second'],
    });
    expect(renderNode('intent_classification')).toMatchObject({
      multipleOutputsCount: 1,
      outputLabels: ['默认意图'],
      outputHandleIds: ['默认意图'],
    });
  });
});
