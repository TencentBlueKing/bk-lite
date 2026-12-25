import { findRegenerationMessage } from '@bk-lite/chat-content/regeneration';
import { deriveChatTurnStatus, isInlineTurnStatus } from '@bk-lite/chat-content/core';
import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {Dropdown, Image, Input, message as antMessage, Modal, Popconfirm, Tooltip, Upload} from 'antd';
import {HistoryOutlined, DeleteOutlined, DownloadOutlined, FullscreenExitOutlined, FullscreenOutlined, LoadingOutlined, PaperClipOutlined, SendOutlined} from '@ant-design/icons';
import { FileDeliveryStatus, ChatMarkdownBody, ConversationActions, ConversationEdit, ConversationComposer, ConversationReceipt, ConversationFollow, ConversationEmpty, timelineAnswer, ChatContentProvider, ChatTurnStatus, ExecutionPlanPanel, normalizeThinkingText, renderChatMarkdown, sanitizeChatHtml as sanitizeHtml } from '@bk-lite/chat-content/ui';
import '@bk-lite/chat-content/style.css';
import useApiClient from '@/utils/request';
import { useWikiApi } from '@/app/opspilot/api/wiki';
import {useTranslation} from '@/utils/i18n';
import styles from '../custom-chat/index.module.scss';
import MessageActions from '../custom-chat/actions';
import PermissionWrapper from '@/components/permission';
import BrowserStepProgress from './BrowserStepProgress';
import AgentStepProgress from './AgentStepProgress';
import ToolCallGroup from './ToolCallGroup';
import { isActivePlannedExecutionStatus } from './PlannedExecutionStatus';
import WikiCitations from './WikiCitations';
import ApprovalCard from './ApprovalCard';
import WikiMaterialWriteCard from './WikiMaterialWriteCard';
import UserChoiceCard from './UserChoiceCard';
import { applyAnsweredUserChoices, dropTextAfterSkillPackageConfirm, pendingUserChoice, stripChoicePromptFromContent } from './userChoiceOptions';
import DiffReportCard from './DiffReportCard';
import ConfigAnalysisReportCard from './ConfigAnalysisReportCard';
import ReportDownloadCard from './ReportDownloadCard';
import RepairCommandsCard from './RepairCommandsCard';
import SkillView from './SkillView';
import { hydrateGeneratedFileLinks, isRenderableReportDownload, rewriteAttachmentDownloadMentions } from './downloadUrl';
import {CustomChatMessage, type UserChoiceRequest} from '@/app/opspilot/types/global';
import {useSession} from 'next-auth/react';
import {useAuth} from '@/context/auth';
import {CustomChatSSEProps} from '@/app/opspilot/types/chat';
import { useTestConversation } from './hooks/useTestConversation';
import {useSSEStream} from './hooks/useSSEStream';
import {useSendMessage} from './hooks/useSendMessage';
import {initToolCallTooltips, setToolCallRendererLocale} from './toolCallRenderer';
import { setOpspilotModuleLocale } from './i18n';
import { getStoredLocale } from '@/utils/userPreferences';
import { stripPlannedExecutionDumps } from './plannedExecutionPayload';

export function isNearChatBottom(
  node: { scrollTop: number; scrollHeight: number; clientHeight: number },
  threshold = 80,
) {
  return node.scrollHeight - node.scrollTop - node.clientHeight <= threshold;
}
import ContextUsageRing from './ContextUsageRing';
import SessionFileBar from './SessionFileBar';
import { collectSessionFiles } from './sessionFiles';
import type { LlmContextUsage } from './llmContextUsage';
import { useImeEnterGuard } from '@/app/opspilot/utils/imeKeyboard';
import {
  CHAT_ATTACHMENT_ACCEPT,
  ChatAttachmentMeta,
  clientFileError,
  downloadChatAttachmentBlob,
  fetchChatAttachmentStatus,
  isImageMime,
  listJobDistributeFiles,
  uploadChatAttachment,
  uploadJobDistributeFile,
} from './chatAttachments';
import DistributeFileButton from './DistributeFileButton';
import StagedDistributeFiles from './StagedDistributeFiles';

const messageActionsClass = `mt-1 flex h-7 items-center pointer-events-none opacity-0 transition-opacity motion-reduce:transition-none
  group-hover:pointer-events-auto group-hover:opacity-100 group-focus-within:pointer-events-auto group-focus-within:opacity-100
  [@media(hover:none)]:pointer-events-auto [@media(hover:none)]:opacity-100`;

const CustomChatSSE: React.FC<CustomChatSSEProps> = ({
  handleSendMessage,
  testConversation,
  initialMessages = [],
  startAtTop = false,
  mode = 'chat',
  guide,
  useAGUIProtocol = false,
  showHeader = true,
  requirePermission = true,
  removePendingBotMessageOnCancel = false,
  conversationHistoryEnabled = true,
  initialContextUsage = null,
  onConversationCleared,
  distributeFilesEnabled = false,
  distributeSessionId,
  onDistributeReady,
  userTextLimit,
}) => {
  const { t, locale } = useTranslation();
  const runEnabled = Boolean(testConversation);
  const { post } = useApiClient();
  const { fetchPage, fetchMaterialInfo } = useWikiApi();
  const imeEnterGuard = useImeEnterGuard();

  let session = null;
  try {
    const sessionData = useSession();
    session = sessionData.data;
  } catch (error) {
    console.warn('useSession hook error, falling back to auth context:', error);
  }

  const authContext = useAuth();
  const token = authContext?.token || (session?.user as any)?.token || null;

  const [isFullscreen, setIsFullscreen] = useState(false);
  const [value, setValue] = useState('');
  const [loading, setLoading] = useState(false);
  const [drafts, setDrafts] = useState<Array<ChatAttachmentMeta & { localId: string; file?: File }>>([]);
  const [editingId, setEditingId] = useState<string>();
  const sessionDrafts = useRef(new Map<string, { text: string; files: typeof drafts }>());
  const [stagedDistributeFiles, setStagedDistributeFiles] = useState<Array<{ id: number; name: string; size: number }>>([]);
  const [stagedListVersion, setStagedListVersion] = useState(0);
  const draftPreviewUrls = useRef(new Set<string>());
  useEffect(() => {
    const owned = draftPreviewUrls.current;
    return () => {
      owned.forEach((url) => URL.revokeObjectURL(url));
      owned.clear();
    };
  }, []);
  const releaseDraftPreview = useCallback((url?: string) => {
    if (url && draftPreviewUrls.current.delete(url)) {
      URL.revokeObjectURL(url);
    }
  }, []);
  const [markdownPreview, setMarkdownPreview] = useState<{ src: string; alt: string } | null>(null);
  const [messages, setMessages] = useState<CustomChatMessage[]>(
    initialMessages.length ? initialMessages : []
  );
  const [contextUsage, setContextUsage] = useState<LlmContextUsage | null>(
    conversationHistoryEnabled ? initialContextUsage : null
  );
  const currentBotMessageRef = useRef<CustomChatMessage | null>(null);
  const chatContentRef = useRef<HTMLDivElement>(null);
  const scrollAnimationFrameRef = useRef<number | null>(null);
  const followOutputRef = useRef(true);
  const submittingJobRef = useRef(false);
  const [planReveal, setPlanReveal] = useState<{ messageId: string; request: number }>();

  // 仅在父级提供历史消息时同步；空数组不得把正在流式的会话清空
  useEffect(() => {
    if (initialMessages.length) {
      setMessages(initialMessages);
    }
  }, [initialMessages]);

  // 初始化工具调用事件处理；渲染器与协议处理器不在 React 树内，需同步当前语言
  useEffect(() => {
    const locale = getStoredLocale() === 'en' ? 'en' : 'zh';
    setToolCallRendererLocale(locale);
    setOpspilotModuleLocale(locale);
    initToolCallTooltips();
  }, []);

  // Auto scroll
  const scrollToBottom = useCallback(() => {
    const node = chatContentRef.current;
    if (!node || !followOutputRef.current) {
      return;
    }
    node.scrollTo({
      top: node.scrollHeight,
      behavior: 'auto'
    });
  }, []);

  const handleChatScroll = useCallback(() => {
    const node = chatContentRef.current;
    if (!node) {
      return;
    }
    followOutputRef.current = isNearChatBottom(node);
  }, []);

  const scheduleScrollToBottom = useCallback(() => {
    if (runEnabled) return;
    if (scrollAnimationFrameRef.current !== null) {
      cancelAnimationFrame(scrollAnimationFrameRef.current);
    }

    scrollAnimationFrameRef.current = requestAnimationFrame(() => {
      scrollAnimationFrameRef.current = null;
      scrollToBottom();
    });
  }, [runEnabled, scrollToBottom]);

  useEffect(() => {
    if (messages.length > 0 && !startAtTop) {
      scheduleScrollToBottom();
    }
  }, [messages, scheduleScrollToBottom, startAtTop]);

  useEffect(() => {
    return () => {
      if (scrollAnimationFrameRef.current !== null) {
        cancelAnimationFrame(scrollAnimationFrameRef.current);
      }
    };
  }, []);

  const updateMessages = useCallback(
    (newMessages: CustomChatMessage[] | ((prev: CustomChatMessage[]) => CustomChatMessage[])) => {
      setMessages(prevMessages => {
        const updatedMessages =
          typeof newMessages === 'function' ? newMessages(prevMessages) : newMessages;
        return updatedMessages;
      });
      scheduleScrollToBottom();
    },
    [scheduleScrollToBottom]
  );

  // 使用自定义 Hooks
  const removeCurrentPendingBotMessage = useCallback(() => {
    const currentBotMessage = currentBotMessageRef.current;
    if (!currentBotMessage) {
      return;
    }

    // 只删尚未产出可见内容的占位气泡；已有正文/工具/卡片时保留，避免「问着问着内容没了」
    updateMessages(prevMessages => {
      const target = prevMessages.find(msg => msg.id === currentBotMessage.id);
      if (!target) {
        return prevMessages;
      }
      const hasVisibleContent = Boolean(
        target.content ||
        target.thinking ||
        target.isThinking ||
        (target.toolCalls && target.toolCalls.length > 0) ||
        (target.userChoiceRequests && target.userChoiceRequests.length > 0) ||
        (target.approvalRequests && target.approvalRequests.length > 0) ||
        (target.wikiMaterialWrites && target.wikiMaterialWrites.length > 0) ||
        (target.configDiffReports && target.configDiffReports.length > 0) ||
        (target.configAnalysisReports && target.configAnalysisReports.length > 0) ||
        (target.reportFileDownloads && target.reportFileDownloads.length > 0) ||
        (target.repairCommands && target.repairCommands.length > 0) ||
        (target.plannedExecutionSteps && target.plannedExecutionSteps.length > 0) ||
        target.jobOutputs?.length ||
        target.jobSubmitted ||
        target.jobFollowupFailures?.length ||
        target.jobTaskOutcome ||
        (target.browserStepsHistory && target.browserStepsHistory.steps.length > 0)
      );
      if (hasVisibleContent) {
        return prevMessages;
      }
      return prevMessages.filter(msg => msg.id !== currentBotMessage.id);
    });
    currentBotMessageRef.current = null;
  }, [updateMessages]);

  const { handleSSEStream, stopSSEConnection } = useSSEStream({
    token,
    useAGUIProtocol,
    updateMessages,
    setLoading,
    t,
    onCancelCleanup: removePendingBotMessageOnCancel ? removeCurrentPendingBotMessage : undefined,
    onContextUsage: setContextUsage,
  });

  const run = useTestConversation({
    conversation: testConversation,
    token,
    unavailable: t('chat.connectionError'),
    currentBot: currentBotMessageRef,
    updateMessages,
    setContextUsage,
    setLoading,
  });

  const { sendMessage } = useSendMessage({
    submitRun: runEnabled ? run.submit : undefined,
    loading,
    token,
    messages,
    updateMessages,
    setLoading,
    handleSendMessage,
    handleSSEStream,
    currentBotMessageRef,
    t
  });

  const lastMessage = messages[messages.length - 1];
  const pendingChoice = lastMessage?.role === 'bot' && (!runEnabled || run.waiting?.id === lastMessage.id) ? pendingUserChoice(lastMessage.userChoiceRequests) : undefined;
  const statusMessage = lastMessage?.role === 'bot' && (!loading || lastMessage.id === currentBotMessageRef.current?.id) ? lastMessage : undefined;
  const activeChoice = statusMessage ? pendingChoice : undefined;
  const activeApproval = !runEnabled || run.active?.id === statusMessage?.id
    ? statusMessage?.approvalRequests?.find(request => request.status === 'pending') : undefined;
  const statusTools = statusMessage?.toolCalls || [];
  const currentTool = [...statusTools].reverse().find(tool => tool.status === 'calling')?.name;
  const hasAnswer = Boolean(timelineAnswer(statusMessage?.content || '', statusMessage?.timeline).trim());
  const turnStatus = deriveChatTurnStatus({
    active: loading,
    waitingForConfirmation: Boolean(activeChoice || activeApproval),
    waitingForTarget: activeChoice?.purpose === 'job_target',
    submittedConfirmation: loading && submittingJobRef.current,
    startedAt: currentBotMessageRef.current?.createAt ? Date.parse(currentBotMessageRef.current.createAt) : undefined,
    plannedExecutionStatus: statusMessage?.plannedExecutionStatus ?? undefined,
    plannedExecutionActivity: statusMessage?.plannedExecutionActivity,
    currentTool,
    isThinking: statusMessage?.isThinking,
    isAnalyzingResult: Boolean(statusTools.length && !currentTool && !hasAnswer),
    jobSubmitted: statusMessage?.jobSubmitted,
    jobOutputs: statusMessage?.jobOutputs,
    jobOutcome: statusMessage?.jobTaskOutcome,
    hasUnconfirmedOutcome: statusMessage?.plannedExecutionSteps?.some(step => step.status === 'unconfirmed'),
  });
  const showInlineStatus = runEnabled && isInlineTurnStatus(turnStatus);
  const hasTurnProcess = Boolean(statusMessage && (
    statusTools.length || statusMessage.plannedExecutionSteps?.length || statusMessage.plannedExecutionActivity ||
    statusMessage.plannedExecutionStatus || statusMessage.jobOutputs?.length || statusMessage.jobSubmitted ||
    statusMessage.thinking || statusMessage.isThinking || statusMessage.jobTaskOutcome
  ));
  const findTurnElement = (messageId: string) =>
    Array.from(chatContentRef.current?.querySelectorAll<HTMLElement>('[data-chat-turn-message]') || [])
      .find(element => element.dataset.chatTurnMessage === messageId);

  const viewTurnProcess = () => {
    if (!statusMessage) return;
    const toggle = findTurnElement(statusMessage.id)?.querySelector<HTMLElement>('[data-execution-plan-toggle]');
    followOutputRef.current = false;
    setPlanReveal(previous => ({ messageId: statusMessage.id, request: (previous?.request || 0) + 1 }));
    toggle?.focus({ preventScroll: true });
    toggle?.scrollIntoView?.({ block: 'nearest' });
  };
  const viewTurnConfirmation = () => {
    if (!statusMessage) return;
    const requestId = activeChoice?.choice_id ?? activeApproval?.tool_call_id;
    if (!requestId) return;
    const card = Array.from(findTurnElement(statusMessage.id)?.querySelectorAll<HTMLElement>('[data-chat-confirmation-id]') || [])
      .find(element => element.dataset.chatConfirmationId === requestId);
    card?.focus({ preventScroll: true });
    card?.scrollIntoView?.({ block: 'nearest' });
  };

  const { turnFor } = run;
  const displayMessages = useMemo(() => applyAnsweredUserChoices(messages).map(msg => {
    const turn = runEnabled && msg.role === 'bot' ? turnFor(msg.id) : undefined;
    const file = turn?.file_delivery;
    if (!turn || !file) return msg;
    const downloads = file.status === 'ready' && file.filename && file.file_url ? [{
      download_id: String(file.attachment_asset_id), filename: file.filename, file_url: file.file_url,
      mime_type: 'application/octet-stream', received_at: turn.created_at,
    }] : [];
    return { ...msg, reportFileDownloads: downloads };
  }), [messages, runEnabled, turnFor]);

  // Parse links with proper HTML escaping
  const parseReferenceLinks = useCallback((content: string) => {
    // Escape HTML entities to prevent XSS
    const escapeAttr = (text: string) => {
      return text
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
    };

    const referenceRegex = /\[\[(\d+)\]\]\(([^)]+)\)/g;
    return content.replace(referenceRegex, (match, refNumber, params) => {
      const paramPairs = params.split('|');
      const urlParams = new Map();

      paramPairs.forEach((pair: string) => {
        const [key, value] = pair.split(':');
        if (key && value) urlParams.set(key, escapeAttr(value));
      });

      const chunkId = urlParams.get('chunk_id') || '';
      const knowledgeId = urlParams.get('knowledge_id') || '';
      const chunkType = urlParams.get('chunk_type') || 'Document';
      const iconType =
        chunkType === 'QA'
          ? 'wendaduihua'
          : chunkType === 'Graph'
            ? 'zhishitupu'
            : 'wendangguanlixitong-wendangguanlixitongtubiao';

      // Escape all dynamic values
      const escapedRefNumber = escapeAttr(refNumber);
      const escapedIconType = escapeAttr(iconType);

      return `<span class="reference-link inline-flex items-center gap-1" data-ref-number="${escapedRefNumber}" data-chunk-id="${chunkId}" data-knowledge-id="${knowledgeId}" data-chunk-type="${chunkType}" style="color: #1890ff; cursor: pointer; margin: 0 2px;"><svg class="icon icon-${escapedIconType} inline-block" style="width: 1em; height: 1em; vertical-align: text-bottom;" aria-hidden="true"><use href="#icon-${escapedIconType}"></use></svg></span>`;
    });
  }, []);

  const parseSuggestionLinks = useCallback((content: string) => {
    // Escape HTML entities to prevent XSS
    const escapeHtml = (text: string) => {
      return text
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
    };

    const suggestionRegex = /\[(\d+)\]\(suggest:\s*([^)]+)\)/g;
    return content.replace(suggestionRegex, (match, number, suggestionText) => {
      const trimmedText = escapeHtml(suggestionText.trim());
      return `<button class="suggestion-button inline-block text-[var(--color-text-1)] text-left border border-[var(--color-border-1)] rounded-full px-3 py-1.5 mx-1 my-1 cursor-pointer text-xs transition-all duration-200 ease-in-out hover:shadow-md hover:-translate-y-0.5 hover:border-blue-400 active:scale-95" data-suggestion="${trimmedText}">${trimmedText}</button>`;
    });
  }, []);

  const handleSuggestionClick = useCallback(
    (event: React.MouseEvent<HTMLDivElement>) => {
      if (mode !== 'chat') return;
      const target = event.target as HTMLElement;
      if (target.classList.contains('suggestion-button')) {
        const suggestionText = target.getAttribute('data-suggestion');
        if (suggestionText) sendMessage(suggestionText);
      }
    },
    [mode, sendMessage]
  );

  // 处理工具调用组的展开/折叠
  const handleToolCallClick = useCallback(
    (event: React.MouseEvent<HTMLDivElement>) => {
      const target = event.target as HTMLElement;
      
      // 处理工具组头部点击（展开/折叠工具列表）
      const groupHeader = target.closest('.tool-call-group-header') as HTMLElement | null;
      if (groupHeader) {
        event.preventDefault();
        event.stopPropagation();
        
        const group = groupHeader.closest('.tool-call-group') as HTMLElement | null;
        if (group) {
          const body = group.querySelector('.tool-call-group-body') as HTMLElement | null;
          if (body) {
            const isHidden = body.style.display === 'none';
            body.style.display = isHidden ? '' : 'none';
          }
          // 旋转箭头图标
          const expandIcon = groupHeader.querySelector('.tool-call-expand-icon') as HTMLElement | null;
          if (expandIcon) {
            const isExpanded = expandIcon.style.transform === 'rotate(90deg)';
            expandIcon.style.transform = isExpanded ? 'rotate(0deg)' : 'rotate(90deg)';
          }
        }
        return;
      }
      
      // 处理单个工具项点击（展开/折叠工具详情）
      const itemHeader = target.closest('.tool-call-item-header') as HTMLElement | null;
      if (itemHeader) {
        event.preventDefault();
        event.stopPropagation();
        
        const item = itemHeader.closest('.tool-call-item') as HTMLElement | null;
        if (item && item.getAttribute('data-has-detail') === 'true') {
          const detail = item.querySelector('.tool-call-item-detail') as HTMLElement | null;
          if (detail) {
            const isHidden = detail.style.display === 'none';
            detail.style.display = isHidden ? '' : 'none';
          }
          // 旋转箭头图标
          const expandIcon = itemHeader.querySelector('.tool-call-item-expand-icon') as HTMLElement | null;
          if (expandIcon) {
            const isExpanded = expandIcon.style.transform === 'rotate(90deg)';
            expandIcon.style.transform = isExpanded ? 'rotate(0deg)' : 'rotate(90deg)';
          }
        }
        return;
      }
    },
    []
  );

  const handleMarkdownBodyClick = useCallback(
    (event: React.MouseEvent<HTMLDivElement>) => {
      const target = event.target;
      if (target instanceof HTMLImageElement || (target instanceof HTMLElement && target.tagName === 'IMG')) {
        const image = target as HTMLImageElement;
        const src = image.currentSrc || image.getAttribute('src') || image.src;
        if (src) {
          event.preventDefault();
          event.stopPropagation();
          setMarkdownPreview({ src, alt: image.alt || '' });
          return;
        }
      }
      handleToolCallClick(event);
      handleSuggestionClick(event);
    },
    [handleSuggestionClick, handleToolCallClick]
  );

  const handleFullscreenToggle = () => setIsFullscreen(!isFullscreen);

  const handleClearMessages = async () => {
    if (runEnabled && !await run.clear()) return;
    setEditingId(undefined);
    sessionDrafts.current.delete(run.sessionId);
    stopSSEConnection();
    updateMessages([]);
    currentBotMessageRef.current = null;
    setContextUsage(null);
    onConversationCleared?.();
  };

  const attachmentPreviews = useRef(new Map<number, { url?: string }>());

  useEffect(() => {
    const previews = attachmentPreviews.current;
    return () => {
      previews.forEach(({ url }) => {
        if (url) URL.revokeObjectURL(url);
      });
      previews.clear();
    };
  }, []);

  useEffect(() => {
    const previews = attachmentPreviews.current;
    const visibleIds = new Set(messages.flatMap((msg) => (
      (msg.attachments || []).filter((item) => isImageMime(item.mime)).map((item) => item.id)
    )));
    previews.forEach(({ url }, id) => {
      if (!visibleIds.has(id)) {
        if (url) URL.revokeObjectURL(url);
        previews.delete(id);
      }
    });
    if (!token) return;
    const applyPreview = (id: number, previewUrl: string) => {
      updateMessages((prev) => prev.map((item) => ({
        ...item,
        attachments: item.attachments?.map((current) => (
          current.id === id ? { ...current, previewUrl } : current
        )),
      })));
    };
    messages.forEach((msg) => {
      (msg.attachments || []).forEach((attachment) => {
        if (!isImageMime(attachment.mime) || attachment.previewUrl) {
          return;
        }
        const existing = previews.get(attachment.id);
        if (existing) {
          if (existing.url) applyPreview(attachment.id, existing.url);
          return;
        }
        const preview: { url?: string } = {};
        previews.set(attachment.id, preview);
        downloadChatAttachmentBlob(attachment.id, token)
          .then((blob) => {
            if (previews.get(attachment.id) !== preview) return;
            const previewUrl = URL.createObjectURL(blob);
            preview.url = previewUrl;
            applyPreview(attachment.id, previewUrl);
          })
          .catch(() => undefined);
      });
    });
  }, [messages, token, updateMessages]);

  useEffect(() => {
    if (!conversationHistoryEnabled) {
      setContextUsage(null);
      return;
    }
    setContextUsage(initialContextUsage ?? null);
  }, [conversationHistoryEnabled, initialContextUsage]);

  const hasPendingDraft = drafts.some((item) => item.status === 'pending');
  const lastQuestion = displayMessages.findLast(item => item.role === 'user');
  const actionsBusy = !run.ready || run.busy || hasPendingDraft || !!editingId;
  const canEdit = !loading && !run.active && !run.waiting && !run.queue.pending.some(item => item.state === 'queued');
  const openTestSession = (id: string, initial?: { text: string; files: typeof drafts }) => {
    if (!testConversation || id === testConversation.sessionId) return;
    const saved = initial || sessionDrafts.current.get(id);
    sessionDrafts.current.set(testConversation.sessionId, { text: value, files: drafts });
    sessionDrafts.current.delete(id);
    setValue(saved?.text || '');
    setDrafts(saved?.files || []);
    setEditingId(undefined);
    setMessages([]);
    currentBotMessageRef.current = null;
    setLoading(false);
    setContextUsage(null);
    setPlanReveal(undefined);
    submittingJobRef.current = false;
    followOutputRef.current = true;
    run.openSession(id);
  };
  const branchFrom = async (message: CustomChatMessage) => {
    const question = message.role === 'user';
    const next = await run.fork(message.id, question ? 'user' : 'assistant');
    if (next) openTestSession(next.session_id, question ? {
      text: message.content,
      files: (next.fork_attachments || []).map(file => ({ ...file, localId: crypto.randomUUID() })),
    } : undefined);
  };
  const sendEdited = async (id: string, text: string) => {
    if (!canEdit || hasPendingDraft || id !== lastQuestion?.id) return false;
    const submission = await handleSendMessage?.(text, messages);
    if (!submission) return false;
    const next = await run.fork(id, 'user', submission.payload);
    if (!next) return false;
    openTestSession(next.session_id);
    return true;
  };

  const readyDrafts = drafts.filter((item) => item.status === 'ready' && item.id);
  const overUserTextLimit = userTextLimit != null && Array.from(value).length > userTextLimit;

  const handleSend = useCallback(
    async (msg: string, attachments?: ChatAttachmentMeta[], choice?: { choiceId?: string; optionKey?: string; selectedKeys?: string[] }) => {
      if (mode === 'display' || (choice?.choiceId && choice.choiceId !== pendingChoice?.choice_id)) return false;
      if (userTextLimit != null && Array.from(msg).length > userTextLimit) return false;
      const ready = (attachments || []).filter((item) => item.status === 'ready' && item.id);
      if ((msg.trim() || ready.length > 0) && (!loading || runEnabled) && token && !hasPendingDraft) {
        followOutputRef.current = true;
        if (!runEnabled) currentBotMessageRef.current = null;
        submittingJobRef.current = Boolean(
          pendingChoice?.purpose === 'job_confirmation' && choice?.optionKey &&
          choice.optionKey === pendingChoice.options[0]?.key
        );
        const files = ready.map((item) => ({
          id: item.id,
          name: item.name,
          mime: item.mime,
          size: item.size,
          status: item.status,
        }));
        const reply = choice || (pendingChoice ? { replyToChoiceId: pendingChoice.choice_id } : undefined);
        try {
          if (reply) return await sendMessage(msg, messages, files, reply);
          return await sendMessage(msg, messages, files);
        } finally {
          submittingJobRef.current = false;
        }
      }
      return false;
    },
    [hasPendingDraft, loading, runEnabled, token, sendMessage, messages, mode, pendingChoice, userTextLimit]
  );

  useEffect(() => {
    const pending = drafts.filter((item) => item.status === 'pending' && item.id);
    if (!pending.length || !token) {
      return undefined;
    }
    const timer = window.setInterval(() => {
      pending.forEach((item) => {
        fetchChatAttachmentStatus(item.id, token)
          .then((next) => {
            setDrafts((current) => current.map((draft) => (
              draft.id === item.id ? { ...draft, status: next.status, failure_reason: next.failure_reason } : draft
            )));
          })
          .catch(() => undefined);
      });
    }, 1500);
    return () => window.clearInterval(timer);
  }, [drafts, token]);

  const enqueueFile = useCallback(async (file: File) => {
    const error = clientFileError(file, drafts.length);
    if (error) {
      antMessage.error(error);
      return;
    }
    const localId = `${file.name}-${Date.now()}`;
    const previewUrl = isImageMime(file.type) ? URL.createObjectURL(file) : undefined;
    if (previewUrl) draftPreviewUrls.current.add(previewUrl);
    setDrafts((current) => [...current, {
      localId,
      id: 0,
      name: file.name,
      mime: file.type || 'application/octet-stream',
      size: file.size,
      status: 'pending',
      previewUrl,
      file,
    }]);
    try {
      const uploaded = await uploadChatAttachment(file, token);
      setDrafts((current) => current.map((draft) => (
        draft.localId === localId ? { ...draft, ...uploaded, previewUrl: draft.previewUrl } : draft
      )));
    } catch (uploadError) {
      setDrafts((current) => current.map((draft) => (
        draft.localId === localId ? { ...draft, status: 'failed', failure_reason: uploadError instanceof Error ? uploadError.message : '上传失败' } : draft
      )));
    }
  }, [drafts.length, token]);

  useEffect(() => {
    setStagedDistributeFiles([]);
  }, [distributeFilesEnabled, distributeSessionId]);

  useEffect(() => {
    if (!distributeFilesEnabled || !distributeSessionId) {
      return;
    }
    let cancelled = false;
    listJobDistributeFiles(token, distributeSessionId)
      .then((files) => {
        if (!cancelled) {
          setStagedDistributeFiles(files);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [distributeFilesEnabled, distributeSessionId, stagedListVersion, token]);

  const stageDistributeFile = useCallback(async (file: File, distributeNow: boolean) => {
    if (!distributeSessionId) {
      antMessage.error(t('chat.distributeNeedSession', '请先开始会话'));
      return;
    }
    try {
      const uploaded = await uploadJobDistributeFile(file, token, distributeSessionId);
      setStagedDistributeFiles((current) => (
        current.some((item) => item.id === uploaded.id) ? current : [...current, uploaded]
      ));
      setStagedListVersion((version) => version + 1);
      if (!distributeNow) {
        antMessage.success(t('chat.distributeStaged', '已暂存，之后在本会话说明要分发即可'));
        return;
      }
      if (!token || loading) {
        antMessage.success(t('chat.distributeStaged', '已暂存，之后在本会话说明要分发即可'));
        return;
      }
      onDistributeReady?.([uploaded.id]);
      // 确认框会等到 onOk 结束。对话一发出就返回，不要把整段执行留在弹窗后面。
      void sendMessage(`请分发文件 ${uploaded.name}`);
    } catch (uploadError) {
      antMessage.error(uploadError instanceof Error ? uploadError.message : t('chat.distributeFailed', '分发文件暂存失败'));
    }
  }, [distributeSessionId, loading, onDistributeReady, sendMessage, t, token]);

  const askDistributeFile = useCallback((file: File) => {
    // 技能测试和 Web 发布共用。平台发布的对应实现是 webchat DistributeAskDialog。
    Modal.confirm({
      title: t('chat.distributeAsk', '是否现在分发'),
      content: file.name,
      okText: t('chat.distributeNow', '现在分发'),
      cancelText: t('chat.distributeLater', '先暂存'),
      width: 416,
      centered: false,
      icon: undefined,
      okButtonProps: { danger: false },
      maskClosable: false,
      onOk: () => stageDistributeFile(file, true),
      onCancel: () => stageDistributeFile(file, false),
    });
  }, [stageDistributeFile, t]);

  const handleCopyMessage = async (content: string) => {
    let plainText = content;
    if (!runEnabled) {
      const tempDiv = document.createElement('div');
      tempDiv.innerHTML = sanitizeHtml(content);
      plainText = tempDiv.textContent || tempDiv.innerText || content;
    }
    if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(plainText);

    const textArea = document.createElement('textarea');
    textArea.value = plainText;
    textArea.className = 'fixed -left-full top-0 opacity-0';
    const active = document.activeElement;
    document.body.appendChild(textArea);
    try {
      textArea.select();
      if (!document.execCommand('copy')) throw new Error('copy');
    } finally {
      textArea.remove();
      if (active instanceof HTMLElement) active.focus({ preventScroll: true });
    }
  };

  const handleDeleteMessage = (id: string) => {
    updateMessages(messages.filter(msg => msg.id !== id));
  };

  const handleRegenerateMessage = useCallback(
    async (id: string) => {
      if (!token) return;

      const userMessage = findRegenerationMessage(messages, id);
      if (!userMessage) return;
      followOutputRef.current = true;
      // 保留全部对话记录，仅用被点击消息对应的问题重新生成（在末尾追加新答案）
      await sendMessage(userMessage.content, messages, userMessage.attachments);
    },
    [messages, token, sendMessage]
  );

  const handleApprovalDecision = useCallback((toolCallId: string, decision: 'approved' | 'rejected') => {
    updateMessages(prev => prev.map(msg => {
      if (!msg.approvalRequests) return msg;
      const updated = msg.approvalRequests.map(req =>
        req.tool_call_id === toolCallId ? { ...req, status: decision } : req
      );
      return { ...msg, approvalRequests: updated };
    }));
  }, [updateMessages]);

  const renderAttachments = (msg: CustomChatMessage) => msg.attachments?.length ? (
    <div className="mb-2 flex flex-wrap gap-2">
      {msg.attachments.map((item) => (
        isImageMime(item.mime) && item.previewUrl ? (
          <img key={item.id} src={item.previewUrl} alt={item.name} className="h-[120px] w-[120px] rounded object-cover" />
        ) : (
          <button
            key={item.id}
            type="button"
            title={t('chat.downloadFile', '点击下载')}
            className="group inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)] px-3 py-1.5 text-xs text-[var(--color-text-1)] shadow-xs transition-all hover:border-[var(--color-primary)] hover:bg-[var(--color-primary-bg)] hover:text-[var(--color-primary)]"
            onClick={() => {
              downloadChatAttachmentBlob(item.id, token)
                .then((blob) => {
                  const url = URL.createObjectURL(blob);
                  const link = document.createElement('a');
                  link.href = url;
                  link.download = item.name;
                  link.click();
                  URL.revokeObjectURL(url);
                })
                .catch(() => antMessage.error(t('chat.downloadFailed', '下载失败')));
            }}
          >
            <span>{item.name}</span>
            <DownloadOutlined className="text-[11px] opacity-0 transition-opacity group-hover:opacity-100" />
          </button>
        )
      ))}
    </div>
  ) : null;

  const renderContent = (msg: CustomChatMessage) => {
    const { content: rawContent, browserStepsHistory, thinking, isThinking, approvalRequests, userChoiceRequests, configDiffReports, configAnalysisReports, reportFileDownloads, repairCommands, agentStepProgress, skillViews, plannedExecutionSteps, plannedExecutionStatus, toolCalls, isStreamingTools, wikiMaterialWrites } = msg;
    const content = runEnabled ? timelineAnswer(rawContent, msg.timeline) : rawContent;
    const renderChoice = (request: UserChoiceRequest) => {
      const inactive = mode === 'display' || !token || hasPendingDraft
        || msg.id !== lastMessage?.id || request.choice_id !== pendingChoice?.choice_id;
      return (
        <div key={request.choice_id} data-chat-confirmation-id={request.choice_id} tabIndex={-1}>
          <UserChoiceCard
            request={request}
            token={token || ''}
            onSendMessage={(text, choice) => handleSend(text, undefined, choice)}
            readOnly={inactive}
            locked={!inactive && loading}
          />
        </div>
      );
    };
    const renderApproval = (request: NonNullable<CustomChatMessage['approvalRequests']>[number]) => (
      <div key={request.tool_call_id} data-chat-confirmation-id={request.tool_call_id} tabIndex={-1}>
        <ApprovalCard
          request={request}
          token={token || ''}
          onDecision={handleApprovalDecision}
          readOnly={mode === 'display' || (runEnabled && run.active?.id !== msg.id)}
        />
      </div>
    );
    const visibleReportFileDownloads = Array.isArray(reportFileDownloads)
      ? reportFileDownloads.filter(isRenderableReportDownload)
      : [];

    const isCurrentTurn = msg.id === currentBotMessageRef.current?.id;
    const isStreaming = Boolean(isStreamingTools || (loading && isCurrentTurn));
    const waitingForConfirmation = mode !== 'display' && msg.id === lastMessage?.id &&
      Boolean(pendingChoice || activeApproval);
    const phase = plannedExecutionStatus?.phase;
    const planning = isStreaming && (phase === 'planning' || phase === 'replanning') ? phase : undefined;
    const browserProgress = browserStepsHistory?.steps.length ? browserStepsHistory : undefined;
    const activity = isStreaming && !waitingForConfirmation ? msg.plannedExecutionActivity : undefined;
    const hasProgress = Boolean(agentStepProgress?.length || browserProgress);

    let replacedContent = parseReferenceLinks(stripPlannedExecutionDumps(content || ''));
    replacedContent = stripChoicePromptFromContent(replacedContent, userChoiceRequests);
    replacedContent = dropTextAfterSkillPackageConfirm(replacedContent, userChoiceRequests);
    replacedContent = parseSuggestionLinks(replacedContent);
    replacedContent = rewriteAttachmentDownloadMentions(replacedContent, reportFileDownloads);

    // Split content at placeholder markers and render components inline
    const renderContentWithInlineComponents = () => {
      // 规划执行时正文常为空，仍要渲染 userChoice / approval 卡片
      const markerPattern = /<!--(CONFIG_DIFF|CONFIG_ANALYSIS|USER_CHOICE):([^>]+)-->/g;
      const hasMarkers = markerPattern.test(replacedContent);

      if (!hasMarkers) {
        const html = replacedContent.trim()
          ? sanitizeHtml(hydrateGeneratedFileLinks(sanitizeHtml(renderChatMarkdown(replacedContent, true)), reportFileDownloads))
          : '';
        return (
          <>
            {html ? (
              <ChatMarkdownBody sanitizedHtml={html} onClick={handleMarkdownBodyClick} />
            ) : null}
            {Array.isArray(configDiffReports) && configDiffReports.length > 0 && (
              <div className="mt-2">
                {[...configDiffReports].sort((a, b) => (a.received_at || 0) - (b.received_at || 0)).map(report => (
                  <DiffReportCard key={report.report_id} report={report} />
                ))}
              </div>
            )}
            {Array.isArray(configAnalysisReports) && configAnalysisReports.length > 0 && (
              <div className="mt-2">
                {[...configAnalysisReports].sort((a, b) => (a.received_at || 0) - (b.received_at || 0)).map(report => (
                  <ConfigAnalysisReportCard key={report.report_id} report={report} />
                ))}
              </div>
            )}
            {visibleReportFileDownloads.length > 0 && (
              <div className="mt-2">
                {visibleReportFileDownloads.map(dl => (
                  <ReportDownloadCard key={dl.download_id} download={dl} />
                ))}
              </div>
            )}
            {Array.isArray(repairCommands) && repairCommands.length > 0 && (
              <div className="mt-2">
                {repairCommands.map(cmd => (
                  <RepairCommandsCard key={cmd.commands_id} commands={cmd} />
                ))}
              </div>
            )}
            {Array.isArray(approvalRequests) && approvalRequests.length > 0 && (
              <div className="mt-2">
                {approvalRequests.map(renderApproval)}
              </div>
            )}
            {Array.isArray(wikiMaterialWrites) && wikiMaterialWrites.length > 0 && (
              <div className="mt-2">
                {wikiMaterialWrites.map(item => (
                  <WikiMaterialWriteCard
                    key={item.material_id}
                    materialId={item.material_id}
                    phase={item.phase}
                    summary={item.summary}
                    readOnly={mode === 'display'}
                  />
                ))}
              </div>
            )}
            {Array.isArray(userChoiceRequests) && userChoiceRequests.length > 0 && (
              <div className="mt-2">
                {userChoiceRequests.map(renderChoice)}
              </div>
            )}
          </>
        );
      }

      // Has markers — split and interleave
      const segments = replacedContent.split(/<!--(?:CONFIG_DIFF|CONFIG_ANALYSIS|USER_CHOICE):[^>]+-->/);
      const markers: Array<{ type: string; id: string }> = [];
      let match;
      const re = /<!--(CONFIG_DIFF|CONFIG_ANALYSIS|USER_CHOICE):([^>]+)-->/g;
      while ((match = re.exec(replacedContent)) !== null) {
        markers.push({ type: match[1], id: match[2] });
      }

      // Track which reports/choices are rendered inline
      const renderedDiffIds = new Set<string>();
      const renderedConfigAnalysisIds = new Set<string>();
      const renderedChoiceIds = new Set<string>();

      const elements: React.ReactNode[] = [];
      for (let i = 0; i < segments.length; i++) {
        const segment = segments[i].trim();
        if (segment) {
          const segHtml = sanitizeHtml(hydrateGeneratedFileLinks(sanitizeHtml(renderChatMarkdown(segment, true)), reportFileDownloads));
          elements.push(
            <ChatMarkdownBody key={`seg-${i}`} sanitizedHtml={segHtml} onClick={handleMarkdownBodyClick} />
          );
        }
        // Render the marker component after this segment
        if (i < markers.length) {
          const marker = markers[i];
          if (marker.type === 'CONFIG_DIFF') {
            const report = configDiffReports?.find(r => r.report_id === marker.id);
            if (report) {
              renderedDiffIds.add(marker.id);
              elements.push(<DiffReportCard key={`diff-${marker.id}`} report={report} />);
            }
          } else if (marker.type === 'CONFIG_ANALYSIS') {
            const report = configAnalysisReports?.find(r => r.report_id === marker.id);
            if (report) {
              renderedConfigAnalysisIds.add(marker.id);
              elements.push(<ConfigAnalysisReportCard key={`config-analysis-${marker.id}`} report={report} />);
            }
          } else if (marker.type === 'USER_CHOICE') {
            const req = userChoiceRequests?.find(r => r.choice_id === marker.id);
            if (req) {
              renderedChoiceIds.add(marker.id);
              elements.push(renderChoice(req));
            }
          }
        }
      }

      // Render any remaining items not matched by markers (fallback)
      const remainingDiffs = configDiffReports?.filter(r => !renderedDiffIds.has(r.report_id)) || [];
      const remainingConfigAnalysisReports = configAnalysisReports?.filter(
        r => !renderedConfigAnalysisIds.has(r.report_id)
      ) || [];
      const remainingChoices = userChoiceRequests?.filter(r => !renderedChoiceIds.has(r.choice_id)) || [];

      if (remainingDiffs.length > 0) {
        elements.push(
          <div key="remaining-diffs" className="mt-2">
            {remainingDiffs.map(report => (
              <DiffReportCard key={report.report_id} report={report} />
            ))}
          </div>
        );
      }
      if (remainingConfigAnalysisReports.length > 0) {
        elements.push(
          <div key="remaining-config-analysis" className="mt-2">
            {remainingConfigAnalysisReports.map(report => (
              <ConfigAnalysisReportCard key={report.report_id} report={report} />
            ))}
          </div>
        );
      }
      if (visibleReportFileDownloads.length > 0) {
        elements.push(
          <div key="file-downloads" className="mt-2">
            {visibleReportFileDownloads.map(dl => (
              <ReportDownloadCard key={dl.download_id} download={dl} />
            ))}
          </div>
        );
      }
      if (Array.isArray(repairCommands) && repairCommands.length > 0) {
        elements.push(
          <div key="repair-commands" className="mt-2">
            {repairCommands.map(cmd => (
              <RepairCommandsCard key={cmd.commands_id} commands={cmd} />
            ))}
          </div>
        );
      }
      if (Array.isArray(approvalRequests) && approvalRequests.length > 0) {
        elements.push(
          <div key="approvals" className="mt-2">
            {approvalRequests.map(renderApproval)}
          </div>
        );
      }
      if (Array.isArray(wikiMaterialWrites) && wikiMaterialWrites.length > 0) {
        elements.push(
          <div key="wiki-material-writes" className="mt-2">
            {wikiMaterialWrites.map(item => (
              <WikiMaterialWriteCard
                key={item.material_id}
                materialId={item.material_id}
                phase={item.phase}
                summary={item.summary}
                readOnly={mode === 'display'}
              />
            ))}
          </div>
        );
      }
      if (remainingChoices.length > 0) {
        elements.push(
          <div key="remaining-choices" className="mt-2">
            {remainingChoices.map(renderChoice)}
          </div>
        );
      }

      return <>{elements}</>;
    };

    return (
      <>
        {renderAttachments(msg)}
        <ExecutionPlanPanel
          inline={runEnabled}
          elapsedMs={msg.elapsedMs}
          chunks={msg.timeline}
          steps={plannedExecutionSteps}
          tools={toolCalls}
          renderTools={(calls, streaming) => <ToolCallGroup toolCalls={calls} isStreaming={streaming} />}
          analysis={thinking}
          isAnalyzing={Boolean(isStreaming && isThinking)}
          isStreaming={isStreaming}
          waitingForConfirmation={waitingForConfirmation}
          planning={planning}
          activity={activity}
          outputs={msg.jobOutputs}
          failures={msg.jobFollowupFailures}
          outcome={msg.jobTaskOutcome}
          jobSubmitted={msg.jobSubmitted}
          revealRequest={planReveal?.messageId === msg.id ? planReveal.request : undefined}
        >
          {hasProgress && (
            <>
              {!!agentStepProgress?.length && <AgentStepProgress steps={agentStepProgress} />}
              {browserProgress && <BrowserStepProgress history={browserProgress} />}
            </>
          )}
        </ExecutionPlanPanel>
        <SkillView items={skillViews} />
        {renderContentWithInlineComponents()}
        {!!msg.wikiCitations?.length && <WikiCitations citations={msg.wikiCitations} content={replacedContent} />}
      </>
    );
  };

  const renderSend = (props: { ignoreLoading?: boolean; placeholder?: string } = {}) => {
    const { ignoreLoading, placeholder } = props;

    const onPaste = (event: React.ClipboardEvent) => {
      for (const item of Array.from(event.clipboardData?.items || [])) {
        const file = item.getAsFile();
        if (!file) continue;
        event.preventDefault();
        void enqueueFile(file);
      }
    };
    const actions = (
      <div className="flex items-center gap-1.5">
        <Upload
          accept={CHAT_ATTACHMENT_ACCEPT}
          fileList={[]}
          beforeUpload={(file) => {
            void enqueueFile(file);
            return Upload.LIST_IGNORE;
          }}
          showUploadList={false}
        >
          <Tooltip title={t('chat.uploadFile', '上传文件')}>
            <button
              type="button"
              disabled={runEnabled ? !run.ready || run.busy || !!editingId : loading}
              className="flex h-7 w-7 items-center justify-center rounded-md text-[var(--color-text-3)] hover:bg-[var(--color-fill-2)] hover:text-[var(--color-text-1)] transition-colors disabled:opacity-40"
              aria-label={t('chat.uploadFile', '上传文件')}
            >
              <PaperClipOutlined className="text-sm" />
            </button>
          </Tooltip>
        </Upload>

        {runEnabled && run.sessions.some(session => session.session_id !== testConversation?.sessionId) && (
          <Dropdown trigger={['click']} disabled={actionsBusy}
            getPopupContainer={trigger => trigger.parentElement || document.body}
            menu={{
              selectable: true, selectedKeys: [run.sessionId],
              className: 'max-h-64 overflow-y-auto',
              items: run.sessions.map(session => ({
                key: session.session_id,
                label: <div className="max-w-52 truncate" title={session.title}>{session.title}</div>,
              })),
              onClick: ({ key }) => openTestSession(key),
            }}>
            <button type="button" disabled={actionsBusy} aria-label={t('chat.historySessions', '历史会话')}
              title={t('chat.historySessions', '历史会话')}
              className="flex h-7 w-7 items-center justify-center rounded-md text-[var(--color-text-3)] hover:bg-[var(--color-fill-2)] hover:text-[var(--color-text-1)] disabled:opacity-40">
              <HistoryOutlined />
            </button>
          </Dropdown>
        )}
        <DistributeFileButton
          enabled={distributeFilesEnabled}
          disabled={loading}
          label={t('chat.distributeFile', '分发文件')}
          onFile={askDistributeFile}
        />

        <Popconfirm
          title={t('chat.clearConfirm')}
          okButtonProps={{ danger: true }}
          onConfirm={handleClearMessages}
          okText={t('chat.clear')}
          cancelText={t('common.cancel')}
          getPopupContainer={(trigger) => trigger.parentElement || document.body}
        >
          <Tooltip title={t('chat.clear', '清除对话')}>
            <button
              type="button"
              className="flex h-7 w-7 items-center justify-center rounded-md text-[var(--color-text-3)] hover:bg-[var(--color-fail)]/10 hover:text-[var(--color-fail)] transition-colors"
              disabled={runEnabled && actionsBusy}
              aria-label={t('chat.clearChat', '清空对话')}
            >
              <DeleteOutlined className="text-sm" />
            </button>
          </Tooltip>
        </Popconfirm>

        {conversationHistoryEnabled ? (
          <div className="ml-1 flex items-center">
            <ContextUsageRing usage={contextUsage} />
          </div>
        ) : null}
      </div>
    );
    const composerComponent = (
      <div className={runEnabled ? 'min-w-0' : 'relative rounded-xl border border-[var(--color-border-1)] bg-[var(--color-bg)] transition-all focus-within:border-[var(--color-primary)] focus-within:ring-2 focus-within:ring-[var(--color-primary-bg-active)]'}>
        {distributeFilesEnabled ? (
          <StagedDistributeFiles
            files={stagedDistributeFiles}
            label={t('chat.stagedDistributeFiles', '待分发文件')}
          />
        ) : null}
        {drafts.length > 0 && (
          <div className="flex flex-wrap gap-2 p-2.5 pb-0">
            {drafts.map((draft) => (
              <div key={draft.localId} className="flex items-center gap-1 rounded-md border border-[var(--color-border-1)] px-2 py-1 text-xs" data-testid="attachment-chip">
                {draft.status === 'pending' ? <LoadingOutlined spin /> : null}
                {draft.previewUrl ? <img src={draft.previewUrl} alt={draft.name} className="h-8 w-8 rounded object-cover" /> : null}
                <span className={draft.status === 'failed' ? 'text-[var(--color-fail)]' : 'text-[var(--color-text-2)]'}>
                  {draft.name}
                  {draft.status === 'pending' ? ` · ${t('chat.fileParsing', '文件解析中')}` : ''}
                  {draft.status === 'failed' ? ` · ${draft.failure_reason || t('chat.fileFailed', '解析失败')}` : ''}
                </span>
                <button
                  type="button"
                  onClick={() => {
                    releaseDraftPreview(draft.previewUrl);
                    setDrafts((current) => current.filter((item) => item.localId !== draft.localId));
                  }}
                  aria-label={t('chat.deleteImage', '删除图片')}
                >
                  ×
                </button>
              </div>
            ))}
          </div>
        )}

        {runEnabled ? (
          <>
            {run.error && <div role="alert" className="pb-2 text-xs text-[var(--color-fail)]">{run.error}</div>}
            <ConversationComposer
              {...run.queue}
              value={value}
              onChange={setValue}
              onSubmit={async text => {
                if (!await handleSend(text, readyDrafts)) return;
                setValue(current => current === value ? '' : current);
                readyDrafts.forEach(draft => releaseDraftPreview(draft.previewUrl));
                setDrafts(current => current.filter(item => !readyDrafts.some(draft => item.localId === draft.localId)));
              }}
              onSteer={run.active && run.active.status !== 'stopping' ? async text => {
                if (await run.steer(text)) setValue(current => current === value ? '' : current);
              } : undefined}
              onResend={(id, text) => sendMessage(text, messages, [], undefined, id)}
              onStop={run.stop}
              waiting={Boolean(run.waiting)}
              loading={loading}
              disabled={actionsBusy}
              hasAttachments={readyDrafts.length > 0}
              actions={actions}
              userTextLimit={userTextLimit}
              onPaste={onPaste}
              placeholder={pendingChoice ? t('chat.replyToPendingChoice', '回复上面的问题...') : placeholder}
            />
          </>
        ) : (
          <>
        <div className="px-3 pt-2.5">
          <Input.TextArea
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder={pendingChoice ? t('chat.replyToPendingChoice', '回复上面的问题...') : (placeholder || t('chat.inputPlaceholder', '请输入消息...'))}
            autoSize={{ minRows: 2, maxRows: 6 }}
            bordered={false}
            className="!p-0 text-[13px] leading-relaxed resize-none bg-transparent placeholder:text-[var(--color-text-4)] focus:shadow-none"
            onCompositionStart={imeEnterGuard.onCompositionStart}
            onCompositionEnd={imeEnterGuard.onCompositionEnd}
            onKeyDown={(e) => {
              if (!imeEnterGuard.handleEnterKey(e)) {
                return;
              }
              if ((value.trim() || readyDrafts.length > 0) && !loading && !hasPendingDraft && !overUserTextLimit) {
                const currentDrafts = [...readyDrafts];
                drafts.forEach((draft) => {
                  releaseDraftPreview(draft.previewUrl);
                });
                setDrafts([]);
                setValue('');
                handleSend(value, currentDrafts);
              }
            }}
            onPaste={onPaste}
          />
        </div>

        <div className="flex items-center justify-between px-3 pb-2 pt-1 border-t border-[var(--color-fill-2)]/60 mt-1">
          {actions}
          <div className="flex items-center gap-2.5">
            <span className="hidden select-none text-[11px] text-[var(--color-text-4)] sm:inline">
              {t('chat.enterHint', 'Enter 发送 · Shift+Enter 换行')}
            </span>

            {loading && !ignoreLoading ? (
              <Tooltip title={t('chat.clickCancel', '点击以取消')}>
                <button
                  type="button"
                  onClick={stopSSEConnection}
                  className="flex h-7 w-7 items-center justify-center rounded-full bg-red-500 text-white shadow-xs hover:bg-red-600 active:scale-95 transition-all cursor-pointer"
                  aria-label={t('chat.stopGenerating', '停止生成')}
                >
                  <span className="h-2.5 w-2.5 rounded-xs bg-white" />
                </button>
              </Tooltip>
            ) : (
              <Tooltip title={hasPendingDraft ? t('chat.fileParsing', '文件解析中') : (value.trim() || readyDrafts.length > 0 ? `${t('chat.send')} ↵` : t('chat.inputMessage'))}>
                <button
                  type="button"
                  disabled={hasPendingDraft || overUserTextLimit || (!value.trim() && readyDrafts.length === 0)}
                  onClick={() => {
                    if (hasPendingDraft || overUserTextLimit) return;
                    if (value.trim() || readyDrafts.length > 0) {
                      const currentDrafts = [...readyDrafts];
                      drafts.forEach((draft) => {
                        releaseDraftPreview(draft.previewUrl);
                      });
                      setDrafts([]);
                      setValue('');
                      handleSend(value, currentDrafts);
                    }
                  }}
                  className={`flex h-7 w-7 items-center justify-center rounded-full shadow-xs transition-all ${
                    (!hasPendingDraft && !overUserTextLimit && (value.trim() || readyDrafts.length > 0))
                      ? 'bg-[var(--color-primary)] text-white hover:scale-105 active:scale-95 cursor-pointer'
                      : 'bg-[var(--color-fill-2)] text-[var(--color-text-4)] cursor-not-allowed'
                  }`}
                  aria-label={t('chat.sendMessage', '发送消息')}
                >
                  <SendOutlined className="text-xs" />
                </button>
              </Tooltip>
            )}
          </div>
        </div>
          </>
        )}
      </div>
    );

    return requirePermission ? (
      <PermissionWrapper requiredPermissions={['Test']}>
        {composerComponent}
      </PermissionWrapper>
    ) : composerComponent;
  };

  const stopSSEConnectionRef = useRef(stopSSEConnection);
  stopSSEConnectionRef.current = stopSSEConnection;

  // 仅在真正卸载时中断；勿把 stopSSEConnection 放进依赖，避免 identity 变化误清会话
  useEffect(() => {
    return () => {
      stopSSEConnectionRef.current();
    };
  }, []);


  return (
    <ChatContentProvider value={{ locale, translate: t, post, submitApproval: async body => { await post('/opspilot/bot_mgmt/submit_approval/', body); }, loadCitation: async citation => {
      if (citation.kind.includes('material')) { const info = await fetchMaterialInfo(citation.id); return info.parsed_markdown || info.original || info.ai_summary || ''; }
      return (await fetchPage(citation.id)).body || '';
    } }}>
    <div className={`rounded-lg h-full ${runEnabled ? 'bk-conversation' : ''} ${isFullscreen ? styles.fullscreen : ''}`}>
      {markdownPreview ? <span data-testid="markdown-preview-open" hidden>{markdownPreview.src}</span> : null}
      <Image
        alt={markdownPreview?.alt || ''}
        src={markdownPreview?.src}
        wrapperStyle={{ display: 'none' }}
        preview={{
          visible: Boolean(markdownPreview),
          src: markdownPreview?.src,
          onVisibleChange: (visible) => {
            if (!visible) setMarkdownPreview(null);
          },
          getContainer: () => document.body,
          zIndex: 10000,
        }}
      />
      {mode === 'chat' && showHeader && (
        <div className="flex justify-between items-center mb-3">
          <h2 className="text-base font-semibold">{t('chat.test')}</h2>
          <div>
            <button title="fullScreen" onClick={handleFullscreenToggle} aria-label="Toggle Fullscreen">
              {isFullscreen ? <FullscreenExitOutlined /> : <FullscreenOutlined />}
            </button>
          </div>
        </div>
      )}
      <div
        className={`flex flex-col rounded-lg ${mode === 'display' ? 'px-0 py-2' : 'p-4'} h-full overflow-hidden ${styles.chatContainer}`}
        style={{
          height: isFullscreen ? 'calc(100vh - 70px)' : mode === 'chat' ? (showHeader ? 'calc(100% - 40px)' : '100%') : '100%'
        }}
      >
        <div
          ref={chatContentRef}
          onScroll={handleChatScroll}
          className={`flex-1 chat-content-wrapper overflow-y-auto overflow-x-hidden pb-4 ${mode === 'display' ? 'px-6' : ''}`}
        >
          {(runEnabled ? run.ready && !displayMessages.length : !!guide) && (
            <ConversationEmpty guide={guide} compact={!runEnabled} onSelect={item => handleSend(item, [])} />
          )}
          <div className={`flex flex-col gap-3 ${runEnabled ? 'bk-conversation-thread' : ''}`}>
            {displayMessages.map(msg => {
              const isUser = msg.role === 'user';
              const hasBrowserSteps = msg.browserStepsHistory && msg.browserStepsHistory.steps.length > 0;
              const hasThinking = Boolean(normalizeThinkingText(msg.thinking)) || Boolean(msg.isThinking);
              const hasPlanStatus = isActivePlannedExecutionStatus(msg.plannedExecutionStatus?.phase);
              const hasPlanSteps = Array.isArray(msg.plannedExecutionSteps) && msg.plannedExecutionSteps.length > 0;
              const hasJobDetails = Boolean(msg.jobOutputs?.length || msg.jobFollowupFailures?.length || msg.jobTaskOutcome || msg.jobSubmitted);
              const isEmptyMessage = !msg.content && !msg.timeline?.length && !hasBrowserSteps && !hasThinking && !hasPlanStatus && !hasPlanSteps &&
                !hasJobDetails && !msg.toolCalls?.length && !msg.agentStepProgress?.length &&
                !msg.approvalRequests?.length && !msg.userChoiceRequests?.length;
              const isCurrentBotLoading = loading && currentBotMessageRef.current?.id === msg.id;

              const turn = runEnabled ? run.turnFor(msg.id) : undefined;
              const completed = turn?.status === 'completed';
              if (isUser) {
                const last = lastQuestion?.id === msg.id;
                if (runEnabled && editingId === msg.id) {
                  return (
                    <div key={msg.id} data-conversation-message className="w-full">
                      {renderAttachments(msg)}
                      <ConversationEdit text={msg.content} userTextLimit={userTextLimit}
                        onSubmit={text => sendEdited(msg.id, text)} onCancel={() => setEditingId(undefined)} />
                    </div>
                  );
                }
                return (
                  <div key={msg.id} data-conversation-message={runEnabled || undefined} className="group flex flex-col items-end w-full">
                    <div className={`${styles.userMessageBubble} ${runEnabled ? 'bk-conversation-user' : ''}`}>
                      {renderContent(msg)}
                    </div>
                    {runEnabled && <ConversationReceipt receipt={run.receipts.get(msg.id)} />}
                    {runEnabled && mode === 'chat' && (
                      <ConversationActions role="user" text={msg.content} disabled={actionsBusy}
                        onEdit={last && canEdit && turn?.can_replay ? () => setEditingId(msg.id) : undefined}
                        onFork={!last && turn?.can_replay ? () => void branchFrom(msg) : undefined} />
                    )}
                    {!runEnabled && mode === 'chat' && (
                      <div className={messageActionsClass}>
                        <MessageActions
                          message={msg}
                          onCopy={handleCopyMessage}
                          onRegenerate={handleRegenerateMessage}
                          onDelete={handleDeleteMessage}
                        />
                      </div>
                    )}
                  </div>
                );
              }

              return (
                <div key={msg.id} data-conversation-message={runEnabled || undefined} data-chat-turn-message={msg.id} className="group flex flex-col items-start w-full text-[13px] leading-relaxed text-[var(--color-text-1)]">
                  <div className="w-full">
                    {(!isEmptyMessage || !isCurrentBotLoading) && renderContent(msg)}
                    {turn?.file_delivery && <FileDeliveryStatus file={turn.file_delivery}
                      disabled={actionsBusy} onRetry={mode === 'chat' ? () => run.retryFile(turn) : undefined} />}
                  </div>
                  {runEnabled && mode === 'chat' && (completed || turn?.status === 'stopped' || turn?.status === 'failed') && (
                    <ConversationActions role="assistant" disabled={actionsBusy} latest={lastMessage?.id === msg.id}
                      text={timelineAnswer(msg.content, msg.timeline).replace(/<!--(CONFIG_DIFF|CONFIG_ANALYSIS|USER_CHOICE):[^>]+-->/g, '').trim()}
                      feedback={turn?.feedback} onFeedback={completed ? value => run.feedback(msg.id, value) : undefined}
                      onFork={completed ? () => void branchFrom(msg) : undefined}
                      onRetry={turn?.status === 'failed' && !turn.file_delivery && canEdit && turn.can_replay && lastQuestion?.id === turn.client_id
                        ? () => void sendEdited(turn.client_id, turn.message) : undefined} />
                  )}
                  {!runEnabled && !isCurrentBotLoading && mode === 'chat' && (
                    <div className={messageActionsClass}>
                      <MessageActions
                        message={msg}
                        onCopy={handleCopyMessage}
                        onRegenerate={handleRegenerateMessage}
                        onDelete={handleDeleteMessage}
                      />
                    </div>
                  )}
                </div>
              );
            })}
            {showInlineStatus && !currentTool && !hasAnswer && (
              <ChatTurnStatus state={turnStatus} inline />
            )}
          </div>
        </div>

        {mode === 'chat' && (
          <div className={`flex-shrink-0 pt-2 ${runEnabled ? 'relative bk-conversation-footer' : ''}`}>
            {runEnabled && <ConversationFollow key={run.sessionId} scroller={chatContentRef} revision={messages} />}
            <SessionFileBar files={collectSessionFiles(displayMessages)} />
            <ChatTurnStatus
              state={showInlineStatus ? null : turnStatus}
              onViewProcess={hasTurnProcess ? viewTurnProcess : undefined}
              onViewConfirmation={activeChoice || activeApproval ? viewTurnConfirmation : undefined}
            />
            {renderSend({
              placeholder: t('chat.inputPlaceholder'),
            })}
          </div>
        )}
      </div>
    </div>
    </ChatContentProvider>
  );
};

export default CustomChatSSE;
