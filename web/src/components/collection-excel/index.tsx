'use client';

import React, { useState, forwardRef, useImperativeHandle, useMemo } from 'react';
import { Button, message, Upload } from 'antd';
import OperateModal from '@/components/operate-modal';
import { useTranslation } from '@/utils/i18n';
import type { UploadProps } from 'antd';
import { CloudUploadOutlined, DownloadOutlined } from '@ant-design/icons';
import { useOperableGroupTree } from '@/hooks/useOperableGroupTree';
import { convertGroupTreeToTreeSelectData } from '@/utils/index';
import {
  downloadTemplate,
  readWorkbook,
  XLSX_MIME,
  type ImportConfig,
  type Column,
  type NodeReader,
  type Row,
  type Translate,
} from './workbook';

export interface ExcelImportModalRef {
  showModal: (config: ImportConfig) => void;
}

interface ImportRules {
  prepare?: (config: ImportConfig) => ImportConfig;
  readNodes: NodeReader;
  cellError: (column: Column, value: unknown, t: Translate) => string | null;
  rowsError?: (columns: Column[], rows: Row[], t: Translate) => string | null;
}

const MAX_FILE_SIZE = 20 * 1024 * 1024;

function useGroupOptions() {
  const tree = useOperableGroupTree();
  return useMemo(() => {
    const groups = convertGroupTreeToTreeSelectData(tree ?? []);
    const options: ImportConfig['groupList'] = [];
    function collect(nodes: typeof groups, parent = '') {
      for (const node of nodes) {
        const label = parent ? `${parent}/${node.title}` : node.title;
        options.push({ label, value: node.value, name: node.title });
        if (node.children) collect(node.children, label);
      }
    }
    collect(groups);
    return options;
  }, [tree]);
}

export function createExcelImportModal({ prepare, readNodes, cellError, rowsError }: ImportRules) {
  const ExcelImportModal = forwardRef<ExcelImportModalRef, { onSuccess: (rows: Row[]) => void }>(
    ({ onSuccess }, ref) => {
      const [config, setConfig] = useState<ImportConfig>({ title: '', columns: [] });
      const [visible, setVisible] = useState(false);
      const [confirmLoading, setConfirmLoading] = useState(false);
      const [fileList, setFileList] = useState<UploadProps['fileList']>([]);
      const [parsedData, setParsedData] = useState<Row[]>([]);
      const { t } = useTranslation();
      const { Dragger } = Upload;
      const groups = useGroupOptions();
      const { title, columns } = config;
      const sheet = config.groupList?.length ? config : { ...config, groupList: groups };

      const resetUpload = () => {
        setFileList([]);
        setParsedData([]);
      };
      const handleCancel = () => {
        setVisible(false);
        resetUpload();
      };
      useImperativeHandle(ref, () => ({
        showModal(input) {
          setConfig(prepare ? prepare(input) : input);
          resetUpload();
          setVisible(true);
        },
      }));

      const handleSubmit = () => {
        if (!parsedData.length) {
          message.error(t('monitor.integrations.noImportData'));
          return;
        }
        for (const [index, row] of parsedData.entries()) {
          for (const column of columns) {
            const error = cellError(column, row[column.name], t);
            if (error !== null) {
              message.error(`${t('common.row')} ${index + 1}: ${column.label} ${error}`);
              return;
            }
          }
        }
        const error = rowsError?.(columns, parsedData, t);
        if (error != null) {
          message.error(error);
          return;
        }
        setConfirmLoading(true);
        try {
          onSuccess(parsedData);
          const successMsg = t('monitor.integrations.importSuccessCount', '', {
            count: parsedData.length,
          });
          message.success(successMsg);
          handleCancel();
        } finally {
          setConfirmLoading(false);
        }
      };

      const handleChange: UploadProps['onChange'] = ({ fileList }) => {
        setFileList(fileList);
      };

      const customRequest: UploadProps['customRequest'] = ({ file, onSuccess: complete, onError }) => {
        if (!(file instanceof Blob)) return;
        if (file.size > MAX_FILE_SIZE) {
          message.error(t('monitor.integrations.fileSizeExceeded'));
          onError(new Error('File size exceeded'));
          return;
        }
        const reader = new FileReader();
        reader.onload = async () => {
          try {
            const rows = await readWorkbook(reader.result as ArrayBuffer, sheet, readNodes, t);
            if (!rows) {
              message.error(t('monitor.integrations.emptyExcelFile'));
              onError(new Error('Empty file'));
              return;
            }
            setParsedData(rows);
            complete('Ok');
          } catch (error) {
            message.error(t('monitor.integrations.parseExcelFailed'));
            onError(error);
          }
        };
        reader.readAsArrayBuffer(file);
      };

      const beforeUpload = (file: File) => {
        const isXlsx = file.type === XLSX_MIME || file.name.endsWith('.xlsx');
        if (!isXlsx) message.error(t('monitor.integrations.onlyXlsxAllowed'));
        if (file.size > MAX_FILE_SIZE) message.error(t('monitor.integrations.fileSizeExceeded'));
        return isXlsx && file.size <= MAX_FILE_SIZE;
      };

      return (
        <OperateModal
          title={title}
          visible={visible}
          onCancel={handleCancel}
          footer={
            <div>
              <Button
                className="mr-[10px]"
                type="primary"
                disabled={!parsedData.length}
                loading={confirmLoading}
                onClick={handleSubmit}
              >
                {t('common.confirm')}
              </Button>
              <Button onClick={handleCancel}>{t('common.cancel')}</Button>
            </div>
          }
        >
          <Dragger
            customRequest={customRequest}
            onChange={handleChange}
            fileList={fileList}
            accept=".xlsx"
            maxCount={1}
            beforeUpload={beforeUpload}
            className="w-full"
          >
            <p className="ant-upload-drag-icon">
              <CloudUploadOutlined />
            </p>
            <p className="flex justify-center content-center items-center">
              {t('common.uploadText')}
              <Button type="link">{t('monitor.integrations.clickUpload')}</Button>
            </p>
          </Dragger>
          <div className="mt-[16px]">
            <p className="text-[12px] text-[var(--color-text-3)]">
              {t('monitor.integrations.excelImportTips')}
            </p>
            <Button
              className="p-0"
              icon={<DownloadOutlined />}
              onClick={() => downloadTemplate(sheet, t)}
              type="link"
            >
              {t('monitor.integrations.downloadTemplate')}
            </Button>
          </div>
        </OperateModal>
      );
    },
  );

  ExcelImportModal.displayName = 'ExcelImportModal';
  return ExcelImportModal;
}
