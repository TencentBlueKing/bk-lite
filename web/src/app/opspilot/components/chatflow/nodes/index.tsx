import React from 'react';
import type { IntentClassificationNodeConfig } from '../types';
import { BaseNode } from './BaseNode';
import { nodeMetadata, isTriggerNodeType, type NodeType } from '@/app/opspilot/constants/chatflow';
import { useTranslation } from '@/utils/i18n';

type CanvasNodeProps = Omit<React.ComponentProps<typeof BaseNode>, 'icon' | 'color'>;

const shortenIntentLabel = (name: string) =>
  name.length > 16 ? `${name.slice(0, 16)}...` : name;

const createStaticNode = (type: NodeType) => {
  const { icon, color } = nodeMetadata[type];
  const input = isTriggerNodeType(type) ? {} : { hasInput: true };
  const StaticNode = (props: CanvasNodeProps) => (
    <BaseNode
      {...props}
      icon={icon}
      color={color}
      {...input}
      hasOutput={true}
    />
  );
  StaticNode.displayName = `${type}Node`;
  return StaticNode;
};

export const IfConditionNode = (props: CanvasNodeProps) => (
  <BaseNode
    {...props}
    icon={nodeMetadata.condition.icon}
    color={nodeMetadata.condition.color}
    hasInput={true}
    hasOutput={false}
    hasMultipleOutputs={true}
  />
);

export const IntentClassificationNode = (props: CanvasNodeProps) => {
  const { t } = useTranslation();
  const fallbackName = t('chatflow.nodeConfig.defaultIntent', '默认意图');
  const config = props.data?.config as IntentClassificationNodeConfig | undefined;
  const intents = config?.intents || [{ name: fallbackName }];
  const intentCount = intents.length || 1;
  const outputLabels = intents.map(intent => shortenIntentLabel(intent.name || fallbackName));
  const outputHandleIds = intents.map(intent => intent.name || fallbackName);

  return (
    <BaseNode
      {...props}
      key={`${props.id}-${intentCount}-${props.data._timestamp || ''}`}
      icon={nodeMetadata.intent_classification.icon}
      color={nodeMetadata.intent_classification.color}
      hasInput={true}
      hasOutput={false}
      hasMultipleOutputs={true}
      multipleOutputsCount={Math.max(intentCount, 1)}
      outputLabels={outputLabels}
      outputHandleIds={outputHandleIds}
    />
  );
};

export const nodeComponents = {
  ...Object.fromEntries(
    (Object.keys(nodeMetadata) as NodeType[]).map((type) => [type, createStaticNode(type)]),
  ),
  condition: IfConditionNode,
  intent_classification: IntentClassificationNode,
} as Record<NodeType, React.ComponentType<CanvasNodeProps>>;

export const TimeTriggerNode = nodeComponents.celery;
export const NatsTriggerNode = nodeComponents.nats;
export const RestfulApiNode = nodeComponents.restful;
export const OpenAIApiNode = nodeComponents.openai;
export const AgentsNode = nodeComponents.agents;
export const AgUiNode = nodeComponents.agui;
export const EmbeddedChatNode = nodeComponents.embedded_chat;
export const WebChatNode = nodeComponents.web_chat;
export const MobileNode = nodeComponents.mobile;
export const HttpRequestNode = nodeComponents.http;
export const NotificationNode = nodeComponents.notification;
export const EnterpriseWechatNode = nodeComponents.enterprise_wechat;
export const EnterpriseWechatAibotNode = nodeComponents.enterprise_wechat_aibot;
export const DingtalkNode = nodeComponents.dingtalk;
export const WechatOfficialNode = nodeComponents.wechat_official;
export const MemoryReadNode = nodeComponents.memory_read;
export const MemoryWriteNode = nodeComponents.memory_write;
