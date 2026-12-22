import React, {
  useState,
  useEffect,
  useRef,
  forwardRef,
  useImperativeHandle,
} from 'react';
import { Input, Button, Form, message, Empty, Modal } from 'antd';
import { DndContext, closestCenter, PointerSensor, useSensor, useSensors } from '@dnd-kit/core';
import { SortableContext, verticalListSortingStrategy } from '@dnd-kit/sortable';
import OperateModal from '@/components/operate-modal';
import GroupTreeSelector from '@/components/group-tree-select';
import SortableItem from '@/app/cmdb/components/sortable-item';
import type { FormInstance } from 'antd';
import {
  PlusOutlined,
  MinusOutlined,
  HolderOutlined,
  EditOutlined,
  DeleteOutlined,
} from '@ant-design/icons';
import { enumFields, useOptionRows } from '../optionRows';
import { getOrganizationDisplayText } from '@/app/cmdb/utils/common';
import { collectPublicEnumOptionsForSave, trimPublicEnumText } from '@/app/cmdb/utils/publicEnumLibraryInput';
import { PublicEnumLibraryItem, PublicEnumOption } from '@/app/cmdb/types/assetManage';
import { useTranslation } from '@/utils/i18n';
import useUnsavedConfirm from '@/hooks/useUnsavedConfirm';
import { useModelApi } from '@/app/cmdb/api';
import { useUserInfoContext } from '@/context/userInfo';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';

export interface PublicEnumLibraryModalRef {
  showModal: (initialLibraryId?: string) => void;
}

interface PublicEnumLibraryModalProps {
  onSuccess?: () => void;
}

const PublicEnumLibraryModal = forwardRef<PublicEnumLibraryModalRef, PublicEnumLibraryModalProps>(
  ({ onSuccess }, ref) => {
    const { t } = useTranslation();
    const guardClose = useUnsavedConfirm();
    const { flatGroups } = useUserInfoContext();
    const libraryFormRef = useRef<FormInstance>(null);
    const {
      getPublicEnumLibraries,
      createPublicEnumLibrary,
      updatePublicEnumLibrary,
      deletePublicEnumLibrary,
    } = useModelApi();

    const [visible, setVisible] = useState<boolean>(false);
    const [loading, setLoading] = useState<boolean>(false);
    const [confirmLoading, setConfirmLoading] = useState<boolean>(false);
    const [libraries, setLibraries] = useState<PublicEnumLibraryItem[]>([]);
    const [selectedLibrary, setSelectedLibrary] =
      useState<PublicEnumLibraryItem | null>(null);
    const options = useOptionRows<PublicEnumOption>(() => ({ id: '', name: '' }), 0);
    const { items: optionList, setItems: setOptionList } = options;
    const [hoveredLibraryId, setHoveredLibraryId] = useState<string | null>(
      null,
    );
    const [optionsSaving, setOptionsSaving] = useState<boolean>(false);

    const [libraryModalVisible, setLibraryModalVisible] =
      useState<boolean>(false);
    const [libraryModalMode, setLibraryModalMode] = useState<'add' | 'edit'>(
      'add',
    );
    const [editingLibrary, setEditingLibrary] =
      useState<PublicEnumLibraryItem | null>(null);

    const [isEditingOptions, setIsEditingOptions] = useState<boolean>(false);

    const sensors = useSensors(useSensor(PointerSensor));

    useImperativeHandle(ref, () => ({
      showModal: (initialLibraryId?: string) => {
        setVisible(true);
        setIsEditingOptions(false);
        loadLibraries(initialLibraryId);
      },
    }));

    const loadLibraries = async (preferredId?: string) => {
      setLoading(true);
      try {
        const list: PublicEnumLibraryItem[] = (await getPublicEnumLibraries()) || [];
        const preferred = preferredId && list.find((lib) => lib.library_id === preferredId);
        const selected = preferred || list[0] || null;
        setLibraries(list);
        setSelectedLibrary(selected);
        setOptionList(selected ? selected.options : []);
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
        setOptionList(selectedLibrary.options);
        setIsEditingOptions(false);
      }
    }, [selectedLibrary, setOptionList]);

    const handleClose = () => {
      setVisible(false);
    };

    const handleAddNewLibrary = () => {
      setLibraryModalMode('add');
      setEditingLibrary(null);
      setLibraryModalVisible(true);
    };

    const handleEditLibrary = (
      library: PublicEnumLibraryItem,
      e: React.MouseEvent,
    ) => {
      e.stopPropagation();
      setLibraryModalMode('edit');
      setEditingLibrary(library);
      setLibraryModalVisible(true);
    };

    const handleLibraryModalCancel = () => {
      setLibraryModalVisible(false);
      setEditingLibrary(null);
    };

    const handleDeleteLibrary = (
      library: PublicEnumLibraryItem,
      e: React.MouseEvent,
    ) => {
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
            await deletePublicEnumLibrary(library.library_id);
            message.success(t('successfullyDeleted'));
            const newLibraries = libraries.filter(
              (l) => l.library_id !== library.library_id,
            );
            setLibraries(newLibraries);
            if (selectedLibrary?.library_id === library.library_id) {
              setSelectedLibrary(newLibraries.length > 0 ? newLibraries[0] : null);
            }
            onSuccess?.();
          } catch (error: any) {
            const errorMsg = error?.response?.data?.message || error?.message;
            if (errorMsg) {
              message.error(errorMsg);
            }
          }
        },
      });
    };

    const handleSubmitLibrary = async () => {
      try {
        libraryFormRef.current?.setFieldValue(
          'name',
          trimPublicEnumText(libraryFormRef.current?.getFieldValue('name'))
        );
        const values = await libraryFormRef.current?.validateFields();

        setConfirmLoading(true);
        const params = {
          name: trimPublicEnumText(values.name),
          team: Array.isArray(values.team) ? values.team : [values.team],
          options:
            libraryModalMode === 'add' ? [] : editingLibrary?.options || [],
        };

        if (libraryModalMode === 'add') {
          await createPublicEnumLibrary(params);
          message.success(t('successfullyAdded'));
        } else if (editingLibrary) {
          await updatePublicEnumLibrary(editingLibrary.library_id, params);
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

    const handleStartEditOptions = () => {
      if (optionList.length === 0) {
        options.add();
      }
      setIsEditingOptions(true);
    };

    const handleCancelEditOptions = () => {
      if (selectedLibrary) {
        setOptionList(selectedLibrary.options);
      }
      setIsEditingOptions(false);
    };

    const handleSaveOptions = async () => {
      if (!selectedLibrary) return;

      const validOptions = collectPublicEnumOptionsForSave(optionList);

      const ids = validOptions.map((o) => o.id);
      if (new Set(ids).size !== ids.length) {
        message.error(t('PublicEnumLibrary.optionIdDuplicate'));
        return;
      }

      setOptionsSaving(true);
      try {
        const params = {
          name: selectedLibrary.name,
          team: selectedLibrary.team,
          options: validOptions,
        };
        await updatePublicEnumLibrary(selectedLibrary.library_id, params);
        message.success(t('successfullyModified'));
        setIsEditingOptions(false);
        await loadLibraries(selectedLibrary.library_id);
        onSuccess?.();
      } catch (error) {
        console.error(error);
      } finally {
        setOptionsSaving(false);
      }
    };

    const renderLeftPanel = () => (
      <div className="w-[200px] border-r border-[var(--color-border)] pr-4 flex flex-col h-full">
        <Button
          type="primary"
          ghost
          icon={<PlusOutlined />}
          onClick={handleAddNewLibrary}
          className="mb-4"
        >
          {t('common.add')}
        </Button>
        <div className="flex-1 overflow-y-auto">
          {libraries.length === 0 && !loading ? (
            <div className="text-center text-[var(--color-text-tertiary)] py-4">
              {t('common.noData')}
            </div>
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

    const renderOptionsPanel = () => {
      if (!selectedLibrary) {
        return (
          <div className="flex-1 flex items-center justify-center">
            <Empty description={t('PublicEnumLibrary.selectLibraryHint')} />
          </div>
        );
      }

      return (
        <div className="flex-1 pl-4 flex flex-col">
          <div className="mb-2 flex items-start justify-between">
            <div>
              <h3 className="text-sm font-semibold mb-1">
                {selectedLibrary.name}
              </h3>
              <div className="text-sm text-[var(--color-text-quaternary)]">
                {t('PublicEnumLibrary.team')}：
                {getOrganizationDisplayText(selectedLibrary.team, flatGroups)}
              </div>
            </div>
          </div>
          {selectedLibrary.editable &&
            (isEditingOptions || optionList.length > 0) && (
              <div className="flex justify-end gap-2 mb-2">
                {isEditingOptions ? (
                  <>
                    <Button size="small" onClick={handleCancelEditOptions}>
                      {t('common.cancel')}
                    </Button>
                    <Button
                      type="primary"
                      size="small"
                      loading={optionsSaving}
                      onClick={handleSaveOptions}
                    >
                      {t('common.save')}
                    </Button>
                  </>
                ) : (
                  <Button
                    size="small"
                    type="link"
                    onClick={handleStartEditOptions}
                    className="p-0"
                  >
                    {t('common.edit')}
                  </Button>
                )}
              </div>
          )}

          <div className="flex-1 overflow-y-auto">
            {optionList.length === 0 ? (
              <div className="flex flex-col items-center justify-center h-full">
                <Empty
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description={t('common.noData')}
                  className="m-4"
                />
                {selectedLibrary.editable && (
                  <Button
                    type="link"
                    icon={<PlusOutlined />}
                    onClick={handleStartEditOptions}
                    className="-mt-2"
                  >
                    {t('PublicEnumLibrary.addOption')}
                  </Button>
                )}
              </div>
            ) : (
              <DndContext
                sensors={sensors}
                collisionDetection={closestCenter}
                onDragEnd={isEditingOptions ? options.onDragEnd : undefined}
              >
                <SortableContext
                  items={optionList.map((_, idx) => idx.toString())}
                  strategy={verticalListSortingStrategy}
                  disabled={!isEditingOptions}
                >
                  <ul>
                    <li className="sticky top-0 z-10 flex items-center mb-2 text-sm text-[var(--color-text-secondary)] bg-[var(--color-bg)] pt-1 pb-2">
                      {isEditingOptions && (
                        <span className="mr-2 w-[14px]"></span>
                      )}
                      {enumFields.map(({ key, label }) => (
                        <span key={key} className="flex-1 mr-2">{t(label)}</span>
                      ))}
                      {isEditingOptions && <span className="w-[50px]"></span>}
                    </li>
                    {optionList.map((opt, index) => (
                      <SortableItem
                        key={index}
                        id={index.toString()}
                        index={index}
                      >
                        {isEditingOptions && (
                          <HolderOutlined className="mr-2 cursor-move text-[var(--color-text-tertiary)]" />
                        )}
                        {enumFields.map(({ key, label }) => (
                          <Input
                            key={key}
                            placeholder={t(label)}
                            className={`flex-1 mr-2 ${!isEditingOptions ? '[&.ant-input-filled]:bg-[var(--color-fill-1)] text-[var(--color-text-tertiary)]' : ''}`}
                            value={opt[key]}
                            readOnly={!isEditingOptions}
                            variant={isEditingOptions ? 'outlined' : 'filled'}
                            onChange={(e) => options.update(index, { [key]: e.target.value })}
                            onBlur={(e) => options.update(index, { [key]: trimPublicEnumText(e.target.value) })}
                          />
                        ))}
                        {isEditingOptions && (
                          <span className="w-[50px] flex items-center gap-1">
                            <PlusOutlined
                              className="cursor-pointer text-[var(--color-primary)]"
                              onClick={options.add}
                            />
                            <MinusOutlined
                              className="cursor-pointer text-[var(--color-fail)] hover:text-[var(--color-fail)]"
                              onClick={() => options.remove(index)}
                            />
                          </span>
                        )}
                      </SortableItem>
                    ))}
                  </ul>
                </SortableContext>
              </DndContext>
            )}
          </div>
        </div>
      );
    };

    return (
      <>
        <OperateModal
          width={800}
          title={t('PublicEnumLibrary.title')}
          subTitle={t('PublicEnumLibrary.description')}
          visible={visible}
          onCancel={handleClose}
          footer={<Button onClick={handleClose}>{t('common.close')}</Button>}
        >
          <div className="flex h-[400px]">
            {renderLeftPanel()}
            {renderOptionsPanel()}
          </div>
        </OperateModal>

        <Modal
          title={
            libraryModalMode === 'add'
              ? t('PublicEnumLibrary.addLibrary')
              : t('PublicEnumLibrary.editLibrary')
          }
          open={libraryModalVisible}
          onCancel={() =>
            guardClose(
              !!libraryFormRef.current?.isFieldsTouched(),
              handleLibraryModalCancel
            )
          }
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
              label={t('PublicEnumLibrary.name')}
              name="name"
              rules={[
                {
                  required: true,
                  whitespace: true,
                  message: t('PublicEnumLibrary.nameRequired'),
                },
                {
                  validator: (_, value) => {
                    if (!value) return Promise.resolve();
                    const isDuplicate = libraries.some(
                      (lib) =>
                        lib.name === trimPublicEnumText(value) &&
                        lib.library_id !== editingLibrary?.library_id
                    );
                    if (isDuplicate) {
                      return Promise.reject(
                        new Error(t('PublicEnumLibrary.nameExists'))
                      );
                    }
                    return Promise.resolve();
                  },
                },
              ]}
            >
              <Input
                placeholder={t('PublicEnumLibrary.namePlaceholder')}
                onBlur={(e) =>
                  libraryFormRef.current?.setFieldValue('name', trimPublicEnumText(e.target.value))
                }
              />
            </Form.Item>
            <Form.Item
              label={t('PublicEnumLibrary.team')}
              name="team"
              rules={[
                {
                  required: true,
                  message: t('PublicEnumLibrary.teamRequired'),
                },
              ]}
            >
              <GroupTreeSelector placeholder={t('common.selectTip')} />
            </Form.Item>
          </Form>
        </Modal>
      </>
    );
  }
);

PublicEnumLibraryModal.displayName = 'PublicEnumLibraryModal';
export default PublicEnumLibraryModal;
