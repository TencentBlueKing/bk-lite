'use client';

import { App, Button, Empty, Input, Modal, Popconfirm, Tabs, Tag, Upload, type TabsProps } from 'antd';
import { showItsmError } from '@/app/itsm/components/error-feedback';
import { PaperClipOutlined, PictureOutlined, DownloadOutlined } from '@ant-design/icons';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useItsmApi } from '../api/useItsmApi';
import { MAX_ATTACHMENT_BYTES, saveDownload } from '../api/files';
import type { TicketAttachmentItem, TicketCommentItem } from '../types';
import { useTranslation } from '@/utils/i18n';

export const formatTicketTime = (value?: string, locale = 'zh') => value ? new Date(value).toLocaleString(locale.toLowerCase().startsWith('zh') ? 'zh-CN' : 'en-US', { hour12: false }) : '—';

export function TicketCollaboration({ ticketId, extraTabs = [], historyFirst = false }: { ticketId: number; extraTabs?: TabsProps['items']; historyFirst?: boolean }) {
  const { t, locale } = useTranslation();
  const api = useItsmApi();
  const { message } = App.useApp();
  const [notes, setNotes] = useState<TicketCommentItem[]>([]);
  const [files, setFiles] = useState<TicketAttachmentItem[]>([]);
  const [content, setContent] = useState('');
  const [reply, setReply] = useState<TicketCommentItem>();
  const [draftFiles, setDraftFiles] = useState<number[]>([]);
  const [uploading, setUploading] = useState(0);
  const [publishing, setPublishing] = useState(false);
  const [preview, setPreview] = useState<{ name: string; file: Blob }>();
  const [previewUrl, setPreviewUrl] = useState<string>();
  useEffect(() => {
    if (!preview) return;
    const url = URL.createObjectURL(preview.file);
    setPreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [preview]);
  const inFlight = useRef(0);
  const failed = useCallback((error: unknown) => { showItsmError(error, t('itsm.common.operationFailed'), message.error); }, [message, t]);
  const refresh = useCallback(async () => {
    const [comments, attachments] = await Promise.all([
      api.listComments(ticketId) as Promise<{ items: TicketCommentItem[] }>,
      api.listAttachments(ticketId) as Promise<{ items: TicketAttachmentItem[] }>,
    ]);
    setNotes(comments.items);
    setFiles(attachments.items);
  }, [api.listComments, api.listAttachments, ticketId]);
  useEffect(() => { if (api.ready) void refresh().catch(failed); }, [api.ready, refresh, failed]);
  const download = async (file: TicketAttachmentItem, view = false) => {
    try {
      const data = await api.downloadAttachment(ticketId, file.id);
      if (view) setPreview({ name: file.name, file: data });
      else saveDownload(data, file.name);
    } catch (error) { failed(error); }
  };
  const upload = (forComment: boolean, images = false) => (
    <Upload multiple accept={images ? 'image/png,image/jpeg,image/gif,image/webp' : undefined} showUploadList={false}
      beforeUpload={(file) => {
        if (file.size > MAX_ATTACHMENT_BYTES) { message.error(t('itsm.ticketCollaboration.attachmentSizeLimit')); return Upload.LIST_IGNORE; }
        return true;
      }}
      customRequest={async (options) => {
        inFlight.current += 1;
        setUploading(inFlight.current);
        try {
          const file = options.file as File;
          const { receipt } = await api.uploadAttachment(file, { ticket_id: ticketId });
          if (!receipt) throw new Error(t('itsm.ticketCollaboration.uploadFailed'));
          const added = await api.addAttachment(ticketId, { receipt }) as TicketAttachmentItem;
          if (forComment) setDraftFiles((ids) => [...ids, added.id]);
          await refresh();
          options.onSuccess?.(added);
        } catch (error) { failed(error); options.onError?.(error as Error); }
        finally { inFlight.current -= 1; setUploading(inFlight.current); }
      }}>
      <Button icon={images ? <PictureOutlined /> : <PaperClipOutlined />} disabled={publishing}>
        {images ? t('itsm.ticketCollaboration.addImage') : forComment ? t('itsm.ticketCollaboration.addAttachment') : t('itsm.ticketCollaboration.uploadAttachment')}
      </Button>
    </Upload>
  );
  const fileLink = (file: TicketAttachmentItem) => (
    <div key={file.id} className="flex flex-wrap items-center gap-2">
      <Button type="link" className="!h-auto !whitespace-normal !px-0 !text-left" aria-label={`${t('itsm.ticketCollaboration.download')}: ${file.name}`} icon={<PaperClipOutlined />} onClick={() => void download(file)}>{file.name}</Button>
      {/\.(png|jpe?g|gif|webp)$/i.test(file.name) ? <Button type="link" size="small" onClick={() => void download(file, true)}>{t('itsm.ticketCollaboration.previewImage')}</Button> : null}
    </div>
  );
  const publish = async () => {
    if (inFlight.current || publishing || (!content.trim() && !draftFiles.length)) return;
    setPublishing(true);
    try {
      await api.addComment(ticketId, content.trim(), reply?.id, draftFiles);
      setContent(''); setReply(undefined); setDraftFiles([]);
      await refresh();
    } catch (error) { failed(error); } finally { setPublishing(false); }
  };
  return <>
    <Tabs tabBarGutter={12} className="h-full min-h-0 [&>.ant-tabs-nav]:shrink-0 [&>.ant-tabs-content-holder]:min-h-0 [&>.ant-tabs-content-holder]:flex-1 [&>.ant-tabs-content-holder]:overflow-y-auto [&>.ant-tabs-content-holder]:overscroll-contain" defaultActiveKey={historyFirst && extraTabs.some(item => item.key === 'history') ? 'history' : 'comments'} items={[
      ...(historyFirst ? extraTabs.filter((item) => item.key === 'history' || item.key === 'sla') : []),
      { key: 'comments', label: t('itsm.ticketCollaboration.comments', undefined, { count: notes.length }), children: <div className="flex flex-col gap-3">
        {notes.length ? notes.map((item) => {
          const parent = notes.find((note) => note.id === item.parent_id);
          return <article key={item.id} className="border-b border-[var(--color-border)] pb-2">
            <div className="flex items-center justify-between gap-2 text-xs leading-4 text-[var(--color-text-3)]">
              <span><span className="font-medium text-[var(--color-text-1)]">{item.operator}</span> · {formatTicketTime(item.created_at, locale)}</span>
              <Button type="link" size="small" className="!h-4 !px-0 !leading-4" onClick={() => setReply(item)}>{t('itsm.ticketCollaboration.reply')}</Button>
            </div>
            {parent ? <blockquote className="my-1 border-l-2 border-[var(--color-border)] bg-[var(--color-fill-1)] px-3 py-1.5 text-xs text-[var(--color-text-3)]">{t('itsm.ticketCollaboration.replyFrom', undefined, { name: parent.operator })}: {parent.content || t('itsm.ticketCollaboration.attachmentComment')}</blockquote> : null}
            <p className="mb-0 mt-1 whitespace-pre-wrap break-words text-sm text-[var(--color-text-1)]">{item.content}</p>
            {files.filter((file) => item.attachment_ids.includes(file.id)).map(fileLink)}
          </article>;
        }) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('itsm.ticketCollaboration.noComments')} />}
        <div className="rounded-lg border border-[var(--color-border)] p-3">
          {reply ? <div className="mb-2 flex items-center justify-between gap-2 text-xs text-[var(--color-text-3)]"><span className="truncate">{t('itsm.ticketCollaboration.replyFrom', undefined, { name: reply.operator })}: {reply.content || t('itsm.ticketCollaboration.attachmentComment')}</span><Button size="small" type="text" onClick={() => setReply(undefined)}>{t('itsm.ticketCollaboration.cancelReply')}</Button></div> : null}
          <Input.TextArea aria-label={t('itsm.ticketCollaboration.comment')} placeholder={reply ? t('itsm.ticketCollaboration.replyTo', undefined, { name: reply.operator }) : t('itsm.ticketCollaboration.commentPlaceholder')} maxLength={10000} autoSize={{ minRows: 3, maxRows: 8 }} value={content} onChange={(event) => setContent(event.target.value)} />
          <div className="my-2 flex flex-wrap gap-2">{draftFiles.map((id) => <Tag key={id} closable onClose={() => setDraftFiles((ids) => ids.filter((value) => value !== id))}>{files.find((file) => file.id === id)?.name || t('itsm.ticketCollaboration.attachment')}</Tag>)}</div>
          <div className="flex flex-wrap items-center justify-between gap-2"><div className="flex flex-wrap gap-2">{upload(true, true)}{upload(true)}</div><Button type="primary" loading={publishing} disabled={uploading > 0 || (!content.trim() && !draftFiles.length)} onClick={() => void publish()}>{t('itsm.ticketCollaboration.postComment')}</Button></div>
          {uploading ? <div role="status" className="mt-2 text-xs text-[var(--color-text-3)]">{t('itsm.ticketCollaboration.uploadingAttachments', undefined, { count: uploading })}</div> : null}
        </div>
      </div> },
      { key: 'files', label: t('itsm.ticketCollaboration.attachments', undefined, { count: files.length }), children: <div className="flex flex-col gap-3">
        <div className="flex items-center gap-3">{upload(false)}<span className="text-xs text-[var(--color-text-3)]">{t('itsm.ticketCollaboration.fileSizeLimit')}{uploading ? ` · ${t('itsm.ticketCollaboration.uploading')}` : ''}</span></div>
        {files.length ? files.map((file) => <div key={file.id} className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--color-border)] py-3">
          <div className="min-w-0">{fileLink(file)}<div className="text-xs text-[var(--color-text-3)]">{file.operator} · {formatTicketTime(file.created_at, locale)} · {(file.size / 1024).toFixed(1)} KB · {file.comment_id ? t('itsm.ticketCollaboration.fromComment') : t('itsm.ticketCollaboration.ticketAttachment')}</div></div>
          <div className="flex items-center gap-2"><Button size="small" icon={<DownloadOutlined />} onClick={() => void download(file)}>{t('itsm.ticketCollaboration.download')}</Button>{file.can_delete ? <Popconfirm title={t('itsm.ticketCollaboration.deleteAttachmentConfirm')} description={t('itsm.ticketCollaboration.deleteAttachmentDescription')} onConfirm={async () => { try { await api.deleteAttachment(ticketId, file.id); setDraftFiles((ids) => ids.filter((id) => id !== file.id)); await refresh(); } catch (error) { failed(error); throw error; } }}><Button size="small" danger>{t('itsm.ticketCollaboration.delete')}</Button></Popconfirm> : null}</div>
        </div>) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('itsm.ticketCollaboration.noAttachments')} />}
      </div> },
      ...extraTabs.filter((item) => !historyFirst || (item.key !== 'history' && item.key !== 'sla')),
    ]} />
    <Modal centered title={preview?.name} open={Boolean(preview)} footer={null} onCancel={() => { setPreview(undefined); setPreviewUrl(undefined); }} destroyOnHidden>
      {preview && previewUrl ? <img src={previewUrl} alt={preview.name} className="max-h-[70vh] max-w-full object-contain" /> : null}
    </Modal>
  </>;
}
