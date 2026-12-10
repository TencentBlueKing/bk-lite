'use client';

import { Alert, Button, message } from 'antd';
import { useEffect, useState, type ComponentProps, type CSSProperties, type ReactNode } from 'react';
import OperateModal from '@/components/operate-modal';
import OperateDrawer from '@/components/operate-drawer';
import { HandledRequestError } from '@/utils/request';

import { confirmLeave } from './page-leave';
import { getItsmInlineError, shouldShowItsmToast, showItsmError, useItsmErrorText } from './error-feedback';
export { confirmLeave, usePageLeave } from './page-leave';

function reportSaveError(error: unknown, fallback: string, setError: (value: string) => void) {
  if (error instanceof HandledRequestError) {
    if (shouldShowItsmToast(error)) showItsmError(error, fallback, message.error);
    setError('');
    return;
  }
  setError(getItsmInlineError(error, fallback) || '');
}

function useDirty(open: boolean, value: unknown) {
  const serialized = JSON.stringify(value);
  const [snapshot, setSnapshot] = useState({ open, serialized });
  if (snapshot.open !== open) setSnapshot({ open, serialized });
  return open && snapshot.open && value !== undefined && snapshot.serialized !== serialized;
}

type ModalProps = ComponentProps<typeof OperateModal> & { formValue?: unknown };
export function ItsmModal({ formValue, onCancel, onOk, confirmLoading, open, children, ...props }: ModalProps) {
  const t = useItsmErrorText();
  const dirty = useDirty(!!open, formValue);
  const [saving,setSaving]=useState(false);
  const [error,setError]=useState('');
  useEffect(()=>{if(open)setError('');},[open]);
  const busy=!!confirmLoading || saving;
  return <OperateModal zIndex={1300} onOk={async event=>{if(busy)return;setSaving(true);setError('');try{await onOk?.(event);}catch(error){reportSaveError(error, t('itsm.ticket.operateFailed', '操作失败'), setError);}finally{setSaving(false);}}} okText={t('itsm.common.save', '保存')} cancelText={t('itsm.common.cancel', '取消')} {...props} open={open} confirmLoading={busy} cancelButtonProps={{...props.cancelButtonProps,disabled:busy || props.cancelButtonProps?.disabled}}
    closable={busy ? false : props.closable} keyboard={!busy && props.keyboard !== false} maskClosable={false}
    onCancel={event => { if (!busy) confirmLeave(dirty, () => onCancel?.(event), id => t(id, id)); }}>{error && <Alert className="mb-4" type="error" message={error} />}{children}</OperateModal>;
}

type DrawerProps = Omit<ModalProps, 'styles' | 'classNames' | 'onCancel' | 'onOk' | 'footer' | 'width'> & {
  width?: number | string; onCancel?: () => void; onOk?: () => void | Promise<unknown>; footer?: ReactNode;
  styles?: { body?: CSSProperties; footer?: CSSProperties };
  /** 内容区撑满抽屉，表格分页贴在底部。表单抽屉不要开。 */
  fill?: boolean;
};
export function ItsmDrawer({ title, subTitle, open, onCancel, onOk, formValue, confirmLoading, footer, children, width = 860, okText, cancelText, okButtonProps, destroyOnHidden, styles, fill = false }: DrawerProps) {
  const t = useItsmErrorText();
  const dirty = useDirty(!!open, formValue);
  const [saving,setSaving]=useState(false);
  const [error,setError]=useState('');
  useEffect(()=>{if(open)setError('');},[open]);
  const busy=!!confirmLoading || saving;
  const save=async()=>{if(busy)return;setSaving(true);setError('');try{await onOk?.();}catch(error){reportSaveError(error, t('itsm.ticket.operateFailed', '操作失败'), setError);}finally{setSaving(false);}};
  const close = () => { if (!busy) confirmLeave(dirty, () => onCancel?.(), id => t(id, id)); };
  return <OperateDrawer zIndex={1300} title={title} subTitle={subTitle} open={open} width={width} onClose={close}
    styles={{
      ...styles,
      body: { ...(fill ? { display: 'flex', flexDirection: 'column', overflow: 'hidden' } : {}), ...styles?.body },
    }}
    maskClosable={false} closable={!busy} keyboard={!busy} destroyOnHidden={destroyOnHidden}
    footer={footer !== undefined ? footer : onOk ? <><Button disabled={busy} onClick={close}>{cancelText ?? t('itsm.common.cancel', '取消')}</Button><Button type="primary" {...okButtonProps} loading={busy} onClick={()=>void save()}>{okText ?? t('itsm.common.save', '保存')}</Button></> : undefined}>
    {error && <Alert className="mb-4" type="error" message={error} />}{children}
  </OperateDrawer>;
}
