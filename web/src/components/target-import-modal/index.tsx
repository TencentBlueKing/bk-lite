import React, { useState } from 'react';
import { Button, Modal, Upload, message } from 'antd';
import { CloudUploadOutlined, DownloadOutlined } from '@ant-design/icons';
import ImportFileModalShell from '@/components/import-file-modal-shell';
import { triggerBlobDownload } from '@/utils/downloadBlob';

export interface TargetImportResult {
  created: Array<{ row: number; id: number; name: string }>;
  updated: Array<{ row: number; id: number; name: string }>;
  failed: Array<{ row: number; reason: string; values?: string[] }>;
}

interface TargetImportLabels {
  title: string;
  confirm: string;
  resultConfirm: string;
  cancel: string;
  onlyXlsx: string;
  upload: string;
  clickUpload: string;
  limitHint: string;
  downloadTemplate: string;
  downloadFailures: string;
  result: (counts: { created: number; updated: number; failed: number }) => string;
  row: (row: number, reason: string) => string;
}

interface TargetImportModalProps {
  open: boolean;
  onClose: () => void;
  labels: TargetImportLabels;
  headers: string[];
  downloadTemplate: () => Promise<Blob>;
  importTargets: (file: File) => Promise<TargetImportResult>;
  onImported: () => void | Promise<void>;
  renderResultActions?: (result: TargetImportResult) => React.ReactNode;
}

export default function TargetImportModal({
  open,
  onClose,
  labels,
  headers,
  downloadTemplate,
  importTargets,
  onImported,
  renderResultActions,
}: TargetImportModalProps) {
  const [file, setFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<TargetImportResult | null>(null);

  const saveBlob = (blob: Blob, filename: string) => triggerBlobDownload(blob, filename, 'remove');

  const handleDownloadTemplate = async () => {
    try {
      saveBlob(await downloadTemplate(), '目标导入模板.xlsx');
    } catch {
      // error handled by interceptor
    }
  };

  const close = () => {
    onClose();
    setFile(null);
  };

  const handleImport = async () => {
    if (!file) return;
    setLoading(true);
    try {
      const imported = await importTargets(file);
      close();
      setResult(imported);
      if (imported.created.length || imported.updated.length) {
        const refresh = onImported();
        if (refresh) await refresh;
      }
    } catch {
      // error handled by interceptor
    } finally {
      setLoading(false);
    }
  };

  const handleDownloadFailures = async () => {
    if (!result?.failed.length) return;
    const ExcelJS = await import('exceljs');
    const workbook = new ExcelJS.Workbook();
    const sheet = workbook.addWorksheet('目标');
    sheet.addRow([...headers, '失败原因']);
    result.failed.forEach((item) => {
      const values = [...(item.values || [])];
      while (values.length < headers.length) values.push('');
      sheet.addRow([...values.slice(0, headers.length), item.reason]);
    });
    const buffer = await workbook.xlsx.writeBuffer();
    saveBlob(new Blob([buffer], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' }), '目标导入失败明细.xlsx');
  };

  return (
    <>
      {open && (
        <ImportFileModalShell
          title={labels.title}
          open={open}
          width={600}
          confirmLoading={loading}
          confirmText={labels.confirm}
          cancelText={labels.cancel}
          confirmDisabled={!file}
          onConfirm={handleImport}
          onCancel={close}
          uploadProps={{
            accept: '.xlsx',
            maxCount: 1,
            fileList: file ? [{ uid: '-1', name: file.name, status: 'done' as const }] : [],
            beforeUpload: (selected) => {
              if (!selected.name.toLowerCase().endsWith('.xlsx')) {
                message.error(labels.onlyXlsx);
                return Upload.LIST_IGNORE;
              }
              setFile(selected);
              return false;
            },
            onRemove: () => { setFile(null); },
            icon: <CloudUploadOutlined />,
            uploadText: <span className="inline-flex items-center justify-center">{labels.upload}<Button type="link">{labels.clickUpload}</Button></span>,
          }}
          afterUploadPanel={(
            <div className="mt-[16px]">
              <p className="text-[12px] text-[var(--color-text-3)]">{labels.limitHint}</p>
              <Button type="link" className="p-0" icon={<DownloadOutlined />} onClick={handleDownloadTemplate}>{labels.downloadTemplate}</Button>
            </div>
          )}
        />
      )}
      <Modal
        title={labels.title}
        open={result !== null}
        onCancel={() => setResult(null)}
        footer={[
          ...(renderResultActions ? [result && renderResultActions(result)] : []),
          result?.failed.length ? <Button key="download" onClick={handleDownloadFailures}>{labels.downloadFailures}</Button> : null,
          <Button key="ok" type="primary" onClick={() => setResult(null)}>{labels.resultConfirm}</Button>,
        ]}
      >
        {result && (
          <div className="space-y-2">
            <div>{labels.result({ created: result.created.length, updated: result.updated.length, failed: result.failed.length })}</div>
            {result.failed.map((item) => <div key={item.row}>{labels.row(item.row, item.reason)}</div>)}
          </div>
        )}
      </Modal>
    </>
  );
}
