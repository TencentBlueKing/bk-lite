import { FileDeliveryStatus, type FileDelivery, AgentStepProgress, BrowserStepProgress, ChatMarkdown, ConversationActions, ConversationEdit, ContentCards, ExecutionPlanPanel, type ContentCardsProps } from '@bk-lite/chat-content/ui';
import { jobOutputTitle } from '@bk-lite/chat-content/jobOutput';
import { stripChoicePromptFromContent } from '@bk-lite/chat-content/userChoiceOptions';
import '@bk-lite/chat-content/style.css';
import React, { useState } from 'react';
import { type Message, type AnswerFeedbackDetail, type AnswerFeedback, type MessageContent } from '@webchat/core';
import { AnswerFeedbackForm } from './AnswerFeedbackForm';
import { getMessageCopyText } from '../messageContentActions';
import { MessageActions } from './MessageActions';
import { ConfirmDialog } from './ConfirmDialog';
import { ImagePreview } from './ImagePreview';
import { getContentChunks, splitMessageContent } from '../contentChunks';
import { ToolCallGroup } from './ToolCallGroup';
import { AttachmentDownloadCards } from './AttachmentDownloadCard';
import type { PlannedExecutionActivity, PlannedExecutionStepData } from '../plannedExecution';
import { collectSessionAttachmentFiles } from '../sessionFiles';
import { stripWebchatChoiceDump, type WebchatChoiceValue } from '../choiceDisplay';
import { WikiMaterialWriteCards } from './WikiMaterialWriteCards';
import { WC } from '../chrome';
import { useTranslator } from '../useTranslator';

const userBubbleStyle: React.CSSProperties = {
  background: WC.botBubble,
  color: WC.botText,
  border: `1px solid ${WC.botBorder}`,
  borderRadius: 16,
  borderBottomRightRadius: 4,
};

function StoredAttachmentCards({
  attachments,
  loadAttachment,
}: {
  attachments: Array<Record<string, unknown>>;
  loadAttachment?: (id: number) => Promise<Blob>;
}) {
  const [urls, setUrls] = React.useState<Record<number, string>>({});
  const previews = React.useRef(new Map<number, { url?: string }>());
  React.useEffect(() => {
    const owned = previews.current;
    return () => {
      owned.forEach(({ url }) => {
        if (url) URL.revokeObjectURL(url);
      });
      owned.clear();
    };
  }, []);
  React.useEffect(() => {
    const owned = previews.current;
    const visibleIds = new Set(attachments.filter((item) => String(item.mime || '').startsWith('image/')).map((item) => Number(item.id)));
    owned.forEach(({ url }, id) => {
      if (!visibleIds.has(id)) {
        if (url) URL.revokeObjectURL(url);
        owned.delete(id);
        setUrls((current) => {
          const next = { ...current };
          delete next[id];
          return next;
        });
      }
    });
    attachments.forEach((item) => {
      const id = Number(item.id);
      const mime = String(item.mime || '');
      if (!mime.startsWith('image/') || !loadAttachment || !id || owned.has(id)) return;
      const preview: { url?: string } = {};
      owned.set(id, preview);
      loadAttachment(id)
        .then((blob) => {
          if (owned.get(id) !== preview) return;
          const url = URL.createObjectURL(blob);
          preview.url = url;
          setUrls((current) => ({ ...current, [id]: url }));
        })
        .catch(() => undefined);
    });
  }, [attachments, loadAttachment]);
  return (
    <div className="mb-1 flex flex-wrap gap-1">
      {attachments.map((item) => {
        const id = Number(item.id);
        const name = String(item.name || 'file');
        if (urls[id]) {
          return <img key={id} src={urls[id]} alt={name} className="h-16 w-16 rounded object-cover" />;
        }
        return (
          <button
            key={name + String(id)}
            type="button"
            title="点击下载"
            className="group inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[var(--color-border-1,#e8eaf0)] bg-[var(--color-bg,#fff)] px-3 py-1.5 text-xs text-[var(--color-text-1,#1e252e)] transition-all hover:border-[var(--color-primary,#155AEF)] hover:bg-[var(--color-primary-bg,#e8f3ff)] hover:text-[var(--color-primary,#155AEF)]"
            onClick={() => {
              if (!loadAttachment || !id) return;
              loadAttachment(id).then((blob) => {
                const url = URL.createObjectURL(blob);
                const link = document.createElement('a');
                link.href = url;
                link.download = name;
                link.click();
                URL.revokeObjectURL(url);
              }).catch(() => undefined);
            }}
          >
            <span>{name}</span>
            <svg
              xmlns="http://www.w3.org/2000/svg"
              width="12"
              height="12"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              className="opacity-0 transition-opacity group-hover:opacity-100"
              aria-hidden="true"
            >
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
              <polyline points="7 10 12 15 17 10" />
              <line x1="12" y1="15" x2="12" y2="3" />
            </svg>
          </button>
        );
      })}
    </div>
  );
}

interface MessageBubbleProps {
  inline?: boolean;
  fileDelivery?: FileDelivery;
  onRetryFile?: () => void;
  receipt?: React.ReactNode;
  inlineActions?: {
    latest: boolean;
    disabled: boolean;
    onEdit?: () => void;
    editor?: React.ComponentProps<typeof ConversationEdit>;
    onFork?: () => void;
    onRetry?: () => void;
  };
  isStreaming?: boolean;
  isAnalyzingToolResult?: boolean;
  executionActivity?: PlannedExecutionActivity;
  planRevealRequest?: number;
  contentReadOnly?: boolean;
  awaitingChoice?: boolean;
  activeChoiceId?: string | null;
  onApproval?: ContentCardsProps['onApproval'];
  onChoice?: ContentCardsProps['onChoice'];
  onSendMessage?: ContentCardsProps['onSendMessage'];
  message: Message;
  onFeedback?: (messageId: number, value: AnswerFeedback, detail?: AnswerFeedbackDetail) => Promise<void>;
  loadAttachment?: (id: number) => Promise<Blob>;
  isLastBotMessage?: boolean;
  fillWidth?: boolean;
  onRegenerate?: (messageId: string) => void;
  onCopy?: (content: string) => void;
  onDelete?: (messageId: string) => void;
  showWikiMaterialWrites?: boolean;
}

function AnsweredChoice({ value }: { value: WebchatChoiceValue }) {
  const options = value.options || [];
  const selected = value.selected;
  if (options.length > 8) {
    return (
      <div className="max-w-[380px] rounded-xl border border-[var(--color-border-1,#edeff3)] bg-white px-4 py-3.5">
        {value.title ? <div className="mb-2.5 text-[13px] font-semibold">{value.title}</div> : null}
        <select
          className="h-8 w-full rounded-lg px-2 text-xs"
          disabled
          value={selected || ''}
          onChange={() => undefined}
        >
          <option value="">{selected || ''}</option>
          {options.map((option) => (
            <option key={option.key} value={option.key}>{option.label || option.key}</option>
          ))}
        </select>
      </div>
    );
  }
  return (
    <div className="max-w-[380px] rounded-xl border border-[var(--color-border-1,#edeff3)] bg-white px-4 py-3.5">
      {value.title ? <div className="mb-2.5 text-[13px] font-semibold">{value.title}</div> : null}
      <div className="flex flex-col gap-1.5">
        {options.map((option) => {
          const active = option.key === selected || option.label === selected;
          return (
            <div
              key={option.key}
              className="rounded-lg px-3.5 py-2 text-[13px]"
              style={{
                border: active ? '1.5px solid var(--color-primary,#155AEF)' : '1px solid var(--color-border-1,#edeff3)',
                background: active ? 'var(--color-primary-bg,#e8f3ff)' : '#fff',
                opacity: active ? 1 : 0.55,
              }}
            >
              {option.label || option.key}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export const MessageBubble: React.FC<MessageBubbleProps> = React.memo(
  ({ message, inline, fileDelivery, onRetryFile, inlineActions, receipt, isStreaming, isAnalyzingToolResult, executionActivity, planRevealRequest, onFeedback, contentReadOnly, awaitingChoice, activeChoiceId, onApproval, onChoice, onSendMessage, isLastBotMessage, fillWidth, onRegenerate, onCopy, onDelete, loadAttachment, showWikiMaterialWrites }) => {
    const t = useTranslator();
    const isBot = message.sender === 'bot';
    const persistedId = message.persistedMessageId;
    const [detailForm, setDetailForm] = useState<'open' | 'saving' | 'failed'>();
    const [showActions, setShowActions] = useState(false);
    const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
    const [previewImage, setPreviewImage] = useState<{ src: string; alt: string } | null>(null);
    
    const { timeline, answerChunks } = splitMessageContent(message, inline);
    const editor = inlineActions?.editor;
    const saveDetail = async (detail: AnswerFeedbackDetail) => {
      if (!onFeedback || !persistedId || !message.feedback || detailForm === 'saving') return;
      setDetailForm('saving');
      try {
        await onFeedback(persistedId, message.feedback, detail);
        setDetailForm(undefined);
      } catch {
        setDetailForm('failed');
      }
    };
    const allToolCalls = getContentChunks(message).flatMap(chunk => chunk.type === 'toolCalls' ? chunk.toolCalls : []);
    // Render multimodal content (images + text)
    const renderMultimodalContent = () => {
      if (typeof message.content !== 'object' || !Array.isArray(message.content)) {
        return null;
      }

      return (
        <div className="space-y-2">
          {message.content.map((item: MessageContent, index: number) => {
            const imageUrl = item.image_url;
            const unpreviewedImageIndexes = Array.isArray(message.metadata?.unpreviewedImageIndexes)
              ? message.metadata.unpreviewedImageIndexes
              : [];
            if (item.type === 'image_url' && imageUrl) {
              if (unpreviewedImageIndexes.includes(index)) {
                return (
                  <div
                    key={`img-${index}`}
                    role="status"
                    aria-label={t('image.sentNotPreviewable', '图片已发送（格式未在浏览器解码预览）')}
                  >
                    <p className="rounded-md px-2 py-1 text-xs text-[var(--color-text-3,#86909c)]">
                      {t('image.sentNotPreviewable', '图片已发送（格式未在浏览器解码预览）')}
                    </p>
                  </div>
                );
              }
              return (
                <div key={`img-${index}`} className="max-w-xs">
                  <img 
                    src={imageUrl}
                    alt={`Image ${index + 1}`}
                    className="h-auto w-full cursor-pointer rounded-md border border-[var(--color-border-1,#e8eaf0)] hover:opacity-90"
                    onClick={() => setPreviewImage({ src: imageUrl, alt: `Image ${index + 1}` })}
                  />
                </div>
              );
            } else if (item.type === 'message' && item.message) {
              return (
                <div key={`msg-${index}`} className="min-w-0">
                  <ChatMarkdown content={item.message} />
                </div>
              );
            } else if (item.type === 'text' && item.text) {
              return (
                <div key={`text-${index}`} className="min-w-0">
                  <ChatMarkdown content={item.text} />
                </div>
              );
            }
            return null;
          })}
        </div>
      );
    };

    const { agentStepProgress, browserStepsHistory, plannedExecutionStatus, reportFileDownloads, ...contentState }: ContentCardsProps['state'] = message.metadata || {};
    const choiceValue = message.metadata?.userChoice as WebchatChoiceValue | undefined;
    const wikiWrites = Array.isArray(message.metadata?.wikiMaterialWrites)
      ? message.metadata.wikiMaterialWrites.filter((item): item is { material_id: number; phase: string; summary: string } => {
        if (!item || typeof item !== 'object') return false;
        const record = item as { material_id?: unknown; phase?: unknown; summary?: unknown };
        return typeof record.material_id === 'number' && typeof record.phase === 'string' && typeof record.summary === 'string';
      })
      : [];
    const columnClass = isBot
      ? 'min-w-0 flex-1'
      : fillWidth
        ? 'max-w-[92%]'
        : 'max-w-[78%]';

    const answerText = (source: string) => stripWebchatChoiceDump(
      stripChoicePromptFromContent(source, contentState.userChoiceRequests),
      choiceValue,
    );
    const renderBotAnswer = (source: string, key?: string) => {
      const text = answerText(source);
      if (!text.trim() || contentState.jobOutputs?.some(output => text === jobOutputTitle(output))) return null;
      return (
        <div
          key={key}
          className="w-full text-sm leading-[1.7]"
          style={{ color: WC.botText }}
        >
          <div className="min-w-0">
            <ChatMarkdown content={text} />
          </div>
        </div>
      );
    };

    const plannedSteps = Array.isArray(message.metadata?.plannedSteps)
      ? message.metadata.plannedSteps as PlannedExecutionStepData[]
      : [];
    const plannedToolIds = new Set(plannedSteps.flatMap((step) => step.toolCallIds));
    const visibleTools = allToolCalls.filter(tool => tool.name !== 'generate_attachment_file' || plannedToolIds.has(tool.id));
    const downloads = collectSessionAttachmentFiles([{ ...message, fileDelivery }]);
    const embeddedReports = !fileDelivery && reportFileDownloads?.filter(file => file.content_base64 && !file.file_url);
    const waitingForConfirmation = Boolean(awaitingChoice || (!contentReadOnly && contentState.approvalRequests?.some(request => request.status === 'pending')));
    const phase = plannedExecutionStatus?.phase;
    const planning = isStreaming && (phase === 'planning' || phase === 'replanning') ? phase : undefined;
    const hasProgress = Boolean(agentStepProgress?.length || browserStepsHistory || isAnalyzingToolResult);

    const botColumn = (
      <div className={`flex min-w-0 flex-col gap-2 ${columnClass}`}>
        <ExecutionPlanPanel
          inline={inline}
          elapsedMs={contentState.elapsedMs}
          chunks={timeline}
          steps={plannedSteps}
          tools={visibleTools}
          renderTools={(toolCalls) => <ToolCallGroup toolCalls={toolCalls} />}
          analysis={typeof message.metadata?.thinking === 'string' ? message.metadata.thinking : undefined}
          isAnalyzing={Boolean(isStreaming && message.metadata?.isThinking)}
          isStreaming={isStreaming}
          waitingForConfirmation={waitingForConfirmation}
          planning={planning}
          activity={executionActivity}
          outputs={contentState.jobOutputs}
          failures={contentState.jobFollowupFailures}
          outcome={contentState.jobTaskOutcome}
          jobSubmitted={contentState.jobSubmitted}
          revealRequest={planRevealRequest}
        >
          {hasProgress && (
            <>
              {!!agentStepProgress?.length && <AgentStepProgress steps={agentStepProgress} />}
              {browserStepsHistory && <BrowserStepProgress history={browserStepsHistory} />}
              {isAnalyzingToolResult && <div role="status">{t('chat.analyzingToolResult', '正在分析工具结果')}</div>}
            </>
          )}
        </ExecutionPlanPanel>
        {answerChunks.map((chunk, index) => renderBotAnswer(chunk, `text-${index}`))}
        <div className={waitingForConfirmation ? undefined : 'contents'} data-chat-confirmation={waitingForConfirmation || undefined} tabIndex={waitingForConfirmation ? -1 : undefined}>
          <ContentCards state={embeddedReports ? { ...contentState, reportFileDownloads: embeddedReports } : contentState} content={typeof message.content === 'string' ? message.content : ''} readOnly={contentReadOnly} activeChoiceId={activeChoiceId} onApproval={onApproval} onChoice={onChoice} onSendMessage={onSendMessage} />
        </div>
        {showWikiMaterialWrites ? <WikiMaterialWriteCards writes={wikiWrites} /> : null}
        <AttachmentDownloadCards files={downloads} />
        {fileDelivery && <FileDeliveryStatus file={fileDelivery} onRetry={onRetryFile} disabled={inlineActions?.disabled} />}
        {choiceValue?.answered ? <AnsweredChoice value={choiceValue} /> : null}
      </div>
    );

    const handleDelete = () => {
      setShowDeleteConfirm(false);
      onDelete?.(message.id);
    };

    return (
      <>
        <div
          data-chat-message-id={message.id}
          data-conversation-message={inline || undefined}
          onMouseEnter={inline ? undefined : () => setShowActions(true)}
          onMouseLeave={inline ? undefined : () => setShowActions(false)}
          className="flex flex-col"
        >
          <div className={`flex w-full items-start ${isBot ? 'justify-start' : 'flex-row-reverse justify-start'}`}>
            {isBot ? (
              botColumn
            ) : (
              <div
                className={editor ? 'flex w-full min-w-0 flex-col gap-2' : inline ? 'bk-conversation-user' : `px-3.5 py-2 text-sm leading-[1.55] ${columnClass}`}
                style={inline ? undefined : userBubbleStyle}
              >
                {Array.isArray(message.metadata?.attachments) && message.metadata.attachments.length > 0 ? (
                  <StoredAttachmentCards
                    attachments={message.metadata.attachments as Array<Record<string, unknown>>}
                    loadAttachment={loadAttachment}
                  />
                ) : null}
                {editor ? (
                  <ConversationEdit {...editor} />
                ) : message.type === 'multimodal' ? (
                  renderMultimodalContent()
                ) : (
                  <p className="whitespace-pre-wrap break-words">{message.content as string}</p>
                )}
              </div>
            )}
          </div>
          {receipt}
          {inline ? inlineActions && !editor && !isStreaming && (
            <>
              <ConversationActions
                role={isBot ? 'assistant' : 'user'}
                text={isBot ? answerChunks.map(answerText).join('') : getMessageCopyText(message.content)}
                latest={inlineActions.latest}
                disabled={inlineActions.disabled}
                feedback={message.feedback}
                onFeedback={onFeedback && persistedId ? value => onFeedback(persistedId, value) : undefined}
                onFeedbackDetail={onFeedback && persistedId ? () => setDetailForm('open') : undefined}
                onEdit={inlineActions.onEdit}
                onFork={inlineActions.onFork}
                onRetry={inlineActions.onRetry}
              />
              {detailForm && message.feedback && (
                <AnswerFeedbackForm rating={message.feedback} initial={message.feedbackDetail}
                  saving={detailForm === 'saving'} failed={detailForm === 'failed'}
                  onSave={saveDetail} onClose={() => setDetailForm(undefined)} />
              )}
            </>
          ) : <MessageActions
            messageId={message.id}
            messageContent={message.content}
            feedback={message.feedback}
            feedbackDetail={message.feedbackDetail}
            onFeedback={onFeedback && persistedId ? (value, detail) => onFeedback(persistedId, value, detail) : undefined}
            isBot={isBot}
            isLastBotMessage={isLastBotMessage}
            showActions={showActions}
            onRegenerate={onRegenerate}
            onCopy={onCopy}
            onDelete={() => setShowDeleteConfirm(true)}
          />}
        </div>
        {!inline && <ConfirmDialog
          isOpen={showDeleteConfirm}
          title={t('message.deleteConfirmTitle', '是否删除该条消息？')}
          message={t('message.deleteConfirmBody', '删除后，聊天记录不可恢复，对话内的文件也将被彻底删除。')}
          confirmText={t('message.delete', '删除')}
          cancelText={t('common.cancel', '取消')}
          onConfirm={handleDelete}
          onCancel={() => setShowDeleteConfirm(false)}
        />}
        {previewImage && (
          <ImagePreview
            src={previewImage.src}
            alt={previewImage.alt}
            onClose={() => setPreviewImage(null)}
          />
        )}
      </>
    );
  }
);

MessageBubble.displayName = 'MessageBubble';
