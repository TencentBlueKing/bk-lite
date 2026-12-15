import React, {
  useState,
  useEffect,
  useRef,
  forwardRef,
  useImperativeHandle,
} from 'react';
import { Input, Button, Form, message, Empty, Modal, Select, Switch } from 'antd';
import OperateModal from '@/components/operate-modal';
import GroupTreeSelector from '@/components/group-tree-select';
import type { FormInstance } from 'antd';
import {
  PlusOutlined,
  MinusOutlined,
  EditOutlined,
  DeleteOutlined,
} from '@ant-design/icons';
import { deepClone, getOrganizationDisplayText } from '@/app/cmdb/utils/common';
import { ATTR_TYPE_LIST } from '@/app/cmdb/constants/asset';
import {
  PublicFieldLibraryItem,
  PublicFieldDefinition,
} from '@/app/cmdb/types/assetManage';
import { useTranslation } from '@/utils/i18n';
import useUnsavedConfirm from '@/hooks/useUnsavedConfirm';
import { useModelApi } from '@/app/cmdb/api';
import { useUserInfoContext } from '@/context/userInfo';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';

export interface PublicFieldLibraryModalRef {
  showModal: () => void;
}

interface PublicFieldLibraryModalProps {
  onSuccess?: () => void;
}

const IDENTIFIER_PATTERN = /^[A-Za-z][A-Za-z0-9_]*$/;
const FORBIDDEN_ATTR_IDS = ['organization', 'inst_name'];
// 组织字段为系统字段，不作为可复用公共字段类型提供
const FIELD_TYPE_OPTIONS = ATTR_TYPE_LIST.filter((item) => item.id !== 'organization');

const emptyField = (): PublicFieldDefinition => ({
  attr_id: '',
  attr_name: '',
  attr_type: 'str',
  is_required: false,
  is_only: false,
});

const PublicFieldLibraryModal = forwardRef<PublicFieldLibraryModalRef, PublicFieldLibraryModalProps>(
  ({ onSuccess }, ref) => {
    const { t } = useTranslation();
    const guardClose = useUnsavedConfirm();
    const { flatGroups } = useUserInfoContext();
    const libraryFormRef = useRef<FormInstance>(null);
    const {
      getPublicFieldLibraries,
      createPublicFieldLibrary,
      updatePublicFieldLibrary,
      deletePublicFieldLibrary,
    } = useModelApi();

    const [visible, setVisible] = useState<boolean>(false);
    const [loading, setLoading] = useState<boolean>(false);
    const [confirmLoading, setConfirmLoading] = useState<boolean>(false);
    const [libraries, setLibraries] = useState<PublicFieldLibraryItem[]>([]);
    const [selectedLibrary, setSelectedLibrary] = useState<PublicFieldLibraryItem | null>(null);
    const [fieldList, setFieldList] = useState<PublicFieldDefinition[]>([]);
    const [hoveredLibraryId, setHoveredLibraryId] = useState<string | null>(null);
    const [fieldsSaving, setFieldsSaving] = useState<boolean>(false);
    const [isEditingFields, setIsEditingFields] = useState<boolean>(false);

    const [libraryModalVisible, setLibraryModalVisible] = useState<boolean>(false);
    const [libraryModalMode, setLibraryModalMode] = useState<'add' | 'edit'>('add');
    const [editingLibrary, setEditingLibrary] = useState<PublicFieldLibraryItem | null>(null);

    useImperativeHandle(ref, () => ({
      showModal: () => {
        setVisible(true);
        setIsEditingFields(false);
        loadLibraries();
      },
    }));

    const loadLibraries = async (preserveSelection = false) => {
      const currentLibraryId = selectedLibrary?.library_id;
      setLoading(true);
      try {
        const res = await getPublicFieldLibraries();
        const list: PublicFieldLibraryItem[] = res || [];
        setLibraries(list);
        if (list.length > 0) {
          if (preserveSelection && currentLibraryId) {
            const current = list.find((lib) => lib.library_id === currentLibraryId);
            if (current) {
              setSelectedLibrary(current);
              setFieldList(deepClone(current.attrs));
              return;
            }
          }
          setSelectedLibrary(list[0]);
          setFieldList(deepClone(list[0].attrs));
        } else {
          setSelectedLibrary(null);
          setFieldList([]);
        }
      } finally {
        setLoading(false);
      }
    };

    useEffect(() => {
      if (libraryModalVisible) {
        setTimeout(() => {
          if (libraryModalMode === 'edit' && editingLibrary) {
            libraryFormRef.current?.setFieldsValue({
              name: editingLibrary.name,
              team: editingLibrary.team,
            });
          } else {
            libraryFormRef.current?.resetFields();
          }
        }, 100);
      }
    }, [libraryModalVisible, libraryModalMode, editingLibrary]);

    useEffect(() => {
      if (selectedLibrary) {
        setFieldList(deepClone(selectedLibrary.attrs));
        setIsEditingFields(false);
      }
    }, [selectedLibrary]);

    const handleClose = () => setVisible(false);

    const handleAddNewLibrary = () => {
      setLibraryModalMode('add');
      setEditingLibrary(null);
      setLibraryModalVisible(true);
    };

    const handleEditLibrary = (library: PublicFieldLibraryItem, e: React.MouseEvent) => {
      e.stopPropagation();
      setLibraryModalMode('edit');
      setEditingLibrary(library);
      setLibraryModalVisible(true);
    };

    const handleLibraryModalCancel = () => {
      setLibraryModalVisible(false);
      setEditingLibrary(null);
    };

    const handleDeleteLibrary = (library: PublicFieldLibraryItem, e: React.MouseEvent) => {
      e.stopPropagation();
      Modal.confirm({
        title: t('common.delConfirm'),
        content: t('common.delConfirmCxt'),
        okText: t('common.confirm'),
        cancelText: t('common.cancel'),
        okButtonProps: { danger: true },
        centered: true,
        onOk: async () => {
          try {
            await deletePublicFieldLibrary(library.library_id);
            message.success(t('successfullyDeleted'));
            const newLibraries = libraries.filter((l) => l.library_id !== library.library_id);
            setLibraries(newLibraries);
            if (selectedLibrary?.library_id === library.library_id) {
              setSelectedLibrary(newLibraries.length > 0 ? newLibraries[0] : null);
            }
            onSuccess?.();
          } catch (error: unknown) {
            const err = error as { response?: { data?: { message?: string } }; message?: string };
            const errorMsg = err?.response?.data?.message || err?.message;
            if (errorMsg) message.error(errorMsg);
          }
        },
      });
    };

    const handleSubmitLibrary = async () => {
      try {
        const values = await libraryFormRef.current?.validateFields();
        setConfirmLoading(true);
        const params = {
          name: (values.name || '').trim(),
          team: Array.isArray(values.team) ? values.team : [values.team],
          attrs: libraryModalMode === 'add' ? [] : editingLibrary?.attrs || [],
        };
        if (libraryModalMode === 'add') {
          await createPublicFieldLibrary(params);
          message.success(t('successfullyAdded'));
        } else if (editingLibrary) {
          await updatePublicFieldLibrary(editingLibrary.library_id, params);
          message.success(t('successfullyModified'));
        }
        setLibraryModalVisible(false);
        setEditingLibrary(null);
        await loadLibraries();
        onSuccess?.();
      } catch (error) {
        console.error(error);
      } finally {
        setConfirmLoading(false);
      }
    };

    const handleStartEditFields = () => {
      if (fieldList.length === 0) setFieldList([emptyField()]);
      setIsEditingFields(true);
    };

    const handleCancelEditFields = () => {
      if (selectedLibrary) setFieldList(deepClone(selectedLibrary.attrs));
      setIsEditingFields(false);
    };

    const validateFields = (fields: PublicFieldDefinition[]): string | null => {
      const seen = new Set<string>();
      for (const field of fields) {
        const attrId = (field.attr_id || '').trim();
        if (!IDENTIFIER_PATTERN.test(attrId)) {
          return t('PublicFieldLibrary.attrIdInvalid');
        }
        if (FORBIDDEN_ATTR_IDS.includes(attrId)) {
          return t('PublicFieldLibrary.attrIdForbidden');
        }
        if (seen.has(attrId)) return t('PublicFieldLibrary.attrIdDuplicate');
        seen.add(attrId);
        if (!(field.attr_name || '').trim()) return t('PublicFieldLibrary.attrNameRequired');
        if (!field.attr_type) return t('PublicFieldLibrary.attrTypeRequired');
      }
      return null;
    };

    const handleSaveFields = async () => {
      if (!selectedLibrary) return;
      const cleaned = fieldList.map((field) => ({
        ...field,
        attr_id: (field.attr_id || '').trim(),
        attr_name: (field.attr_name || '').trim(),
      }));
      const errorMsg = validateFields(cleaned);
      if (errorMsg) {
        message.error(errorMsg);
        return;
      }
      setFieldsSaving(true);
      try {
        await updatePublicFieldLibrary(selectedLibrary.library_id, {
          name: selectedLibrary.name,
          team: selectedLibrary.team,
          attrs: cleaned,
        });
        message.success(t('successfullyModified'));
        setIsEditingFields(false);
        await loadLibraries(true);
        onSuccess?.();
      } catch (error) {
        console.error(error);
      } finally {
        setFieldsSaving(false);
      }
    };

    const addField = () => setFieldList([...fieldList, emptyField()]);

    const deleteField = (index: number) => {
      const newList = deepClone(fieldList);
      newList.splice(index, 1);
      setFieldList(newList);
    };

    const onFieldChange = (
      index: number,
      key: keyof PublicFieldDefinition,
      value: string | boolean
    ) => {
      const newList = deepClone(fieldList);
      newList[index] = { ...newList[index], [key]: value };
      setFieldList(newList);
    };

    const renderLeftPanel = () => (
      <div className="w-[200px] border-r border-[var(--color-border)] pr-4 flex flex-col h-full">
        <Button type="primary" ghost icon={<PlusOutlined />} onClick={handleAddNewLibrary} className="mb-4">
          {t('common.add')}
        </Button>
        <div className="flex-1 overflow-y-auto">
          {libraries.length === 0 && !loading ? (
            <div className="text-center text-[var(--color-text-tertiary)] py-4">{t('common.noData')}</div>
          ) : (
            <ul className="space-y-1">
              {libraries.map((lib) => (
                <li
                  key={lib.library_id}
                  onClick={() => setSelectedLibrary(lib)}
                  onMouseEnter={() => setHoveredLibraryId(lib.library_id)}
                  onMouseLeave={() => setHoveredLibraryId(null)}
                  className={`group px-3 py-2 rounded cursor-pointer transition-colors flex items-center justify-between ${
                    selectedLibrary?.library_id === lib.library_id
                      ? 'bg-[var(--color-primary-bg-active)] text-[var(--color-primary)]'
                      : 'hover:bg-[var(--color-fill-2)]'
                  }`}
                >
                  <EllipsisWithTooltip text={lib.name} className="truncate flex-1" />
                  {lib.editable && hoveredLibraryId === lib.library_id && (
                    <span className="flex items-center gap-2 ml-1">
                      <EditOutlined
                        className="text-[var(--color-primary)] hover:text-[var(--color-primary-hover)]"
                        onClick={(e) => handleEditLibrary(lib, e)}
                      />
                      <DeleteOutlined
                        className="text-[var(--color-fail)] hover:text-[var(--color-fail)]"
                        onClick={(e) => handleDeleteLibrary(lib, e)}
                      />
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    );

    const renderFieldsPanel = () => {
      if (!selectedLibrary) {
        return (
          <div className="flex-1 flex items-center justify-center">
            <Empty description={t('PublicFieldLibrary.selectLibraryHint')} />
          </div>
        );
      }
      return (
        <div className="flex-1 pl-4 flex flex-col">
          <div className="mb-2 flex items-start justify-between">
            <div>
              <h3 className="text-sm font-semibold mb-1">{selectedLibrary.name}</h3>
              <div className="text-sm text-[var(--color-text-quaternary)]">
                {t('PublicFieldLibrary.team')}：{getOrganizationDisplayText(selectedLibrary.team, flatGroups)}
              </div>
            </div>
          </div>
          {selectedLibrary.editable && (isEditingFields || fieldList.length > 0) && (
            <div className="flex justify-end gap-2 mb-2">
              {isEditingFields ? (
                <>
                  <Button size="small" onClick={handleCancelEditFields}>{t('common.cancel')}</Button>
                  <Button type="primary" size="small" loading={fieldsSaving} onClick={handleSaveFields}>
                    {t('common.save')}
                  </Button>
                </>
              ) : (
                <Button size="small" type="link" onClick={handleStartEditFields} className="p-0">
                  {t('common.edit')}
                </Button>
              )}
            </div>
          )}
          <div className="flex-1 overflow-y-auto">
            {fieldList.length === 0 ? (
              <div className="flex flex-col items-center justify-center h-full">
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('common.noData')} className="m-4" />
                {selectedLibrary.editable && (
                  <Button type="link" icon={<PlusOutlined />} onClick={handleStartEditFields} className="-mt-2">
                    {t('PublicFieldLibrary.addField')}
                  </Button>
                )}
              </div>
            ) : (
              <ul>
                <li className="sticky top-0 z-10 flex items-center mb-2 text-sm text-[var(--color-text-secondary)] bg-[var(--color-bg)] pt-1 pb-2">
                  <span className="w-[140px] mr-2">{t('PublicFieldLibrary.attrId')}</span>
                  <span className="flex-1 mr-2">{t('PublicFieldLibrary.attrName')}</span>
                  <span className="w-[120px] mr-2">{t('type')}</span>
                  <span className="w-[60px] mr-2">{t('PublicFieldLibrary.required')}</span>
                  <span className="w-[60px] mr-2">{t('PublicFieldLibrary.unique')}</span>
                  {isEditingFields && <span className="w-[50px]"></span>}
                </li>
                {fieldList.map((field, index) => (
                  <li key={index} className="flex items-center mb-2">
                    <Input
                      className="w-[140px] mr-2"
                      placeholder={t('PublicFieldLibrary.attrId')}
                      value={field.attr_id}
                      readOnly={!isEditingFields}
                      variant={isEditingFields ? 'outlined' : 'filled'}
                      onChange={(e) => onFieldChange(index, 'attr_id', e.target.value)}
                    />
                    <Input
                      className="flex-1 mr-2"
                      placeholder={t('PublicFieldLibrary.attrName')}
                      value={field.attr_name}
                      readOnly={!isEditingFields}
                      variant={isEditingFields ? 'outlined' : 'filled'}
                      onChange={(e) => onFieldChange(index, 'attr_name', e.target.value)}
                    />
                    <Select
                      className="w-[120px] mr-2"
                      value={field.attr_type}
                      disabled={!isEditingFields}
                      variant={isEditingFields ? 'outlined' : 'filled'}
                      onChange={(value) => onFieldChange(index, 'attr_type', value)}
                    >
                      {FIELD_TYPE_OPTIONS.map((item) => (
                        <Select.Option value={item.id} key={item.id}>{t(item.name)}</Select.Option>
                      ))}
                    </Select>
                    <span className="w-[60px] mr-2">
                      <Switch
                        size="small"
                        checked={!!field.is_required}
                        disabled={!isEditingFields}
                        onChange={(checked) => onFieldChange(index, 'is_required', checked)}
                      />
                    </span>
                    <span className="w-[60px] mr-2">
                      <Switch
                        size="small"
                        checked={!!field.is_only}
                        disabled={!isEditingFields}
                        onChange={(checked) => onFieldChange(index, 'is_only', checked)}
                      />
                    </span>
                    {isEditingFields && (
                      <span className="w-[50px] flex items-center gap-1">
                        <PlusOutlined className="cursor-pointer text-[var(--color-primary)]" onClick={addField} />
                        <MinusOutlined
                          className="cursor-pointer text-[var(--color-fail)]"
                          onClick={() => deleteField(index)}
                        />
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      );
    };

    return (
      <>
        <OperateModal
          width={860}
          title={t('PublicFieldLibrary.title')}
          subTitle={t('PublicFieldLibrary.description')}
          visible={visible}
          onCancel={handleClose}
          footer={<Button onClick={handleClose}>{t('common.close')}</Button>}
        >
          <div className="flex h-[420px]">
            {renderLeftPanel()}
            {renderFieldsPanel()}
          </div>
        </OperateModal>

        <Modal
          title={libraryModalMode === 'add' ? t('PublicFieldLibrary.addLibrary') : t('PublicFieldLibrary.editLibrary')}
          open={libraryModalVisible}
          onCancel={() => guardClose(!!libraryFormRef.current?.isFieldsTouched(), handleLibraryModalCancel)}
          onOk={handleSubmitLibrary}
          confirmLoading={confirmLoading}
          okText={t('common.confirm')}
          cancelText={t('common.cancel')}
          width={480}
          maskClosable={false}
          centered
          destroyOnHidden={false}
          afterClose={() => libraryFormRef.current?.resetFields()}
        >
          <Form ref={libraryFormRef} layout="vertical" className="mt-4">
            <Form.Item
              label={t('PublicFieldLibrary.name')}
              name="name"
              rules={[{ required: true, whitespace: true, message: t('PublicFieldLibrary.nameRequired') }]}
            >
              <Input placeholder={t('PublicFieldLibrary.namePlaceholder')} />
            </Form.Item>
            <Form.Item
              label={t('PublicFieldLibrary.team')}
              name="team"
              rules={[{ required: true, message: t('PublicFieldLibrary.teamRequired') }]}
            >
              <GroupTreeSelector placeholder={t('common.selectTip')} />
            </Form.Item>
          </Form>
        </Modal>
      </>
    );
  }
);

PublicFieldLibraryModal.displayName = 'PublicFieldLibraryModal';
export default PublicFieldLibraryModal;