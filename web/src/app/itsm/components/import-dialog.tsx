'use client';
import { Alert, Button, Upload, message } from 'antd';
import { ImportOutlined } from '@ant-design/icons';
import { useState } from 'react';
import { HandledRequestError } from '@/utils/request';
import { shouldShowItsmToast, showItsmError } from './error-feedback';
import { ItsmModal } from './interaction-surfaces';
import { useTranslation } from '@/utils/i18n';

/** 文件选择与实际写入分开；失败保留文件，取消不触发导入。 */
export function ImportDialog({ accept, onImport }: { accept: string; onImport: (file: File) => Promise<boolean> }) {
  const { t } = useTranslation();
  const [open,setOpen]=useState(false);
  const [file,setFile]=useState<File>();
  const [error,setError]=useState('');
  return <><Button aria-label={t('itsm.import.action')} icon={<ImportOutlined />} onClick={()=>{setFile(undefined);setError('');setOpen(true);}}>{t('itsm.import.action')}</Button>
    <ItsmModal title={t('itsm.import.action')} open={open} onCancel={()=>setOpen(false)} okText={t('itsm.import.action')} okButtonProps={{disabled:!file}} onOk={async()=>{
      if (!file) return;
      try {
        if (await onImport(file)) setOpen(false);
        else setError(t('itsm.import.incomplete'));
      } catch (failure) {
        if (failure instanceof HandledRequestError) {
          if (shouldShowItsmToast(failure)) showItsmError(failure, t('itsm.import.failed'), message.error);
          return;
        }
        setError(failure instanceof Error && failure.message ? failure.message : t('itsm.import.failed'));
      }
    }}>
      <Upload accept={accept} maxCount={1} fileList={file?[{uid:'selected',name:file.name,status:'done'}]:[]} beforeUpload={next=>{setFile(next);setError('');return false;}} onRemove={()=>{setFile(undefined);return true;}}><Button>{t('itsm.import.selectFile')}</Button></Upload>
      <p className="mt-3 text-sm text-[var(--color-text-3)]">{t('itsm.import.copyHint')}</p>
      {error && <Alert className="mt-4" type="error" message={error} />}
    </ItsmModal>
  </>;
}
