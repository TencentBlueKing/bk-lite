'use client';

import { pendingUserChoice } from '@bk-lite/chat-content/userChoiceOptions';

import { ChatContentProvider, ChatTurnStatus, ConversationComposer, ConversationReceipt, ConversationFollow, ConversationEmpty, useConversationRun } from '@bk-lite/chat-content/ui';
import { applyChatContentEvent, deriveChatTurnStatus, isInlineTurnStatus, isChatContentEvent, type ChatContentState } from '@bk-lite/chat-content/core';
import { setContentLocale } from '@bk-lite/chat-content/translation';
import { loadWikiCitation } from '@bk-lite/chat-content/wikiCitation';
import React, {
  useState,
  useEffect,
  useLayoutEffect,
  useRef,
  useCallback,
  useMemo,
} from 'react';
import {
  SessionManager,
  StateMachine,
  SSEStreamParser,
  Message,
  MessageContent,
  MessageType,
  generateId,
  isSilentCustomEvent,
  normalizeWebChatConfig,
  parseLlmContextUsage,
  type AnswerFeedbackDetail, type AnswerFeedback,
  type LlmContextUsage,
} from '@webchat/core';
import { AGUIHandler, AGUIEvent, type CustomProtocolEvent } from './agui';
import type { ChatProps } from './chatProps';
import { createAGUIEventHandler, shouldShowAnalyzingIndicator } from './aguiEventHandler';
import { getContentChunks, splitMessageContent } from './contentChunks';
import { parseLegacyMessage } from './legacyMessage';
import { getMessageCopyText } from './messageContentActions';
import { useMessageHandlers } from './hooks/useMessageHandlers';
import { ConfirmDialog } from './components/ConfirmDialog';
import { DistributeAskDialog } from './components/DistributeAskDialog';
import { formatDegradedCustomEvent, isBlockingHitlEvent } from './customEvents';
import { ConversationSkeleton } from './components/ConversationSkeleton';
import { PillComposer } from './components/PillComposer';
import ContextUsageRing from './components/ContextUsageRing';
import { collectSessionAttachmentFiles } from './sessionFiles';
import { applyPlannedExecutionActivity, applyPlannedExecutionStep, createPlannedExecutionState, type PlannedExecutionActivity } from './plannedExecution';
import { attachmentMetadata, chatAttachmentEndpoints, fetchChatAttachmentStatus, isAllowedChatFile, listJobDistributeFiles, uploadChatFile, uploadJobDistributeFile, type StoredChatAttachment } from './chatAttachments';
import {
  pendingImagesReducer,
  readFileAsDataUrl,
  readImageBatch,
  inspectImageBatch,
  resolveImageBudget,
  validateImageBatch,
  validateImagePixelBudget,
  type ImageBudgetViolation,
  type PendingImage,
  type PendingImageAction,
} from './imageBudget';
import {
  isAbortError,
  runOwnedStream,
  StreamLifecycle,
  toError,
} from './streamLifecycle';
import { WC } from './chrome';
import { useTranslator, WebChatLocaleProvider } from './useTranslator';

export type { ChatProps };

const PLATFORM_MESSAGE_LIMIT = 4000;

const MessageBubble = React.lazy(async () => {
  const mod = await import('./components/MessageBubble');
  return { default: mod.MessageBubble };
});

function ScrollToLatestMessage({ messagesScrollerRef, messages, activeChoiceId, activity }: {
  messagesScrollerRef: React.RefObject<HTMLDivElement>;
  messages: Message[];
  activeChoiceId: string | null;
  activity?: PlannedExecutionActivity;
}) {
  useEffect(() => {
    // Keep the outer panel and its composer in place.
    const scroller = messagesScrollerRef.current;
    if (!scroller) return;
    scroller.scrollTop = scroller.scrollHeight;
  }, [messagesScrollerRef, messages, activeChoiceId, activity]);
  return null;
}

// 图片大小上限（字节），默认 4MB，可通过 NEXT_PUBLIC_MAX_IMAGE_SIZE 环境变量覆盖
const MAX_IMAGE_SIZE =
  (typeof process !== 'undefined' && process.env?.NEXT_PUBLIC_MAX_IMAGE_SIZE
    ? parseInt(process.env.NEXT_PUBLIC_MAX_IMAGE_SIZE, 10)
    : 0) || 4 * 1024 * 1024;

/** 已有 Api-Authorization 或 Authorization 时不改写。仅有 apiKey 时按平台约定补 Bearer。 */
function chatAuthHeaders(
  requestHeaders: Record<string, string> | undefined,
  apiKey?: string,
): Record<string, string> {
  const headers: Record<string, string> = { ...(requestHeaders || {}) };
  if (apiKey && !headers['Api-Authorization'] && !headers.Authorization) {
    headers.Authorization = `Bearer ${apiKey}`;
  }
  return headers;
}

const ChatInner = React.forwardRef<HTMLDivElement, ChatProps>((props, ref) => {
  const t = useTranslator();
  const {
    sseUrl,
    customData,
    // theme = 'light',
    title = 'Chat',
    subtitle,
    placeholder,
    enableStorage = true,
    storageKey = 'webchat_session',
    storageScope,
    onStateChange,
    onMessageReceived,
    onAnswerFeedback,
    onError,
    onClose,
    agui,
    showFullscreenButton = true,
    showClearButton = false,
    conversationHistoryEnabled = true,
    guide,
    jobMgmtEnabled = false,
    initialContextUsage = null,
    showHeader = true,
    apiKey,
    credentials,
    requestHeaders,
    initialMessages,
    historyLoading = false,
    wideLayout = false,
    fullscreen,
    onFullscreenChange,
    onStreamingStop,
    runChannelId,
    initialDraft,
    onForkSession,
    onCustomEvent,
    onToolResult,
    onSessionFilesChange,
    platform,
    locale,
    kickoffMessage,
    onKickoffConsumed,
    streamingTextBatching = true,
    maxImageCount,
    maxImagePixels,
    maxTotalImageBytes,
    maxTotalImagePixels,
    imageReadConcurrency,
    allowUnknownImagePreview,
    collectContext,
  } = normalizeWebChatConfig(props) as ChatProps;
  const imageBudget = React.useMemo(
    () => resolveImageBudget({
      allowUnknownImagePreview,
      imageReadConcurrency,
      maxImageCount,
      maxImagePixels,
      maxTotalImageBytes,
      maxTotalImagePixels,
    }),
    [
      allowUnknownImagePreview,
      imageReadConcurrency,
      maxImageCount,
      maxImagePixels,
      maxTotalImageBytes,
      maxTotalImagePixels,
    ],
  );

  // State
  const [messages, setMessages] = useState<Message[]>([]);
  const handleAnswerFeedback = useCallback(async (messageId: number, feedback: AnswerFeedback, detail?: AnswerFeedbackDetail) => {
    if (!onAnswerFeedback) return;
    await onAnswerFeedback(messageId, feedback, detail);
    setMessages(prev => prev.map(msg => msg.persistedMessageId === messageId
      ? { ...msg, feedback, feedbackDetail: detail ?? (msg.feedback === feedback ? msg.feedbackDetail : undefined) } : msg));
  }, [onAnswerFeedback]);
  const [editingId, setEditingId] = useState<string>();
  const [inputValue, setInputValue] = useState(initialDraft?.text ?? '');
  const [isLoading, setIsLoading] = useState(false);
  const [turn, setTurn] = useState<{ startedAt: number; previousMessageId?: string; submittedConfirmation: boolean }>();
  const [revealedPlan, setRevealedPlan] = useState<{ messageId: string; request: number }>();
  const [liveActivity, setLiveActivity] = useState<PlannedExecutionActivity>();
  const [isThinking, setIsThinking] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [showClearConfirm, setShowClearConfirm] = useState(false);
  const [stagedDistributeFiles, setStagedDistributeFiles] = useState<Array<{ id: number; name: string; size: number }>>([]);
  const [stagedListVersion, setStagedListVersion] = useState(0);
  const [pendingDistributeFile, setPendingDistributeFile] = useState<File | null>(null);
  const distributeInputRef = useRef<HTMLInputElement>(null);
  const distributeSessionId = typeof customData?.session_id === 'string' ? customData.session_id.trim() : '';
  const [imageSelectionError, setImageSelectionError] = useState<string | null>(null);
  const [uploadedImages, setUploadedImages] = useState<PendingImage[]>([]);
  const [documentChips, setDocumentChips] = useState<Array<StoredChatAttachment & { localKey: string }>>(
    () => initialDraft?.attachments?.map(item => ({ ...item, localKey: generateId() })) ?? [],
  );
  const pendingAttachmentIdsRef = useRef<Set<number>>(new Set());
  const attachmentPollMetaRef = useRef<Map<number, { failures: number }>>(new Map());
  const selectedFilesRef = useRef<File[]>([]);
  const [hitlEvent, setHitlEvent] = useState<CustomProtocolEvent | null>(null);
  const [contextUsage, setContextUsage] = useState<LlmContextUsage | null>(null);

  // Refs
  const sessionManagerRef = useRef<SessionManager | null>(null);
  const stateMachineRef = useRef<StateMachine | null>(null);
  const aguiHandlerRef = useRef<AGUIHandler | null>(null);
  const messagesScrollerRef = useRef<HTMLDivElement>(null);
  const streamingContentRef = useRef<string>('');
  const currentRunRef = useRef<string>();
  const currentMessageIdRef = useRef<string | null>(null);
  const plannedStateRef = useRef(createPlannedExecutionState());
  const streamingTextBatchingRef = useRef(streamingTextBatching);
  streamingTextBatchingRef.current = streamingTextBatching;
  const streamLifecycleRef = useRef<StreamLifecycle | null>(null);
  const uploadedImagesRef = useRef<PendingImage[]>([]);
  const pendingImageBatchesRef = useRef(new Map<symbol, { controller: AbortController; files: readonly File[] }>());
  const imageBatchQueueRef = useRef<Promise<void>>(Promise.resolve());
  const imageSelectionGenerationRef = useRef(0);
  if (!streamLifecycleRef.current) {
    streamLifecycleRef.current = new StreamLifecycle();
  }
  const cancelPendingImageBatches = useCallback(() => {
    imageSelectionGenerationRef.current += 1;
    pendingImageBatchesRef.current.forEach(({ controller }) => controller.abort());
    pendingImageBatchesRef.current.clear();
  }, []);
  const onStateChangeRef = useRef(onStateChange);
  useLayoutEffect(() => {
    onStateChangeRef.current = onStateChange;
  }, [onStateChange]);
  // 保持 onMessageReceived 最新引用，避免 useEffect 空 deps 闭包固化旧 prop
  const onMessageReceivedRef = useRef(onMessageReceived);
  useEffect(() => {
    onMessageReceivedRef.current = onMessageReceived;
  }, [onMessageReceived]);

  useEffect(() => {
    setStagedDistributeFiles([]);
  }, [jobMgmtEnabled, distributeSessionId]);

  useEffect(() => {
    if (!jobMgmtEnabled || !distributeSessionId || !sseUrl) {
      return;
    }
    let cancelled = false;
    listJobDistributeFiles(sseUrl, distributeSessionId, chatAuthHeaders(requestHeaders, apiKey))
      .then((files) => {
        if (!cancelled) {
          setStagedDistributeFiles(files);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [apiKey, distributeSessionId, jobMgmtEnabled, requestHeaders, sseUrl, stagedListVersion]);

  // Initialize core components
  useEffect(() => {
    const streamLifecycle = streamLifecycleRef.current;
    streamLifecycle?.mount();
    handleAGUIEvent.cancelPendingText();
    streamingContentRef.current = '';
    currentMessageIdRef.current = null;
    setIsLoading(false);
    setIsThinking(false);
    setTurn(undefined);
    setRevealedPlan(undefined);
    setHitlEvent(null);
    setContextUsage(null);

    // Initialize SessionManager
    sessionManagerRef.current = new SessionManager({
      enableStorage,
      storageKey,
      storageScope,
      customData,
    });

    // Initialize StateMachine
    stateMachineRef.current = new StateMachine('idle');
    const unsubscribeState = stateMachineRef.current.on((event) => {
      onStateChangeRef.current?.(event.to);
    });

    // Initialize SSEHandler - 不再需要，我们用 fetch 直接处理
    // Initialize AGUIHandler (默认启用)
    aguiHandlerRef.current = new AGUIHandler(agui || { enabled: true, debug: false });
    const aguiSubscription = setupAGUIEventHandlers();
    // Load previous session
    const session = sessionManagerRef.current.initSession();
    const restoredMessages = initialMessages && initialMessages.length > 0
      ? [...initialMessages]
      : [...session.messages];
    session.messages = [...restoredMessages];
    setMessages(restoredMessages);

    return () => {
      handleAGUIEvent.cancelPendingText();
      cancelPendingImageBatches();
      void streamLifecycle?.dispose();
      aguiSubscription?.unsubscribe();
      aguiHandlerRef.current?.destroy();
      unsubscribeState();
      stateMachineRef.current?.destroy();
    };
  }, [cancelPendingImageBatches, enableStorage, storageKey, storageScope]);

  // Setup AG-UI event handlers
  const setupAGUIEventHandlers = () => {
    if (!aguiHandlerRef.current) return;

    return aguiHandlerRef.current.getEventStream().subscribe((event: AGUIEvent) => {
      handleAGUIEvent(event);
    });
  };

  // Add message to state and session
  const addMessage = useCallback((message: Message) => {
    if (currentRunRef.current && message.sender === 'bot') currentMessageIdRef.current = message.id;
    setMessages((prev) => {
      if (prev.some((msg) => msg.id === message.id)) {
        console.warn('Duplicate message detected, skipping:', message.id);
        return prev;
      }
      return [...prev, message];
    });
    sessionManagerRef.current?.addMessage(message);
    onMessageReceivedRef.current?.(message);
  }, []);

  useEffect(() => {
    const session = sessionManagerRef.current?.getSession();
    if (session) {
      session.messages = [...messages];
      sessionManagerRef.current?.saveSession();
    }
  }, [messages]);

  const restoring = useRef(false);
  const onToolResultRef = useRef(onToolResult);
  onToolResultRef.current = result => {
    if (!restoring.current) onToolResult?.(result);
  };
  const handleAGUIEvent = useMemo(
    () =>
      createAGUIEventHandler({
        currentMessageIdRef,
        streamingContentRef,
        sessionManagerRef,
        stateMachineRef,
        onMessageReceivedRef,
        setMessages,
        setIsLoading,
        setIsThinking,
        addMessage,
        onToolResultRef,
        streamingTextBatchingRef,
        plannedStateRef,
      }),
    [addMessage]
  );

  const sessionId =
    customData && typeof customData.session_id === 'string' ? customData.session_id : '';
  const appliedSessionRef = useRef<string | null>(null);
  useEffect(() => {
    if (!sessionId) {
      return;
    }
    if (appliedSessionRef.current === null) {
      appliedSessionRef.current = sessionId;
      if (initialMessages && initialMessages.length > 0) {
        setMessages(initialMessages);
      }
      return;
    }
    if (appliedSessionRef.current === sessionId) {
      if (initialMessages && initialMessages.length > 0) {
        setMessages((prev) => {
          if (
            prev.length === initialMessages.length &&
            prev.every((item, index) => item.id === initialMessages[index]?.id)
          ) {
            return prev;
          }
          return initialMessages;
        });
      }
      return;
    }
    appliedSessionRef.current = sessionId;
    void streamLifecycleRef.current?.cancel('session-cleared');
    handleAGUIEvent.cancelPendingText();
    cancelPendingImageBatches();
    streamingContentRef.current = '';
    currentMessageIdRef.current = null;
    setIsLoading(false);
    setIsThinking(false);
    setTurn(undefined);
    setRevealedPlan(undefined);
    setHitlEvent(null);
    setContextUsage(null);
    sessionManagerRef.current?.clearSession();
    sessionManagerRef.current?.initSession();
    setMessages(initialMessages && initialMessages.length > 0 ? initialMessages : []);
  }, [cancelPendingImageBatches, handleAGUIEvent, initialMessages, sessionId]);

  const appliedUsageSessionRef = useRef<string | null>(null);
  useEffect(() => {
    if (!conversationHistoryEnabled) {
      appliedUsageSessionRef.current = sessionId || null;
      setContextUsage(null);
      return;
    }
    if (!sessionId) {
      return;
    }
    if (appliedUsageSessionRef.current !== sessionId) {
      appliedUsageSessionRef.current = sessionId;
      setContextUsage(initialContextUsage ?? null);
      return;
    }
    if (initialContextUsage) {
      setContextUsage(initialContextUsage);
    }
  }, [conversationHistoryEnabled, initialContextUsage, sessionId]);

  // Handle legacy message format (fallback)
  const handleLegacyMessage = (data: unknown) => {
    const legacy = parseLegacyMessage(data);
    if (!legacy) return;

    const botMsg: Message = {
      id: legacy.id || generateId(),
      type: legacy.type,
      content: legacy.content,
      sender: 'bot',
      timestamp: Date.now(),
      metadata: legacy.metadata,
    };
    if (onAnswerFeedback) currentMessageIdRef.current = botMsg.id;
    addMessage(botMsg);
  };

  const applyCustomEvent = (event: CustomProtocolEvent) => {
    if (!restoring.current) onCustomEvent?.(event);
    if (event.name === 'user_message_saved') return;
    if (event.name === 'assistant_message_saved') {
      const value = event.value;
      const id = value && typeof value === 'object' && 'message_id' in value ? value.message_id : null;
      const localId = currentMessageIdRef.current;
      if (localId && typeof id === 'number' && Number.isSafeInteger(id) && id > 0) {
        setMessages(prev => prev.map(msg => msg.id === localId ? { ...msg, persistedMessageId: id, feedback: null } : msg));
      }
      return;
    }
    if (event.name === 'planned_execution_activity') {
      const stepIndex = plannedStateRef.current.currentStepIndex;
      const receivedAt = Date.now();
      setLiveActivity(previous => applyPlannedExecutionActivity(stepIndex, previous, event.value, receivedAt));
      return;
    }
    if (event.name === 'planned_execution_step' && event.value && typeof event.value === 'object') {
      plannedStateRef.current = applyPlannedExecutionStep(
        plannedStateRef.current,
        event.value as Record<string, unknown>,
      );
      const steps = plannedStateRef.current.steps;
      const currentStepIndex = plannedStateRef.current.currentStepIndex;
      setLiveActivity(previous => previous?.stepIndex === currentStepIndex ? previous : undefined);
      const messageId = currentMessageIdRef.current;
      setMessages((prev) => prev.map((message) => (
        message.id === messageId
          ? { ...message, metadata: { ...message.metadata, plannedSteps: steps } }
          : message
      )));
      return;
    }
    if (event.name === 'conversation_steer') {
      handleAGUIEvent.appendSteer(event.value);
      return;
    }
    if (event.name === 'assistant_text_retract') {
      handleAGUIEvent.retractLiveText();
      return;
    }
    if (event.name === 'llm_context_usage') {
      const usage = parseLlmContextUsage(event.value);
      if (usage) {
        setContextUsage(usage);
      }
      return;
    }
    if (isChatContentEvent(event.name)) {
      if (isBlockingHitlEvent(event)) setHitlEvent(event);
      if (event.name === 'approval_result') setHitlEvent(null);
      let messageId = currentMessageIdRef.current;
      if (!messageId) {
        messageId = generateId();
        currentMessageIdRef.current = messageId;
        addMessage({ id: messageId, type: 'text', content: '', sender: 'bot', timestamp: Date.now() });
      }
      setMessages(prev => prev.map(message => message.id === messageId
        ? { ...message, metadata: { ...message.metadata, ...applyChatContentEvent(message.metadata || {}, event.name, event.value, Date.now()) } }
        : message));
      return;
    }
    // 进度/元数据类事件（规划步骤、步骤进度、引用等）不降级成聊天气泡
    if (isSilentCustomEvent(event.name)) {
      return;
    }
    const degraded = formatDegradedCustomEvent(event);
    if (!degraded.trim()) {
      return;
    }
    addMessage({
      id: generateId(),
      type: 'text',
      content: degraded,
      sender: 'bot',
      timestamp: Date.now(),
    });
  };

  const updateUploadedImages = useCallback((action: PendingImageAction) => {
    const next = pendingImagesReducer(uploadedImagesRef.current, action);
    uploadedImagesRef.current = next;
    setUploadedImages(next);
  }, []);

  const reportImageError = useCallback((error: Error) => {
    setImageSelectionError(error.message);
    onError?.(error);
  }, [onError]);

  const reportImageBudgetViolation = useCallback((violation: ImageBudgetViolation) => {
    if (violation.reason === 'count') {
      reportImageError(
        new Error(t('image.limitPerMessage', '每条消息最多选择 {count} 张图片，本批次未添加。', { count: violation.limit }))
      );
      return;
    }
    if (violation.reason === 'bytes') {
      const limitMB = violation.limit / (1024 * 1024);
      reportImageError(
        new Error(t('image.totalSizeLimit', '每条消息的图片总大小不能超过 {count}MB，本批次未添加。', { count: limitMB }))
      );
      return;
    }
    const limitMP = Math.round((violation.limit / 1_000_000) * 10) / 10;
    const scope =
      violation.reason === 'image-pixels'
        ? t('image.pixelsScopeSingle', '单张图片')
        : t('image.pixelsScopeTotal', '每条消息的图片总计');
    reportImageError(
      new Error(t('image.pixelsLimit', '{scope}不能超过 {count} 百万像素，本批次未添加。', { scope, count: limitMP }))
    );
  }, [reportImageError, t]);

  const queueImageFiles = useCallback((files: readonly File[]) => {
    if (files.length === 0) return;

    const pendingFiles = Array.from(pendingImageBatchesRef.current.values()).flatMap(({ files }) => files);
    const accountedImages = [...uploadedImagesRef.current, ...pendingFiles];
    const validation = validateImageBatch(accountedImages, files, imageBudget);
    if (validation.ok === false) {
      reportImageBudgetViolation(validation);
      return;
    }

    const batchToken = Symbol('pending-image-batch');
    const controller = new AbortController();
    pendingImageBatchesRef.current.set(batchToken, { controller, files });
    const generation = imageSelectionGenerationRef.current;
    imageBatchQueueRef.current = imageBatchQueueRef.current.then(async () => {
      try {
        if (generation !== imageSelectionGenerationRef.current) return;

        const inspectedFiles = await inspectImageBatch(
          files,
          imageBudget.imageReadConcurrency,
          controller.signal,
        );
        const pixelValidation = validateImagePixelBudget(
          uploadedImagesRef.current,
          inspectedFiles,
          imageBudget,
        );
        if (pixelValidation.ok === false) {
          reportImageBudgetViolation(pixelValidation);
          return;
        }

        const images = (await readImageBatch(
          inspectedFiles,
          imageBudget.imageReadConcurrency,
          readFileAsDataUrl,
          controller.signal,
        )).map((image) => ({
          ...image,
          previewable: image.previewable || imageBudget.allowUnknownImagePreview,
        }));
        if (generation !== imageSelectionGenerationRef.current) return;

        const latestValidation = validateImageBatch(uploadedImagesRef.current, files, imageBudget);
        if (latestValidation.ok === false) {
          reportImageBudgetViolation(latestValidation);
          return;
        }
        setImageSelectionError(null);
        selectedFilesRef.current.push(...files);
        updateUploadedImages({ images, type: 'append' });
      } catch (error) {
        if (generation !== imageSelectionGenerationRef.current) return;
        reportImageError(toError(error));
      } finally {
        pendingImageBatchesRef.current.delete(batchToken);
      }
    });
  }, [imageBudget, reportImageBudgetViolation, reportImageError, updateUploadedImages]);

  const uploadDocumentFiles = useCallback(async (files: readonly File[]) => {
    if (!sseUrl) {
      reportImageError(new Error(t('file.uploadUnavailable', '当前对话不能上传文件')));
      return;
    }
    const headers = chatAuthHeaders(requestHeaders, apiKey);
    for (const file of files) {
      const localKey = `${file.name}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      setDocumentChips((current) => [...current, {
        localKey,
        id: 0,
        name: file.name,
        mime: file.type || 'application/octet-stream',
        size: file.size,
        status: 'pending',
      }].slice(0, 5));
      try {
        const uploaded = await uploadChatFile(file, sseUrl, headers);
        setDocumentChips((current) => current.map((item) => (
          item.localKey === localKey ? { ...uploaded, localKey } : item
        )));
      } catch (error) {
        setDocumentChips((current) => current.map((item) => (
          item.localKey === localKey ? { ...item, status: 'failed' } : item
        )));
        reportImageError(toError(error));
      }
    }
  }, [apiKey, reportImageError, requestHeaders, sseUrl, t]);

  useEffect(() => {
    const pendingIds = new Set<number>();
    documentChips.forEach((item) => {
      if (item.status === 'pending' && item.id) {
        pendingIds.add(item.id);
      }
    });
    pendingAttachmentIdsRef.current = pendingIds;
  }, [documentChips]);

  useEffect(() => {
    if (!sseUrl) {
      return undefined;
    }
    const headers = chatAuthHeaders(requestHeaders, apiKey);
    const pollIntervalMs = 1500;
    const maxConsecutiveFailures = 12;
    const markAttachmentFailed = (attachmentId: number, reason: string) => {
      pendingAttachmentIdsRef.current.delete(attachmentId);
      attachmentPollMetaRef.current.delete(attachmentId);
      setDocumentChips((current) => current.map((chip) => (
        chip.id === attachmentId
          ? { ...chip, status: 'failed', failure_reason: reason }
          : chip
      )));
    };
    const timer = globalThis.setInterval(() => {
      const pendingIds = [...pendingAttachmentIdsRef.current];
      if (!pendingIds.length) {
        return;
      }
      pendingIds.forEach((attachmentId) => {
        const meta = attachmentPollMetaRef.current.get(attachmentId) ?? { failures: 0 };
        if (!attachmentPollMetaRef.current.has(attachmentId)) {
          attachmentPollMetaRef.current.set(attachmentId, meta);
        }
        fetchChatAttachmentStatus(attachmentId, sseUrl, headers)
          .then((next) => {
            meta.failures = 0;
            if (next.status === 'failed') {
              markAttachmentFailed(attachmentId, next.failure_reason || t('file.failed', '解析失败'));
              return;
            }
            if (next.status !== 'pending') {
              pendingAttachmentIdsRef.current.delete(attachmentId);
              attachmentPollMetaRef.current.delete(attachmentId);
            }
            setDocumentChips((current) => current.map((chip) => (
              chip.id === attachmentId
                ? { ...chip, status: next.status, failure_reason: next.failure_reason }
                : chip
            )));
          })
          .catch(() => {
            meta.failures += 1;
            if (meta.failures >= maxConsecutiveFailures) {
              markAttachmentFailed(attachmentId, t('file.statusUnavailable', '无法获取解析状态，请稍后重试'));
            }
          });
      });
    }, pollIntervalMs);
    return () => globalThis.clearInterval(timer);
  }, [apiKey, requestHeaders, sseUrl, t]);

  // Handle image upload
  const handleImageUpload = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (!files || files.length === 0) return;

    const imageFiles: File[] = [];
    const documentFiles: File[] = [];

    for (let i = 0; i < files.length; i++) {
      const file = files[i];
      if (!file.type.startsWith('image/')) {
        if (isAllowedChatFile(file)) {
          documentFiles.push(file);
        }
        continue;
      }
      if (file.size > MAX_IMAGE_SIZE) {
        const limitMB = MAX_IMAGE_SIZE / (1024 * 1024);
        reportImageError(
          new Error(t('image.fileTooLarge', '图片"{name}"超过 {count}MB 大小限制，已跳过。', { name: file.name, count: limitMB }))
        );
        continue;
      }

      imageFiles.push(file);
    }
    if (documentFiles.length > 0) {
      void uploadDocumentFiles(documentFiles);
    }
    queueImageFiles(imageFiles);

    // Reset input
    e.target.value = '';
  }, [queueImageFiles, reportImageError, t, uploadDocumentFiles]);

  // Remove uploaded image
  const handleRemoveImage = useCallback((index: number) => {
    selectedFilesRef.current.splice(index, 1);
    updateUploadedImages({ index, type: 'remove' });
  }, [updateUploadedImages]);

  // Handle paste event for images
  const handlePaste = useCallback((e: React.ClipboardEvent) => {
    const items = e.clipboardData?.items;
    if (!items) return;

    const imageFiles: File[] = [];
    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      if (item.type.startsWith('image/')) {
        const file = item.getAsFile();
        if (file) {
          if (file.size > MAX_IMAGE_SIZE) {
            const limitMB = MAX_IMAGE_SIZE / (1024 * 1024);
            reportImageError(
              new Error(t('image.pastedTooLarge', '粘贴的图片超过 {count}MB 大小限制，已跳过。', { count: limitMB }))
            );
            continue;
          }
          imageFiles.push(file);
        }
      }
    }

    if (imageFiles.length > 0) {
      e.preventDefault(); // 阻止默认粘贴行为
      queueImageFiles(imageFiles);
    }
  }, [queueImageFiles, reportImageError, t]);

  const endpoint = platform?.conversationRunsUrl && runChannelId && sessionId ? {
    entry: 'platform' as const,
    url: platform.conversationRunsUrl,
    targetId: Number(runChannelId),
    sessionId,
    headers: chatAuthHeaders(requestHeaders, apiKey),
    credentials,
  } : undefined;
  const runEnabled = Boolean(endpoint);
  const run = useConversationRun({
    endpoint,
    unavailable: t('chat.connectionError', '连接中断，正在重新连接'),
    hasAnswer: item => Boolean(item.assistant_message_id && initialMessages?.some(message =>
      message.sender === 'bot' && message.id === String(item.assistant_message_id))),
    onStart(item) {
      handleAGUIEvent.flushPendingText();
      currentRunRef.current = item.id;
      streamingContentRef.current = '';
      currentMessageIdRef.current = null;
      plannedStateRef.current = createPlannedExecutionState();
      setLiveActivity(undefined);
      setHitlEvent(null);
      setTurn({ startedAt: item.created_at, submittedConfirmation: false });
      setIsLoading(true);
      if (!item.user_message_id || !initialMessages?.some(message => message.id === String(item.user_message_id))) {
        addMessage({
          id: item.client_id, type: 'text', sender: 'user', timestamp: item.created_at, content: item.message,
          metadata: { attachments: item.attachments },
        });
      }
    },
    onEvent(data, isReplay) {
      restoring.current = isReplay;
      try {
        const result = aguiHandlerRef.current?.processSSEData(data);
        if (result?.type === 'legacy-message') handleLegacyMessage(result.message);
        if (result?.type === 'custom-event') applyCustomEvent(result.event);
      } finally {
        restoring.current = false;
      }
    },
    onEnd(item) {
      handleAGUIEvent.flushPendingText();
      currentRunRef.current = undefined;
      const id = currentMessageIdRef.current;
      if (id) {
        setMessages(current => current.map(message => message.id === id ? {
          ...message,
          persistedMessageId: item.assistant_message_id ?? message.persistedMessageId,
          metadata: { ...message.metadata, runId: item.id },
        } : message));
      }
      setIsLoading(false);
      setIsThinking(false);
      if (item.status !== 'waiting') setHitlEvent(null);
      if (stateMachineRef.current?.isState('chatting')) stateMachineRef.current.transition('connected');
    },
  });
  const { submit: submitRun, ready: runReady, fork } = run;
  const sending = useRef(false);
  const [preparing, setPreparing] = useState(false);

  const lastMessage = messages[messages.length - 1];
  const pendingChoice = lastMessage?.sender === 'bot' && (!runEnabled || run.waiting)
    ? pendingUserChoice((lastMessage.metadata as ChatContentState | undefined)?.userChoiceRequests)
    : undefined;
  const canAnswerChoice = Boolean(sseUrl && !historyLoading && !isLoading &&
    !documentChips.some(item => item.status && item.status !== 'ready'));
  const activeChoiceId = canAnswerChoice ? pendingChoice?.choice_id ?? null : null;
  const visibleActivity = isLoading && !historyLoading && !hitlEvent && !pendingChoice ? liveActivity : undefined;
  const isAnalyzingToolResult = !historyLoading && !hitlEvent && !pendingChoice && !visibleActivity &&
    shouldShowAnalyzingIndicator(isLoading, isThinking, messages);
  const statusMessage = lastMessage?.sender === 'bot' && (!isLoading || turn?.previousMessageId !== lastMessage.id)
    ? lastMessage : undefined;
  const statusContent: ChatContentState | undefined = statusMessage?.metadata;
  const turnContent = turn && statusMessage?.id !== turn.previousMessageId ? statusContent : undefined;
  const plannedSteps = statusMessage?.metadata?.plannedSteps;
  const statusTools = statusMessage ? getContentChunks(statusMessage).flatMap(chunk => (
    chunk.type === 'toolCalls' ? chunk.toolCalls : []
  )) : [];
  const runningTool = statusTools.filter(tool => tool.status === 'running').pop();
  const awaitingChoice = statusMessage ? pendingChoice : undefined;
  const awaitingApproval = hitlEvent?.name === 'approval_request'
    && statusContent?.approvalRequests?.some(request => request.status === 'pending');
  const awaitingToolResponse = runEnabled && statusMessage && statusTools.length > 0 &&
    !runningTool && !splitMessageContent(statusMessage, true).answerChunks.length;
  const turnStatus = historyLoading ? null : deriveChatTurnStatus({
    active: isLoading,
    waitingForTarget: awaitingChoice?.purpose === 'job_target',
    waitingForConfirmation: Boolean(awaitingChoice || awaitingApproval),
    submittedConfirmation: turn?.submittedConfirmation,
    startedAt: turn?.startedAt,
    plannedExecutionStatus: statusContent?.plannedExecutionStatus,
    plannedExecutionActivity: visibleActivity,
    currentTool: runningTool?.name,
    isThinking,
    isAnalyzingResult: Boolean(awaitingToolResponse || (statusMessage && isAnalyzingToolResult)),
    jobSubmitted: turnContent?.jobSubmitted,
    jobOutputs: turnContent?.jobOutputs,
    jobOutcome: turnContent?.jobTaskOutcome,
  });
  const showInlineStatus = runEnabled && isInlineTurnStatus(turnStatus);
  const footerStatus = showInlineStatus ? null : turnStatus;
  const hasProcess = statusMessage && Boolean(
    statusTools.some(tool => tool.name !== 'generate_attachment_file') || (Array.isArray(plannedSteps) && plannedSteps.length)
    || statusMessage.metadata?.thinking || statusContent?.agentStepProgress?.length || statusContent?.browserStepsHistory
    || statusContent?.plannedExecutionStatus || statusContent?.jobOutputs?.length || statusContent?.jobFollowupFailures?.length
    || visibleActivity || isAnalyzingToolResult,
  );

  const viewMessageDetail = (messageId: string, detail: 'plan' | 'confirmation') => {
    const scroller = messagesScrollerRef.current;
    if (!scroller) return;
    const message = Array.from(scroller.querySelectorAll<HTMLElement>('[data-chat-message-id]'))
      .find(element => element.dataset.chatMessageId === messageId);
    const focusTarget = message?.querySelector<HTMLElement>(detail === 'plan'
      ? '[data-execution-plan-toggle]'
      : '[data-chat-confirmation]');
    if (!focusTarget) return;
    if (detail === 'plan') setRevealedPlan(previous => ({ messageId, request: (previous?.request ?? 0) + 1 }));
    scroller.scrollTop += focusTarget.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 12;
    focusTarget.focus({ preventScroll: true });
  };

  // Send message. 第二个参数要么是待分发文件 id，要么是选择卡点击。
  const handleSendMessage = useCallback(async (
    value: string,
    extra?: number[] | { choiceId?: string; optionKey?: string; selectedKeys?: string[]; replayMessage?: Message; editMessageId?: string },
    instructionId?: string,
  ) => {
    const distributeFileIds = Array.isArray(extra) ? extra : [];
    const choice = !extra || Array.isArray(extra) ? undefined : extra;
    const replay = choice?.replayMessage;
    const editMessageId = choice?.editMessageId;
    if (editMessageId && (!runEnabled || !onForkSession)) return false;
    const replayAttachments = (replay?.metadata?.attachments || []) as StoredChatAttachment[];
    const replayImages = replay && Array.isArray(replay.content) ? replay.content.filter(part => part.type === 'image_url').map(part => part.image_url).filter((url): url is string => typeof url === 'string' && url.startsWith('data:image/')) : [];
    const preserveDraft = Boolean(editMessageId || replay || instructionId || (runEnabled && (choice?.choiceId || distributeFileIds.length)));
    const activeDocuments = preserveDraft ? replayAttachments : documentChips;
    const activeImages = preserveDraft ? [] : uploadedImages;
    const hasDraft = Boolean(replayImages.length || value.trim() || activeImages.length || activeDocuments.length || distributeFileIds.length);
    if (!hasDraft || historyLoading || (runEnabled ? !runReady || sending.current : isLoading)) return false;
    if (choice?.choiceId && choice.choiceId !== pendingChoice?.choice_id) return false;
    if (!distributeFileIds.length && activeDocuments.some((item) => item.status && item.status !== 'ready')) return false;
    if (!runEnabled) {
      plannedStateRef.current = createPlannedExecutionState();
      setLiveActivity(undefined);
    }

    // Build message content
    let messageContent: string | MessageContent[];
    let messageType: MessageType = 'text';

    if (activeImages.length > 0) {
      // Multimodal message with images and text
      messageContent = [
        ...activeImages.map(({ dataUrl }) => ({ type: 'image_url' as const, image_url: dataUrl })),
        ...(value.trim() ? [{ type: 'message' as const, message: value.trim() }] : []),
      ];
      messageType = 'multimodal';
    } else {
      // Text only message
      messageContent = value.trim();
      messageType = 'text';
    }

    const userMsg: Message = {
      id: generateId(),
      type: messageType,
      content: messageContent,
      sender: 'user',
      timestamp: Date.now(),
      ...(activeImages.some(({ previewable }) => !previewable)
        ? {
            metadata: {
              unpreviewedImageIndexes: activeImages.flatMap(({ previewable }, index) =>
                previewable ? [] : [index],
              ),
            },
          }
        : {}),
    };

    const answeringChoice = sseUrl && !editMessageId && !replay && !instructionId ? pendingChoice : undefined;
    const draftFiles = preserveDraft ? [] : selectedFilesRef.current.slice();
    if (runEnabled) {
      sending.current = true;
      setPreparing(true);
    } else {
      setTurn({
        startedAt: userMsg.timestamp,
        previousMessageId: lastMessage?.id,
        submittedConfirmation: answeringChoice?.purpose === 'job_confirmation' && answeringChoice.options.some(option => (
          !option.disabled && option.label.startsWith('确认')
          && (choice?.optionKey ? option.key === choice.optionKey : option.label === value.trim())
        )),
      });
      if (!answeringChoice) addMessage(userMsg);
      if (!replay) setInputValue('');
      setHitlEvent(null);
      if (!replay) cancelPendingImageBatches();
      if (!replay) selectedFilesRef.current = [];
      setImageSelectionError(null);
      if (!replay) updateUploadedImages({ type: 'clear' });
      setIsLoading(true);
    }

    try {
      if (!runEnabled) stateMachineRef.current?.transitionToChatting();

      if (sseUrl) {
        // Get current session data
        const currentSession = sessionManagerRef.current?.getSession();
        let pageContext: unknown = null;
        if (collectContext) {
          try {
            pageContext = await collectContext({ message: value.trim() });
          } catch (error) {
            if (runEnabled) throw new Error(t('chat.pageContextFailed', '未能获取页面信息，请重新发送'));
            console.warn('page context collect failed', error);
          }
        }

        const uploadHeaders = chatAuthHeaders(requestHeaders, apiKey);
        const uploadedAttachments: StoredChatAttachment[] = [];
        for (const [index, url] of replayImages.entries()) {
          const blob = await (await fetch(url)).blob();
          draftFiles.push(new File([blob], `image-${index + 1}.${blob.type.split('/')[1] || 'png'}`, { type: blob.type }));
        }
        for (const file of draftFiles) {
          uploadedAttachments.push(await uploadChatFile(file, sseUrl, uploadHeaders));
        }
        if (uploadedAttachments.some((item) => item.status !== 'ready') || activeDocuments.some((item) => item.status && item.status !== 'ready')) {
          reportImageError(new Error(t('file.notReady', '文件解析中，请稍后再发送')));
          if (!runEnabled) setIsLoading(false);
          return false;
        }
        const readyAttachments = [...activeDocuments, ...uploadedAttachments].filter((item) => !item.status || item.status === 'ready');
        const requestBody: Record<string, unknown> = {
          message: value.trim(),
          attachment_ids: readyAttachments.map((item) => item.id),
          ...(distributeFileIds.length ? { distribute_file_ids: distributeFileIds } : {}),
          sessionId: currentSession?.sessionId,
          ...customData,
          ...(pageContext ? { page_context: pageContext } : {}),
        };
        delete requestBody.reply_to_choice_id;
        delete requestBody.choice_options;
        if (choice?.choiceId) {
          requestBody.choice_id = choice.choiceId;
          requestBody.choice_option = choice.optionKey || '';
          if (choice.selectedKeys?.length) requestBody.choice_options = choice.selectedKeys;
        } else {
          delete requestBody.choice_id;
          delete requestBody.choice_option;
          requestBody.reply_to_choice_id = answeringChoice?.choice_id || '';
        }
        if (runEnabled) {
          if (editMessageId && onForkSession) {
            // The server carries over the source attachments into the new session.
            delete requestBody.attachment_ids;
            delete requestBody.session_id;
            delete requestBody.sessionId;
            delete requestBody.reply_to_choice_id;
            const branch = await fork(editMessageId, 'user', requestBody);
            if (!branch) return false;
            setEditingId(undefined);
            onForkSession(branch.session_id);
            return true;
          }
          const accepted = await submitRun(requestBody, instructionId);
          if (!accepted) return false;
          if (!preserveDraft) {
            setInputValue(current => current.trim() === value.trim() ? '' : current);
            setDocumentChips(current => current.filter(item => !activeDocuments.includes(item)));
            for (let index = selectedFilesRef.current.length - 1; index >= 0; index--) {
              if (draftFiles.includes(selectedFilesRef.current[index])) handleRemoveImage(index);
            }
          }
          if (answeringChoice) {
            const selected = choice?.selectedKeys || (choice?.optionKey ? [choice.optionKey] : []);
            setMessages(prev => prev.map(item => {
              if (item.id !== lastMessage.id) return item;
              const cards = (item.metadata as ChatContentState | undefined)?.userChoiceRequests;
              const updated = cards?.map(card => card.choice_id === answeringChoice.choice_id
                ? { ...card, status: 'submitted', selected } : card);
              return { ...item, metadata: { ...item.metadata, userChoiceRequests: updated } };
            }));
            setHitlEvent(null);
          }
          return true;
        }
        const streamLifecycle = streamLifecycleRef.current;
        const stream = streamLifecycle?.begin();
        if (!streamLifecycle || !stream) {
          setIsLoading(false);
          return false;
        }

        if (!replay) setDocumentChips([]);
        setMessages(prev => prev.map(item => item.id === userMsg.id ? { ...item, content: value.trim(), metadata: { ...item.metadata, attachments: attachmentMetadata(readyAttachments) } } : item));
        const stored = sessionManagerRef.current?.getSession()?.messages.find((item) => item.id === userMsg.id);
        if (stored) {
          stored.content = value.trim();
          stored.metadata = {
            ...(stored.metadata || {}),
            attachments: attachmentMetadata(readyAttachments),
          };
          sessionManagerRef.current?.saveSession();
        }

        const headers: Record<string, string> = {
          'Content-Type': 'application/json',
          ...chatAuthHeaders(requestHeaders, apiKey),
        };
        
        const decoder = new TextDecoder();
        const sseParser = new SSEStreamParser();
        let streamTerminal = false;
        let answerSent = false;
        await runOwnedStream({
          lifecycle: streamLifecycle,
          stream,
          request: (signal) => fetch(sseUrl, {
            method: 'POST',
            headers,
            credentials: credentials ?? 'same-origin',
            body: JSON.stringify(requestBody),
            ...(signal ? { signal } : {}),
          }),
          onAccepted: () => {
            if (onAnswerFeedback) currentMessageIdRef.current = null;
            if (!answeringChoice) return;
            answerSent = true;
            const selected = choice?.selectedKeys || (choice?.optionKey ? [choice.optionKey] : []);
            if (selected.length) {
              setMessages(prev => prev.map(item => {
                if (item.id !== lastMessage.id) return item;
                const cards = (item.metadata as ChatContentState | undefined)?.userChoiceRequests;
                const updated = cards?.map(card => card.choice_id === answeringChoice.choice_id
                  ? { ...card, status: 'submitted', selected } : card);
                return { ...item, metadata: { ...item.metadata, userChoiceRequests: updated } };
              }));
            }
            addMessage({ ...userMsg, metadata: { ...userMsg.metadata, attachments: attachmentMetadata(readyAttachments) } });
          },
          onChunk: (chunk) => {
            const text = decoder.decode(chunk, { stream: true });
            for (const data of sseParser.push(text)) {
              if (data === '[DONE]') { streamTerminal = true; continue; }
              if (typeof data !== 'object' || data === null) {
                continue;
              }

              const event = data as Record<string, unknown>;
              if (event.type === 'RUN_FINISHED' || event.type === 'RUN_ERROR' || event.type === 'ERROR' || (Array.isArray(event.choices) && event.choices.some(choice => choice.finish_reason))) streamTerminal = true;
              // Process through AG-UI handler; fall back to legacy messages
              if (aguiHandlerRef.current) {
                const result = aguiHandlerRef.current.processSSEData(data);
                if (result.type === 'legacy-message' && result.message) {
                  streamTerminal = true;
                  handleLegacyMessage(result.message);
                } else if (result.type === 'custom-event') {
                  applyCustomEvent(result.event);
                }
              } else {
                handleLegacyMessage(data);
              }
            }
          },
          onError: (error) => {
            handleAGUIEvent.flushPendingText();
            streamTerminal = true;
            if (answeringChoice && !answerSent) {
              reportImageError(error);
              return;
            }
            handleAGUIEvent({ type: 'RUN_ERROR', message: t('chat.connectionError', '连接中断，回答可能不完整，请重试') } as AGUIEvent);
            console.error('Error reading stream:', error);
            onError?.(error);
          },
          onComplete: () => {
            if (!streamTerminal) handleAGUIEvent({ type: 'RUN_ERROR', message: t('chat.connectionError', '连接中断，回答可能不完整，请重试') } as AGUIEvent);
            handleAGUIEvent.flushPendingText();
            setIsLoading(false);
            setIsThinking(false);
            stateMachineRef.current?.transition('connected');
          },
        });
        return !answeringChoice || answerSent;
      } else {
        // Simulate response for demo
        setTimeout(() => {
          const botMsg: Message = {
            id: generateId(),
            type: 'text',
            content: `Echo: ${value}`,
            sender: 'bot',
            timestamp: Date.now(),
          };
          addMessage(botMsg);
          setIsLoading(false);
        }, 1000);
      }
      return true;
    } catch (error) {
      handleAGUIEvent.flushPendingText();
      if (isAbortError(error)) {
        return false;
      }
      if (runEnabled) {
        reportImageError(toError(error));
        return false;
      }
      console.error('Error sending message:', error);
      onError?.(toError(error));
      setIsLoading(false);
      return false;
    } finally {
      if (runEnabled) {
        sending.current = false;
        setPreparing(false);
      }
    }
  }, [
    runEnabled,
    runReady,
    submitRun,
    fork,
    onForkSession,
    handleRemoveImage,
    isLoading,
    sseUrl,
    customData,
    addMessage,
    onError,
    uploadedImages,
    handleAGUIEvent,
    updateUploadedImages,
    cancelPendingImageBatches,
    apiKey,
    credentials,
    requestHeaders,
    collectContext,
    documentChips,
    reportImageError,
    pendingChoice,
    lastMessage,
    onAnswerFeedback,
    historyLoading,
    t,
  ]);

  const forkMessage = async (id: string, message: Message) => {
    if (!onForkSession || sending.current) return;
    const user = message.sender === 'user';
    const branch = await fork(id, user ? 'user' : 'assistant');
    if (branch) onForkSession(branch.session_id, user ? {
      text: getMessageCopyText(message.content),
      attachments: branch.fork_attachments,
    } : undefined);
  };

  const stageDistributeFile = useCallback(async (file: File, distributeNow: boolean) => {
    if (!sseUrl) {
      reportImageError(new Error(t('file.uploadUnavailable', '当前对话不能上传文件')));
      return;
    }
    if (!distributeSessionId) {
      reportImageError(new Error(t('file.distributeNeedSession', '请先开始会话')));
      return;
    }
    try {
      const uploaded = await uploadJobDistributeFile(
        file,
        sseUrl,
        distributeSessionId,
        chatAuthHeaders(requestHeaders, apiKey),
      );
      setStagedDistributeFiles((current) => (
        current.some((item) => item.id === uploaded.id) ? current : [...current, uploaded]
      ));
      setStagedListVersion((version) => version + 1);
      if (distributeNow) {
        void handleSendMessage(`请分发文件 ${uploaded.name}`, [uploaded.id]);
      }
    } catch (error) {
      reportImageError(toError(error));
    }
  }, [apiKey, distributeSessionId, handleSendMessage, reportImageError, requestHeaders, sseUrl, t]);

  const handleStopStreaming = useCallback(() => {
    handleAGUIEvent.flushPendingText();
    void streamLifecycleRef.current?.cancel('user-stopped');
    setIsLoading(false);
    setIsThinking(false);
    onStreamingStop?.();
  }, [handleAGUIEvent, onStreamingStop]);

  // Clear messages
  const handleClear = useCallback(() => {
    handleAGUIEvent.cancelPendingText();
    void streamLifecycleRef.current?.cancel('session-cleared');
    setMessages([]);
    cancelPendingImageBatches();
    selectedFilesRef.current = [];
    setImageSelectionError(null);
    updateUploadedImages({ type: 'clear' });
    // Clear and reinitialize session
    sessionManagerRef.current?.clearSession();
    sessionManagerRef.current?.initSession();
    // Reset all streaming states
    streamingContentRef.current = '';
    currentMessageIdRef.current = null;
    setIsLoading(false);
    setIsThinking(false);
    setTurn(undefined);
    setRevealedPlan(undefined);
    // Reset state machine to initial state
    stateMachineRef.current?.transition('idle');
    // Close the confirmation dialog
    setContextUsage(null);
    setShowClearConfirm(false);
  }, [cancelPendingImageBatches, handleAGUIEvent, updateUploadedImages]);

  // Use message handlers hook
  useEffect(() => { setContentLocale(locale || 'zh'); }, [locale]);
  const { handleRegenerate, handleCopy, handleDelete } = useMessageHandlers({
    messages,
    setMessages,
    sessionManagerRef,
    handleSendMessage,
  });

  const consumedKickoffRef = useRef<string | undefined>(undefined);
  useEffect(() => {
    if ((runEnabled && !runReady) || !kickoffMessage?.trim() || consumedKickoffRef.current === kickoffMessage) {
      return;
    }
    consumedKickoffRef.current = kickoffMessage;
    void handleSendMessage(kickoffMessage);
    onKickoffConsumed?.();
  }, [handleSendMessage, kickoffMessage, onKickoffConsumed, runEnabled, runReady]);

  // Toggle fullscreen
  const panelFullscreen = fullscreen ?? isFullscreen;
  const { turnFor } = run;
  const sessionFiles = useMemo(() => collectSessionAttachmentFiles(messages.map(message => {
    if (!runEnabled || message.sender !== 'bot') return message;
    const fileDelivery = turnFor(messageActionId(message))?.file_delivery;
    return fileDelivery ? { ...message, fileDelivery } : message;
  })), [messages, runEnabled, turnFor]);
  useEffect(() => {
    onSessionFilesChange?.(sessionFiles);
  }, [onSessionFilesChange, sessionFiles]);
  const toggleFullscreen = useCallback(() => {
    const next = !panelFullscreen;
    setIsFullscreen(next);
    onFullscreenChange?.(next);
  }, [onFullscreenChange, panelFullscreen]);

  const handleApprovalDecision = (id: string, status: 'approved' | 'rejected') => {
    setMessages(prev => prev.map(item => {
      const cards = (item.metadata as ChatContentState | undefined)?.approvalRequests;
      if (!cards?.some(request => request.tool_call_id === id)) return item;
      return { ...item, metadata: { ...item.metadata, approvalRequests: cards.map(request => request.tool_call_id === id ? { ...request, status } : request) } };
    }));
    setHitlEvent(null);
  };
  const contentRequest = useCallback(async <T,>(path: string, body?: unknown): Promise<T> => {
    const endpoints = chatAttachmentEndpoints(sseUrl || '');
    const prefix = endpoints?.upload.replace(/\/skill_channel\/chat_attachment\/upload\/$/, '');
    if (!prefix) throw new Error(t('file.uploadUnavailable', '当前对话不能执行此操作'));
    const response = await fetch(`${prefix}${path.replace(/^\/opspilot/, '')}`, {
      method: body === undefined ? 'GET' : 'POST', credentials: credentials ?? 'include',
      headers: { ...chatAuthHeaders(requestHeaders, apiKey), 'Content-Type': 'application/json' },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    const result = await response.json();
    if (!response.ok || result.result === false) throw new Error(result.message || `HTTP ${response.status}`);
    return (result.data ?? result) as T;
  }, [sseUrl, credentials, requestHeaders, apiKey, t]);
  const composerActions = (
    jobMgmtEnabled || showClearButton ? (
      <>
        {jobMgmtEnabled ? (
          <>
            <button
              type="button"
              aria-label={t('file.distribute', '分发文件')}
              title={t('file.distribute', '分发文件')}
              disabled={runEnabled ? preparing || run.busy || !run.ready : isLoading}
              onClick={() => distributeInputRef.current?.click()}
              className="flex h-7 w-7 items-center justify-center rounded disabled:opacity-40"
              style={{ color: WC.muted }}
            >
              <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M22 2L11 13" />
                <path d="M22 2L15 22l-4-9-9-4 20-7z" />
              </svg>
            </button>
            <input
              ref={distributeInputRef}
              type="file"
              style={{ display: 'none' }}
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = '';
                if (file) {
                  setPendingDistributeFile(file);
                }
              }}
            />
          </>
        ) : null}
        {showClearButton ? (
          <button
            type="button"
            onClick={() => setShowClearConfirm(true)}
            className="flex h-7 w-7 items-center justify-center rounded"
            style={{ color: WC.muted }}
            title={t('chat.clearConversation', '清除对话')}
          >
            <svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M3 6h18M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2M10 11v6M14 11v6"/>
            </svg>
          </button>
        ) : null}
      </>
    ) : undefined
  );
  const uploadAction = (
    <label
      title={t('file.upload', '上传文件')}
      aria-label={t('file.upload', '上传文件')}
      style={{
        display: 'flex',
        width: 28,
        height: 28,
        alignItems: 'center',
        justifyContent: 'center',
        margin: 0,
        cursor: 'pointer',
        color: WC.muted,
        lineHeight: 0,
      }}
    >
      <input
        type="file"
        accept=".pdf,.docx,.pptx,.xlsx,.csv,.txt,.md,.jpg,.jpeg,.png,.gif,.webp"
        multiple
        onChange={handleImageUpload}
        style={{ display: 'none' }}
      />
      <svg
        xmlns="http://www.w3.org/2000/svg"
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        style={{ display: 'block' }}
        aria-hidden="true"
      >
        <path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48" />
      </svg>
    </label>
  );
  return (
    <ChatContentProvider value={{ locale, post: contentRequest,
      submitApproval: async body => {
        const url = platform?.approvalUrl;
        if (!url) throw new Error('Approval endpoint unavailable');
        const response = await fetch(url, { method: 'POST', credentials: credentials ?? 'include', headers: { ...chatAuthHeaders(requestHeaders, apiKey), 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const result = await response.json();
        if (result.result === false) throw new Error(result.message || 'Approval failed');
      },
      loadCitation: citation => loadWikiCitation(citation, contentRequest),
    }}>
    <div 
      className={`${runEnabled ? 'bk-conversation' : ''} flex min-h-0 flex-1 flex-col overflow-hidden ${
        showHeader ? 'rounded-lg' : ''
      } ${
        panelFullscreen && !onFullscreenChange
          ? 'fixed inset-0 z-50 h-full'
          : 'h-full'
      }`}
      style={runEnabled ? undefined : { background: WC.stage }}
      ref={ref}
    >
      {showHeader && (
      <div className="flex-shrink-0">
        <div
          className="flex items-center justify-between px-4 py-3"
          style={{
            background: WC.headerBg,
            color: WC.headerInk,
            borderBottom: `1px solid ${WC.botBorder}`,
          }}
        >
        <div>
          <div className="text-[13px] font-medium tracking-wide">{title}</div>
          <div className="mt-0.5 text-xs" style={{ color: WC.muted }}>{subtitle || t('chat.floatingSubtitle', '随时为你提供帮助')}</div>
        </div>
        <div className="flex items-center gap-1">
          {showFullscreenButton && (
            <button
              onClick={toggleFullscreen}
              className="flex h-8 w-8 items-center justify-center rounded-md hover:bg-[var(--color-fill-2,#f4f5f8)]"
              style={{ color: WC.muted }}
              title={panelFullscreen ? t('chat.exitFullscreen', '退出全屏') : t('chat.fullscreen', '全屏')}
            >
              {panelFullscreen ? (
                <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M8 3v3a2 2 0 0 1-2 2H3m18 0h-3a2 2 0 0 1-2-2V3m0 18v-3a2 2 0 0 1 2-2h3M3 16h3a2 2 0 0 1 2 2v3"/>
                </svg>
              ) : (
                <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3m0 18h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3"/>
                </svg>
              )}
            </button>
          )}
          <button
            onClick={onClose}
            className="flex h-8 w-8 items-center justify-center rounded-md hover:bg-[var(--color-fill-2,#f4f5f8)]"
            style={{ color: WC.muted }}
            title={t('chat.closeConversation', '关闭对话')}
          >
            ✕
          </button>
        </div>
        </div>
      </div>
      )}

      <div className="flex min-h-0 flex-1">
        <div className="relative flex min-h-0 min-w-0 flex-1 flex-col">
      {/* Messages Area */}
      <div
        ref={messagesScrollerRef}
        className={`flex min-h-0 flex-1 basis-0 flex-col overflow-y-auto ${wideLayout || panelFullscreen ? 'px-6 pb-2 pt-5' : 'px-4 pb-1.5 pt-4'}`}
        style={runEnabled ? undefined : { background: WC.stage }}
      >
        <div className={runEnabled ? 'bk-conversation-thread flex flex-1 flex-col' : 'flex min-h-0 w-full flex-1 flex-col gap-3'}>
        {historyLoading || (runEnabled && !run.ready && !run.error) ? (
          <ConversationSkeleton />
        ) : runEnabled && !messages.length ? (
          <ConversationEmpty guide={guide} onSelect={text => void handleSendMessage(text)} />
        ) : messages.length === 0 ? (
          <div className="flex h-full items-center justify-center">
            <p className="text-sm" style={{ color: WC.muted }}>
              {t('chat.emptyStart', '发一条消息开始对话')}
            </p>
          </div>
        ) : (() => {
          const canEdit = !isLoading && !run.active && !run.waiting && !run.queue.pending.some(item => item.state === 'queued');
          const actionsBusy = preparing || run.busy || !run.ready || !!editingId || documentChips.some(item => item.status === 'pending');
          let lastBotMessageIndex = -1;
          let lastUserMessageIndex = -1;
          messages.forEach((message, index) => {
            if (message.sender === 'bot') lastBotMessageIndex = index;
            else lastUserMessageIndex = index;
          });
          return (
            <React.Suspense fallback={null}>
              {messages.map((msg, index) => {
                const isBot = msg.sender === 'bot';
                const isLastBotMessage = isBot && index === lastBotMessageIndex;
                const isPartOfLastQA = isLastBotMessage || (!isBot && index === lastBotMessageIndex - 1);
                const actionId = messageActionId(msg);
                const source = runEnabled ? run.turnFor(actionId) : undefined;
                const current = msg.id === currentMessageIdRef.current && currentRunRef.current;
                const complete = !source || source.status === 'completed';
                const pending = current || (source && ['queued', 'running', 'stopping', 'waiting'].includes(source.status));
                const canFork = onForkSession && (source || /^\d+$/.test(actionId)) && !pending;
                const lastQuestion = messages[lastUserMessageIndex];
                const canReplay = canFork && !isBot && source?.can_replay !== false && msg.metadata?.canReplay !== false;
                const canRetry = canFork && canEdit && isLastBotMessage && source?.status === 'failed' && !source.file_delivery && source.can_replay
                  && lastQuestion && lastQuestion.metadata?.canReplay !== false && run.turnFor(lastQuestion.id)?.id === source.id;
                const inlineActions = runEnabled && !(isBot && pending) ? {
                  latest: msg === lastMessage,
                  disabled: actionsBusy,
                  onEdit: canReplay && canEdit && index === lastUserMessageIndex ? () => setEditingId(msg.id) : undefined,
                  editor: editingId === msg.id ? {
                    text: getMessageCopyText(msg.content),
                    userTextLimit: PLATFORM_MESSAGE_LIMIT,
                    onSubmit: (text: string) => handleSendMessage(text, { editMessageId: actionId }),
                    onCancel: () => setEditingId(undefined),
                  } : undefined,
                  onFork: (isBot ? canFork && complete : canReplay && index !== lastUserMessageIndex)
                    ? () => void forkMessage(actionId, msg) : undefined,
                  onRetry: canRetry ? () => void handleSendMessage(getMessageCopyText(lastQuestion.content), {
                    editMessageId: lastQuestion.id,
                  }) : undefined,
                } : undefined;
                return (
                  <MessageBubble
                    inline={runEnabled}
                    inlineActions={inlineActions}
                    fileDelivery={isBot ? source?.file_delivery : undefined}
                    onRetryFile={isBot && source?.file_delivery ? () => run.retryFile(source) : undefined}
                    receipt={runEnabled && msg.sender === 'user' ? <ConversationReceipt receipt={run.receipts.get(msg.id)} /> : null}
                    key={msg.id}
                    message={msg}
                    isStreaming={isLoading && !historyLoading && !hitlEvent && msg.id === currentMessageIdRef.current}
                    isAnalyzingToolResult={!runEnabled && isAnalyzingToolResult && msg.id === currentMessageIdRef.current}
                    executionActivity={msg.id === currentMessageIdRef.current ? visibleActivity : undefined}
                    planRevealRequest={revealedPlan?.messageId === msg.id ? revealedPlan.request : undefined}
                    onFeedback={onAnswerFeedback && complete ? handleAnswerFeedback : undefined}
                    isLastBotMessage={isPartOfLastQA}
                    fillWidth={wideLayout || panelFullscreen}
                    contentReadOnly={!hitlEvent || msg.id !== currentMessageIdRef.current || (runEnabled && !run.active && !run.waiting)}
                    onApproval={handleApprovalDecision}
                    awaitingChoice={msg === lastMessage && Boolean(pendingChoice)}
                    activeChoiceId={msg === lastMessage ? activeChoiceId : null}
                    onSendMessage={handleSendMessage}
                    {...(!runEnabled && { onRegenerate: handleRegenerate, onCopy: handleCopy, onDelete: handleDelete })}
                    showWikiMaterialWrites={Boolean(platform)}
                    loadAttachment={sseUrl ? async (id) => {
                      const endpoints = chatAttachmentEndpoints(sseUrl);
                      if (!endpoints) throw new Error('缺少附件下载地址');
                      const headers = chatAuthHeaders(requestHeaders, apiKey);
                      const response = await fetch(endpoints.download(id), { headers, credentials: 'include' });
                      if (!response.ok) throw new Error('下载失败');
                      return response.blob();
                    } : undefined}
                  />
                );
              })}
              {showInlineStatus && !runningTool && (!statusMessage?.content || awaitingToolResponse || isAnalyzingToolResult) && (
                <ChatTurnStatus state={turnStatus} inline />
              )}
              {!runEnabled && <ScrollToLatestMessage
                messagesScrollerRef={messagesScrollerRef}
                messages={messages}
                activeChoiceId={activeChoiceId}
                activity={visibleActivity}
              />}
            </React.Suspense>
          );
        })()}
        
        </div>
      </div>

      {/* Input Area */}
      <div
        className={`relative flex-shrink-0 ${runEnabled ? 'bk-conversation-footer' : ''} ${wideLayout || panelFullscreen ? 'px-5 pb-3.5 pt-1.5' : 'px-3 pb-3 pt-1'}`}
        style={runEnabled ? undefined : { background: WC.composerWash }}
      >
        {/* Image preview area */}
        {jobMgmtEnabled && stagedDistributeFiles.length > 0 ? (
          <div className="flex flex-wrap items-center gap-1.5 px-4 pb-1 pt-2" data-testid="staged-distribute-files">
            <span className="text-xs" style={{ color: WC.muted }}>{t('file.stagedDistribute', '待分发文件')}</span>
            {stagedDistributeFiles.map((file) => (
              <span
                key={file.id}
                className="max-w-[220px] truncate rounded-md border px-2 py-1 text-xs"
                style={{ borderColor: WC.botBorder, color: WC.botText }}
                title={file.name}
              >
                {file.name}
              </span>
            ))}
          </div>
        ) : null}
        {imageSelectionError && (
          <p role="alert" className="px-4 pt-2 text-xs" style={{ color: 'var(--color-fail)' }}>
            {imageSelectionError}
          </p>
        )}
        {documentChips.length > 0 && (
          <div className="flex flex-wrap gap-2 px-4 pb-1 pt-2">
            {documentChips.map((chip) => (
              <div key={chip.localKey} className="flex items-center gap-1 rounded-md border px-2 py-1 text-xs" style={{ borderColor: 'var(--color-border-1,#e8eaf0)' }}>
                <span>
                  {chip.name}
                  {chip.status === 'pending' ? ` · ${t('file.parsing', '解析中')}` : ''}
                  {chip.status === 'failed' ? ` · ${chip.failure_reason || t('file.failed', '失败')}` : ''}
                </span>
                <button
                  type="button"
                  aria-label={t('file.remove', '移除文件')}
                  onClick={() => setDocumentChips((current) => current.filter((item) => item.localKey !== chip.localKey))}
                >
                  ×
                </button>
              </div>
            ))}
          </div>
        )}
        {uploadedImages.length > 0 && (
          <div className="px-4 pt-2 pb-1 flex flex-wrap gap-2">
            {uploadedImages.map((img, index) => (
              <div key={index} className="relative group">
                {img.previewable ? (
                  <img
                    src={img.dataUrl}
                    alt={`Upload ${index + 1}`}
                    className="h-16 w-16 rounded-md border border-[var(--color-border-1,#e8eaf0)] object-cover"
                  />
                ) : (
                  <div role="status" aria-label={t('image.addedPlaceholder', '{name} 已添加（安全占位，不在浏览器预览）', { name: img.name })}>
                    <p className="max-w-[10rem] rounded-md px-2 py-1 text-xs text-[var(--color-text-3,#86909c)]">
                      {t('image.addedPlaceholder', '{name} 已添加（安全占位，不在浏览器预览）', { name: img.name })}
                    </p>
                  </div>
                )}
                <button
                  onClick={() => handleRemoveImage(index)}
                  className="absolute -top-1 -right-1 flex h-4 w-4 items-center justify-center rounded-full text-xs opacity-0 transition-opacity group-hover:opacity-100"
                  style={{ background: WC.fail, color: WC.onPrimary }}
                >
                  ×
                </button>
              </div>
            ))}
          </div>
        )}
        
              {footerStatus || conversationHistoryEnabled ? (
                <div className="mb-1 flex min-h-8 items-center justify-end gap-1" data-chat-composer-status>
                  <ChatTurnStatus
                    className="flex-1"
                    state={footerStatus}
                    onViewProcess={hasProcess ? () => viewMessageDetail(statusMessage.id, 'plan') : undefined}
                    onViewConfirmation={statusMessage && (awaitingChoice || awaitingApproval)
                      ? () => viewMessageDetail(statusMessage.id, 'confirmation') : undefined}
                  />
                  {conversationHistoryEnabled ? <ContextUsageRing usage={contextUsage} compact={Boolean(footerStatus)} /> : null}
                </div>
              ) : null}
              {runEnabled ? (
                <>
                  <ConversationFollow scroller={messagesScrollerRef} revision={messages} />
                  {run.error && <div role="alert" className="pb-2 text-xs text-[var(--color-fail)]">{run.error}</div>}
                  <ConversationComposer
                    {...run.queue}
                    history={[
                      ...(initialMessages ?? []).flatMap(message =>
                        message.sender === 'user' && !run.turnFor(message.id) && message.metadata?.canReplay !== false
                          && typeof message.content === 'string' && message.content.trim() ? [message.content] : []),
                      ...run.queue.history,
                    ]}
                    value={inputValue}
                    onChange={setInputValue}
                    userTextLimit={PLATFORM_MESSAGE_LIMIT}
                    onSubmit={text => void handleSendMessage(text)}
                    onSteer={run.active && run.active.status !== 'stopping' ? async text => {
                      if (await run.steer(text)) setInputValue(current => current === inputValue ? '' : current);
                    } : undefined}
                    onResend={(id, text) => handleSendMessage(text, undefined, id)}
                    onStop={run.stop}
                    loading={Boolean(run.active)}
                    waiting={Boolean(run.waiting)}
                    disabled={!run.ready || run.busy || preparing || !!editingId || documentChips.some(item => item.status && item.status !== 'ready')}
                    placeholder={pendingChoice ? t('chat.replyToPendingChoice', '回复上面的问题...') : placeholder}
                    onPaste={handlePaste}
                    hasAttachments={Boolean(uploadedImages.length || documentChips.length)}
                    actions={<>{composerActions}{uploadAction}</>}
                  />
                </>
              ) : (
                <PillComposer
                  value={inputValue}
                  onChange={setInputValue}
                  userTextLimit={4000}
                  onSubmit={text => void handleSendMessage(text)}
                  onCancel={handleStopStreaming}
                  placeholder={placeholder}
                  loading={isLoading}
                  onPaste={handlePaste}
                  leftExtra={composerActions}
                  imageSlot={uploadAction}
                />
              )}
      </div>
        </div>
      </div>

      <DistributeAskDialog
        isOpen={pendingDistributeFile !== null}
        title={t('file.distributeAsk', '是否现在分发')}
        message={pendingDistributeFile?.name || ''}
        confirmText={t('file.distributeNow', '现在分发')}
        cancelText={t('file.distributeLater', '先暂存')}
        onConfirm={() => {
          const file = pendingDistributeFile;
          setPendingDistributeFile(null);
          if (file) {
            void stageDistributeFile(file, true);
          }
        }}
        onCancel={() => {
          const file = pendingDistributeFile;
          setPendingDistributeFile(null);
          if (file) {
            void stageDistributeFile(file, false);
          }
        }}
      />
      <ConfirmDialog
        isOpen={showClearConfirm}
        title={t('sessions.clearConfirmTitle', '你即将清除当前对话，清除后将无法恢复，是否继续清除?')}
        message={t('sessions.clearConfirmBody', '删除后，聊天记录不可恢复，对话内的文件也将被彻底删除。')}
        confirmText={t('sessions.clearConfirmAction', '清除对话')}
        cancelText={t('common.cancel', '取消')}
        onConfirm={handleClear}
        onCancel={() => setShowClearConfirm(false)}
      />
    </div>
    </ChatContentProvider>
  );
});

ChatInner.displayName = 'Chat';

const ChatWithLocale = React.forwardRef<HTMLDivElement, ChatProps>((props, ref) => (
  <WebChatLocaleProvider locale={props.locale}>
    <ChatInner {...props} ref={ref} />
  </WebChatLocaleProvider>
));
ChatWithLocale.displayName = 'Chat';

export const Chat = React.memo(ChatWithLocale);
Chat.displayName = 'Chat';

export default Chat;

function messageActionId(message: Message) {
  return typeof message.metadata?.runId === 'string' ? message.metadata.runId
    : message.persistedMessageId ? String(message.persistedMessageId) : message.id;
}
