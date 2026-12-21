import type {FormInstance, UploadFile, UploadProps} from 'antd';
import type {LlmModel} from '@/app/opspilot/types/skill';

export interface TranslationFunction {
  /** 与 `web/src/utils/i18n.ts` 的 t() 同形：缺 key 时回退 defaultMessage。 */
  (key: string, defaultMessage?: string, values?: Record<string, string | number>): string;
}

export interface KeyValueRow {
  key: string;
  value: string;
}

export interface KeyValueEditorProps {
  rows: KeyValueRow[];
  addRow: () => void;
  removeRow: (index: number) => void;
  updateRow: (index: number, field: 'key' | 'value', value: string) => void;
}

export interface BaseNodeConfigProps {
  t: TranslationFunction;
}

export interface CeleryNodeConfigProps extends BaseNodeConfigProps {
  frequency: string;
  onFrequencyChange: (value: string) => void;
}

export interface HttpNodeConfigProps extends BaseNodeConfigProps {
  paramRows: KeyValueEditorProps;
  headerRows: KeyValueEditorProps;
}

export interface AgentsNodeConfigProps extends BaseNodeConfigProps {
  skills: Array<{ id: string; name: string }>;
  loadingSkills: boolean;
  uploadedFiles: UploadFile[];
  setUploadedFiles: (files: UploadFile[]) => void;
  uploadProps: UploadProps;
  form: FormInstance;
}

export interface ApiInfoNodeConfigProps extends BaseNodeConfigProps {
  nodeType: string;
  botId: string;
  nodeId: string;
  copyApiUrl: () => void;
}

export interface WebChatNodeConfigProps extends BaseNodeConfigProps {
  form: FormInstance;
}

export type MobileNodeConfigProps = BaseNodeConfigProps;

export interface ConditionNodeConfigProps extends BaseNodeConfigProps {
  nodes: Array<{ id: string; data: { type?: string; label?: string } }>;
}

export interface IntentClassificationNodeConfigProps extends BaseNodeConfigProps {
  llmModels?: LlmModel[] | null;
  loadingLlmModels: boolean;
  form: FormInstance;
}

export interface NotificationNodeConfigProps extends BaseNodeConfigProps {
  notificationType: string;
  setNotificationType: (type: string) => void;
  notificationChannels: Array<{ id: string; name: string }>;
  loadingChannels: boolean;
  loadChannels: (type: string) => void;
  llmModels?: LlmModel[] | null;
  loadingLlmModels: boolean;
  allUsers: Array<{ id: string; username: string; name?: string; display_name?: string }>;
  loadingUsers: boolean;
  form: FormInstance;
}

export type EnterpriseWechatNodeConfigProps = BaseNodeConfigProps;

export interface EnterpriseWechatAibotNodeConfigProps extends BaseNodeConfigProps {
  botId: string;
}

export type DingtalkNodeConfigProps = BaseNodeConfigProps;

export type WechatOfficialNodeConfigProps = BaseNodeConfigProps;

export interface MemoryNodeConfigProps extends BaseNodeConfigProps {
  memorySpaces: Array<{ id: number; name: string; scope: 'personal' | 'team'; default_model?: string }>;
  loadingMemorySpaces: boolean;
  form: FormInstance;
  nodeType: 'memory_read' | 'memory_write';
  llmModels?: LlmModel[] | null;
  loadingLlmModels?: boolean;
}
