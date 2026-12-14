import React, {
  useState,
  forwardRef,
  useImperativeHandle,
} from 'react';
import { Button, message, Empty, Select, Checkbox, Spin, Tag, Alert } from 'antd';
import OperateModal from '@/components/operate-modal';
import { ATTR_TYPE_LIST } from '@/app/cmdb/constants/asset';
import {
  PublicFieldLibraryItem,
  PublicFieldDefinition,
  ApplyFieldLibraryResult,
} from '@/app/cmdb/types/assetManage';
import { useTranslation } from '@/utils/i18n';
import { useModelApi } from '@/app/cmdb/api';

export interface ApplyFieldLibraryModalRef {
  showModal: () => void;
}

interface ApplyFieldLibraryModalProps {
  modelId: string;
  onSuccess?: () => void;
}

const typeLabel = (attrType: string, t: (key: string) => string) => {
  const found = ATTR_TYPE_LIST.find((item) => item.id === attrType);
  return found ? t(found.name) : attrType;
};

const ApplyFieldLibraryModal = forwardRef<ApplyFieldLibraryModalRef, ApplyFieldLibraryModalProps>(
  ({ modelId, onSuccess }, ref) => {
    const { t } = useTranslation();
    const { getPublicFieldLibraries, applyPublicFieldLibraryToModel } = useModelApi();

    const [visible, setVisible] = useState<boolean>(false);
    const [loading, setLoading] = useState<boolean>(false);
    const [applying, setApplying] = useState<boolean>(false);
    const [libraries, setLibraries] = useState<PublicFieldLibraryItem[]>([]);
    const [selectedLibraryId, setSelectedLibraryId] = useState<string | undefined>(undefined);
    const [checkedIds, setCheckedIds] = useState<string[]>([]);
    const [result, setResult] = useState<ApplyFieldLibraryResult | null>(null);

    const selectedLibrary = libraries.find((lib) => lib.library_id === selectedLibraryId) || null;
    const fields: PublicFieldDefinition[] = selectedLibrary?.attrs || [];

    useImperativeHandle(ref, () => ({
      showModal: () => {
        setVisible(true);
        setResult(null);
        setSelectedLibraryId(undefined);
        setCheckedIds([]);
        loadLibraries();
      },
    }));

    const loadLibraries = async () => {
      setLoading(true);
      try {
        const res = await getPublicFieldLibraries();
        const list: PublicFieldLibraryItem[] = res || [];
        setLibraries(list);
        if (list.length > 0) {
          setSelectedLibraryId(list[0].library_id);
          setCheckedIds((list[0].attrs || []).map((attr) => attr.attr_id));
        }
      } finally {
        setLoading(false);
      }
    };

    const handleSelectLibrary = (libraryId: string) => {
      setSelectedLibraryId(libraryId);
      const lib = libraries.find((item) => item.library_id === libraryId);
      setCheckedIds((lib?.attrs || []).map((attr) => attr.attr_id));
    };

    const handleClose = () => setVisible(false);

    const handleApply = async () => {
      if (!selectedLibraryId) return;
      if (checkedIds.length === 0) {
        message.warning(t('PublicFieldLibrary.selectFieldHint'));
        return;
      }
      setApplying(true);
      try {
        const res: ApplyFieldLibraryResult = await applyPublicFieldLibraryToModel(modelId, {
          library_id: selectedLibraryId,
          attr_ids: checkedIds,
        });
        setResult(res);
        if (res.applied.length > 0) {
          message.success(t('PublicFieldLibrary.applySuccess', '成功添加 {count} 个字段', { count: res.applied.length }));
          onSuccess?.();
        }
      } catch (error: unknown) {
        const err = error as { response?: { data?: { message?: string } }; message?: string };
        const errorMsg = err?.response?.data?.message || err?.message;
        if (errorMsg) message.error(errorMsg);
      } finally {
        setApplying(false);
      }
    };

    const allChecked = fields.length > 0 && checkedIds.length === fields.length;
    const indeterminate = checkedIds.length > 0 && checkedIds.length < fields.length;

    const renderResult = () => {
      if (!result) return null;
      return (
        <div className="space-y-3">
          <Alert
            type={result.failed.length > 0 ? 'warning' : 'success'}
            showIcon
            message={t('PublicFieldLibrary.applyResultSummary', '成功 {applied} 个，跳过 {skipped} 个，失败 {failed} 个', {
              applied: result.applied.length,
              skipped: result.skipped.length,
              failed: result.failed.length,
            })}
          />
          {result.skipped.length > 0 && (
            <div>
              <div className="text-sm font-medium mb-1">{t('PublicFieldLibrary.skipped')}</div>
              <ul className="text-sm text-[var(--color-text-secondary)] space-y-1">
                {result.skipped.map((item) => (
                  <li key={item.attr_id}>{item.attr_id}：{item.reason}</li>
                ))}
              </ul>
            </div>
          )}
          {result.failed.length > 0 && (
            <div>
              <div className="text-sm font-medium mb-1">{t('PublicFieldLibrary.failed')}</div>
              <ul className="text-sm text-[var(--color-fail)] space-y-1">
                {result.failed.map((item) => (
                  <li key={item.attr_id}>{item.attr_id}：{item.reason}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      );
    };

    const renderSelection = () => (
      <Spin spinning={loading}>
        {libraries.length === 0 && !loading ? (
          <Empty description={t('PublicFieldLibrary.emptyLibrary')} />
        ) : (
          <div className="space-y-3">
            <Select
              className="w-full"
              value={selectedLibraryId}
              onChange={handleSelectLibrary}
              placeholder={t('PublicFieldLibrary.selectLibrary')}
            >
              {libraries.map((lib) => (
                <Select.Option value={lib.library_id} key={lib.library_id}>{lib.name}</Select.Option>
              ))}
            </Select>
            {fields.length === 0 ? (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('PublicFieldLibrary.emptyFields')} />
            ) : (
              <div>
                <div className="mb-2 border-b border-[var(--color-border)] pb-2">
                  <Checkbox
                    checked={allChecked}
                    indeterminate={indeterminate}
                    onChange={(e) =>
                      setCheckedIds(e.target.checked ? fields.map((attr) => attr.attr_id) : [])
                    }
                  >
                    {t('PublicFieldLibrary.selectAll')}
                  </Checkbox>
                </div>
                <div className="max-h-[280px] overflow-y-auto">
                  <Checkbox.Group
                    className="flex flex-col gap-2"
                    value={checkedIds}
                    onChange={(values) => setCheckedIds(values as string[])}
                  >
                    {fields.map((field) => (
                      <Checkbox value={field.attr_id} key={field.attr_id}>
                        <span className="mr-2">{field.attr_name}</span>
                        <span className="text-[var(--color-text-tertiary)] mr-2">({field.attr_id})</span>
                        <Tag>{typeLabel(field.attr_type, t)}</Tag>
                      </Checkbox>
                    ))}
                  </Checkbox.Group>
                </div>
              </div>
            )}
          </div>
        )}
      </Spin>
    );

    return (
      <OperateModal
        width={600}
        title={t('PublicFieldLibrary.applyTitle')}
        subTitle={t('PublicFieldLibrary.applyDescription')}
        visible={visible}
        onCancel={handleClose}
        footer={
          result ? (
            <Button type="primary" onClick={handleClose}>{t('common.close')}</Button>
          ) : (
            <div>
              <Button onClick={handleClose}>{t('common.cancel')}</Button>
              <Button
                type="primary"
                className="ml-2"
                loading={applying}
                disabled={!selectedLibraryId || fields.length === 0}
                onClick={handleApply}
              >
                {t('PublicFieldLibrary.apply')}
              </Button>
            </div>
          )
        }
      >
        <div className="min-h-[200px]">{result ? renderResult() : renderSelection()}</div>
      </OperateModal>
    );
  }
);

ApplyFieldLibraryModal.displayName = 'ApplyFieldLibraryModal';
export default ApplyFieldLibraryModal;