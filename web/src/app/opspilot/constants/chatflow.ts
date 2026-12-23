export const nodeMetadata = {
  celery: { icon: 'a-icon-dingshichufa1x', color: 'green', category: 'triggers', labelKey: 'chatflow.celery' },
  nats: { icon: 'WebSphereMQ', color: 'cyan', category: 'triggers', labelKey: 'chatflow.nats' },
  restful: { icon: 'RESTfulAPI', color: 'purple', category: 'triggers', labelKey: 'chatflow.restful' },
  openai: { icon: 'icon-test2', color: 'blue', category: 'triggers', labelKey: 'chatflow.openai' },
  agents: { icon: 'zhinengti', color: 'orange', category: 'agents', labelKey: 'chatflow.agents' },
  agui: { icon: 'zhinengti', color: 'teal', category: 'triggers', labelKey: 'chatflow.agui', panelIcon: 'huifu-copy' },
  embedded_chat: { icon: 'wendaduihua', color: 'purple', category: 'applications', labelKey: 'chatflow.embeddedChat' },
  web_chat: { icon: 'WebSphereMQ', color: 'cyan', category: 'applications', labelKey: 'chatflow.webChat' },
  mobile: { icon: 'zhuji', color: 'indigo', category: 'applications', labelKey: 'chatflow.mobile' },
  condition: { icon: 'tiaojianfenzhi', color: 'yellow', category: 'logic', labelKey: 'chatflow.condition' },
  intent_classification: { icon: 'question-circle-fill', color: 'purple', category: 'logic', labelKey: 'chatflow.intentClassification' },
  http: { icon: 'HTTP', color: 'cyan', category: 'actions', labelKey: 'chatflow.http' },
  notification: { icon: 'alarm', color: 'pink', category: 'actions', labelKey: 'chatflow.notification' },
  enterprise_wechat: { icon: 'qiwei2', color: 'green', category: 'applications', labelKey: 'chatflow.enterpriseWechat' },
  enterprise_wechat_aibot: { icon: 'qiwei2', color: 'green', category: 'applications', labelKey: 'chatflow.enterpriseWechatAibot' },
  dingtalk: { icon: 'dingding', color: 'blue', category: 'applications', labelKey: 'chatflow.dingtalk' },
  wechat_official: { icon: 'weixingongzhonghao', color: 'green', category: 'applications', labelKey: 'chatflow.wechatOfficial' },
  memory_read: { icon: 'zhishiku2', color: 'teal', category: 'memory', labelKey: 'chatflow.memoryRead' },
  memory_write: { icon: 'zhishiku', color: 'indigo', category: 'memory', labelKey: 'chatflow.memoryWrite' },
} as const;

export type NodeType = keyof typeof nodeMetadata;

export const nodeConfig = Object.fromEntries(
  Object.entries(nodeMetadata).map(([type, { icon, color }]) => [type, { icon, color }]),
) as { [K in NodeType]: Pick<(typeof nodeMetadata)[K], 'icon' | 'color'> };

const triggerCategories = ['triggers', 'applications'] as const;
type TriggerNodeType = {
  [K in NodeType]: (typeof nodeMetadata)[K]['category'] extends (typeof triggerCategories)[number] ? K : never
}[NodeType];

export const TRIGGER_NODE_TYPES = Object.keys(nodeMetadata).filter(
  (type) => triggerCategories.some(category => category === nodeMetadata[type as NodeType].category),
) as readonly TriggerNodeType[];

export const isTriggerNodeType = (type: string): type is TriggerNodeType =>
  TRIGGER_NODE_TYPES.some(trigger => trigger === type);

const categoryLabels = {
  triggers: 'chatflow.triggers',
  applications: 'chatflow.applications',
  agents: 'chatflow.agents',
  logic: 'chatflow.logicNodes',
  memory: 'chatflow.memoryNodes',
  actions: 'chatflow.actionNodes',
} as const;

export const nodeCategories = Object.entries(categoryLabels).map(([key, labelKey]) => ({
  key,
  labelKey,
  items: Object.entries(nodeMetadata)
    .filter(([, node]) => node.category === key)
    .map(([type, node]) => ({
      type,
      icon: 'panelIcon' in node ? node.panelIcon : node.icon,
      labelKey: node.labelKey,
    })),
}));

export const normalizeEnterpriseWechatAibotConfig = (config: any) => ({
  ...config,
  connectionMode: 'webhook',
  webhook: {
    ...(config?.webhook || {}),
    aibotid: '',
  },
});

export const handleColorClasses = {
  green: 'bg-green-500!',
  purple: 'bg-purple-500!',
  blue: 'bg-blue-500!',
  orange: 'bg-orange-500!',
  teal: 'bg-teal-500!',
  indigo: 'bg-indigo-500!',
  yellow: 'bg-yellow-500!',
  cyan: 'bg-cyan-500!',
  pink: 'bg-pink-500!',
} as const;

export const getDefaultConfig = (
  nodeType: string,
  options?: { defaultIntent?: string },
) => {
  const baseConfig = {
    inputParams: 'last_message',
    outputParams: 'last_message'
  };

  switch (nodeType) {
    case 'celery':
      return {
        ...baseConfig,
        frequency: 'daily',
        time: '00:00',
        message: ''
      };
    case 'nats':
      return baseConfig;
    case 'http':
      return {
        ...baseConfig,
        method: 'GET',
        url: '',
        params: [],
        headers: [],
        requestBody: '',
        timeout: 30,
        outputMode: 'once'
      };
    case 'agents':
      return {
        ...baseConfig,
        agent: null,
        agentName: '',
        prompt: '',
        uploadedFiles: []
      };
    case 'notification':
      return {
        ...baseConfig,
        notificationType: 'email',
        notificationMethod: '',
        notificationChannels: [],
        llmOptimizeModel: 0
      };
    case 'agui':
      return {
        name: 'AG-UI',
        inputParams: 'last_message',
        outputParams: 'last_message'
      };
    case 'embedded_chat':
      return {
        name: '嵌入式对话',
        inputParams: 'last_message',
        outputParams: 'last_message'
      };
    case 'condition':
      return {
        ...baseConfig,
        conditionField: '',
        conditionOperator: 'equals',
        conditionValue: ''
      };
    case 'intent_classification':
      return {
        ...baseConfig,
        llmModel: null,
        llmModelName: '',
        classificationRules: '',
        intents: [
          { name: options?.defaultIntent || '默认意图' }
        ]
      };
    case 'enterprise_wechat':
      return {
        ...baseConfig,
        token: '',
        secret: '',
        aes_key: '',
        corp_id: '',
        agent_id: ''
      };
    case 'enterprise_wechat_aibot':
      return {
        ...baseConfig,
        connectionMode: 'webhook',
        webhook: {
          token: '',
          encodingAESKey: '',
          aibotid: ''
        },
        websocket: {
          botId: '',
          secret: ''
        }
      };
    case 'web_chat':
      return {
        ...baseConfig,
        appName: '',
        appDescription: ''
      };
    case 'mobile':
      return {
        ...baseConfig,
        appName: '',
        appTags: [],
        appDescription: ''
      };
    case 'memory_read':
      return {
        ...baseConfig,
        memory_space_id: null,
        top_k: 5
      };
    case 'memory_write':
      return {
        ...baseConfig,
        memory_space_id: null,
        title: '',
        writeBatchSize: 30
      };
    case 'restful':
    case 'openai':
    default:
      return baseConfig;
  }
};
