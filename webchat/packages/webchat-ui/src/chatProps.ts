import type { AnswerFeedbackDetail, AnswerFeedback, ChatState, Message, WebChatConfig, LlmContextUsage, Locale } from '@webchat/core';
import type { StoredChatAttachment } from './chatAttachments';
import type { SessionAttachmentFile } from './sessionFiles';

export interface CompletedToolResult {
  toolCallId: string;
  toolCallName: string;
  content: string;
}

export interface ForkDraft {
  text: string;
  attachments?: StoredChatAttachment[];
}

export interface ChatProps extends WebChatConfig {
  onAnswerFeedback?: (messageId: number, feedback: AnswerFeedback, detail?: AnswerFeedbackDetail) => Promise<void>;
  onStateChange?: (state: ChatState) => void;
  onMessageReceived?: (message: Message) => void;
  onError?: (error: Error) => void;
  onClose?: () => void;
  botAvatarUrl?: string;
  userAvatarUrl?: string;
  /** 界面语言；未传时按 webchat 默认（中文）渲染。 */
  locale?: Locale;
  agui?: {
    enabled?: boolean;
    debug?: boolean;
  };
  showFullscreenButton?: boolean;
  showClearButton?: boolean;
  conversationHistoryEnabled?: boolean;
  guide?: string;
  /** 平台渠道所属智能体启用了作业管理时，输入框显示分发文件。 */
  jobMgmtEnabled?: boolean;
  initialContextUsage?: LlmContextUsage | null;
  showHeader?: boolean;
  apiKey?: string;
  credentials?: RequestCredentials;
  requestHeaders?: Record<string, string>;
  initialMessages?: Message[];
  historyLoading?: boolean;
  wideLayout?: boolean;
  fullscreen?: boolean;
  onFullscreenChange?: (open: boolean) => void;
  runChannelId?: string;
  initialDraft?: ForkDraft;
  onForkSession?: (id: string, draft?: ForkDraft) => void;
  onStreamingStop?: () => void;
  kickoffMessage?: string;
  onKickoffConsumed?: () => void;
  onCustomEvent?: (event: { type: 'CUSTOM'; name: string; value: unknown }) => void;
  /**
   * Host callback for a finished tool call. WebChat forwards the tool name,
   * call id, and raw result text, and does not interpret the payload.
   */
  onToolResult?: (result: CompletedToolResult) => void;
  /** 当前会话里已生成的附件。平台助手用它渲染左侧文件栏。 */
  onSessionFilesChange?: (files: SessionAttachmentFile[]) => void;
  /** @inheritdoc WebChatConfig.streamingTextBatching */
  streamingTextBatching?: WebChatConfig['streamingTextBatching'];
}
