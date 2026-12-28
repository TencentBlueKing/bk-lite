'use client';

import PermissionButton from '@/components/permission/PermissionButton';
import { confirmCentered } from '@/utils/confirmCentered';
import React, { useState, useEffect, useRef } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import { useAuth } from '@/context/auth';
import { useSession } from 'next-auth/react';
import ListPageHeader from '@/components/list-page-header';
import KeywordSearch from '@/components/keyword-search';
import ResizableSidebar, { SidebarToolbar } from '@/components/resizable-sidebar';
import CardGridSkeleton from '@/components/card-grid-skeleton';
import SourceOriginBadge from '@/components/source-origin-badge';
import CustomReportingModeBadge from '@/app/cmdb/components/custom-reporting-mode-badge';
import { Alert, Button, Modal, message, Tooltip, Dropdown, Switch } from 'antd';
import StandardEmptyState from '@/components/standard-empty-state';
import { deepClone } from '@/app/cmdb/utils/common';
import { GroupItem, ModelItem } from '@/app/cmdb/types/assetManage';
import {
  EditTwoTone,
  DeleteTwoTone,
  SwitcherOutlined,
  CopyOutlined,
  PlusOutlined,
  SettingOutlined,
  DownloadOutlined,
  UploadOutlined,
  DownOutlined,
  CaretRightFilled,
  EyeOutlined,
  EyeInvisibleOutlined,
  HolderOutlined,
} from '@ant-design/icons';
import {
  DndContext,
  closestCenter,
  PointerSensor,
  KeyboardSensor,
  useSensor,
  useSensors,
  type DragEndEvent,
} from '@dnd-kit/core';
import {
  SortableContext,
  sortableKeyboardCoordinates,
  verticalListSortingStrategy,
  arrayMove,
} from '@dnd-kit/sortable';
import SortableItem from '@/components/sortable-item';
import assetManageStyle from './index.module.scss';
import ModelIcon from '@/app/cmdb/components/model-icon';
import GroupModal from './list/groupModal';
import ModelModal, { type ModelModalRef } from './list/modelModal';
import CopyModelModal, { type CopyModelModalRef } from './list/copyModelModal';
import PublicEnumLibraryModal, { PublicEnumLibraryModalRef } from './list/publicEnumLibraryModal';
import ImportModelConfigModal, { ImportModelConfigModalRef } from './list/importModelConfigModal';
import ExportModelConfigModal, { ExportModelConfigModalRef } from './list/exportModelConfigModal';
import ManageToolbar from './list/manageToolbar';
import {
  groupVisibilityDiffers,
  modelVisibilityDiffers,
  withAllGroupsVisible,
  withGroupModelsVisible,
} from './modelLayoutVisibility';
import CustomTable from '@/components/custom-table';
import { useScreenAwareRouter } from '@/console-layout';
import { useTranslation } from '@/utils/i18n';
import PermissionWrapper from '@/components/permission';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { useClassificationApi, useInstanceApi, useModelApi } from '@/app/cmdb/api';
import { useCommon } from '@/app/cmdb/context/common';
import { useUserInfoContext } from '@/context/userInfo';
import type { MenuProps } from 'antd';

interface DraftClassification {
  classification_id: string;
  classification_name: string;
  is_visible: boolean;
  order: number;
  models: Array<{
    model_id: string;
    model_name: string;
    icn?: string;
    is_pre?: boolean;
    is_custom_reporting?: boolean;
    is_visible: boolean;
    order_id: number;
  }>;
}

const AssetManage = () => {
  const { getClassificationList, deleteClassification } =
    useClassificationApi();
  const { getModelInstanceCount } = useInstanceApi();
  const { getModelList, saveModelLayout } = useModelApi();
  const { isSuperUser, selectedGroup } = useUserInfoContext();
  const authContext = useAuth();
  const { data: session } = useSession();
  const token = authContext?.token || (session?.user as any)?.token || null;
  const tokenRef = useRef(token);
  const commonContext = useCommon();
  const modelListFromContext = commonContext?.modelList || [];
  const commonLoading = Boolean(commonContext?.commonLoading);
  const { confirm } = Modal;
  const { t } = useTranslation();
  const router = useScreenAwareRouter();
  const groupRef = useRef<any>(null);
  const modelRef = useRef<ModelModalRef>(null);
  const copyModelRef = useRef<CopyModelModalRef>(null);
  const publicEnumLibraryRef = useRef<PublicEnumLibraryModalRef>(null);
  const importModelConfigRef = useRef<ImportModelConfigModalRef>(null);
  const exportModelConfigRef = useRef<ExportModelConfigModalRef>(null);
  const [modelGroup, setModelGroup] = useState<GroupItem[]>([]);
  const [groupList, setGroupList] = useState<GroupItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState(false);
  const [searchText, setSearchText] = useState<string>('');
  const [rawModelGroup, setRawModelGroup] = useState<GroupItem[]>([]);
  const [collapsedGroupIds, setCollapsedGroupIds] = useState<Set<string>>(
    () => new Set()
  );
  const [manageMode, setManageMode] = useState<boolean>(false);
  const [savingLayout, setSavingLayout] = useState<boolean>(false);
  const [layoutDirty, setLayoutDirty] = useState<boolean>(false);
  const [draftLayout, setDraftLayout] = useState<DraftClassification[]>([]);
  const [selectedClassificationId, setSelectedClassificationId] = useState<string>('');
  const originalLayoutRef = useRef<DraftClassification[]>([]);

  const showConfigButtons = isSuperUser && selectedGroup?.is_builtin;

  useEffect(() => {
    tokenRef.current = token;
  }, [token]);

  useEffect(() => {
    if (commonLoading) {
      setLoading(true);
      return;
    }
    getModelGroup();
  }, [commonLoading, modelListFromContext]);

  useEffect(() => {
    if (!searchText.trim()) {
      setModelGroup(rawModelGroup);
      return;
    }
    const lower = searchText.toLowerCase();
    const filtered = rawModelGroup.reduce((acc: GroupItem[], group) => {
      if (group.classification_name.toLowerCase().includes(lower)) {
        acc.push({ ...group, count: group.list.length });
      } else {
        const matched = group.list.filter((m) =>
          m.model_name.toLowerCase().includes(lower)
        );
        if (matched.length) {
          acc.push({ ...group, list: matched, count: matched.length });
        }
      }
      return acc;
    }, []);
    setModelGroup(filtered);
  }, [searchText, rawModelGroup]);

  const [layoutReloadKey, setLayoutReloadKey] = useState(0);
  useCurrentEffect(({ isCurrent }) => {
    if (!manageMode) return;
    const loadManageLayout = async () => {
      setLoading(true);
      setLoadError(false);
      try {
        const [groups, models] = await Promise.all([
          getClassificationList(true),
          getModelList(true),
        ]);
        if (!isCurrent()) return;
        const grouped: DraftClassification[] = groups.map((g: any) => ({
          classification_id: g.classification_id,
          classification_name: g.classification_name,
          is_visible: g.is_visible ?? true,
          order: g.order ?? 999,
          models: models
            .filter((m: any) => m.classification_id === g.classification_id)
            .map((m: any) => ({
              model_id: m.model_id,
              model_name: m.model_name,
              icn: m.icn,
              is_pre: m.is_pre,
              is_custom_reporting: m.is_custom_reporting,
              is_visible: m.is_visible ?? true,
              order_id: m.order_id ?? 0,
            }))
            .sort((a: any, b: any) => a.order_id - b.order_id),
        }));
        grouped.sort((a, b) => a.order - b.order);
        setDraftLayout(grouped);
        setSelectedClassificationId(grouped[0]?.classification_id || '');
        originalLayoutRef.current = JSON.parse(JSON.stringify(grouped));
        setLayoutDirty(false);
        setLoadError(false);
      } catch (error) {
        if (isCurrent()) {
          console.error(error);
          setLoadError(true);
        }
      } finally {
        if (isCurrent()) setLoading(false);
      }
    };
    void loadManageLayout();
  }, [manageMode, layoutReloadKey]);

  useEffect(() => {
    if (!manageMode) {
      setDraftLayout([]);
      setSelectedClassificationId('');
      originalLayoutRef.current = [];
      setLayoutDirty(false);
    }
  }, [manageMode]);

  useEffect(() => {
    if (!manageMode || !layoutDirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [manageMode, layoutDirty]);

  const showDeleteConfirm = (row: GroupItem) => {
    confirm({
      title: t('common.delConfirm'),
      content: t('common.delConfirmCxt'),
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      okButtonProps: { danger: true },
      centered: true,
      onOk() {
        return new Promise(async (resolve) => {
          try {
            await deleteClassification(row.classification_id);
            message.success(t('successfullyDeleted'));
            getModelGroup();
          } finally {
            resolve(true);
          }
        });
      },
    });
  };

  const showGroupModal = (type: string, row = {}) => {
    const title = t(type === 'add' ? 'Model.addGroup' : 'Model.editGroup');
    groupRef.current?.showModal({
      title,
      type,
      groupInfo: row,
      subTitle: '',
    });
  };

  const showModelModal = (type: string, row = {}) => {
    const title = t(type === 'add' ? 'Model.addModel' : 'Model.editModel');
    modelRef.current?.showModal({
      title,
      type,
      modelForm: row,
      subTitle: '',
    });
  };

  const showCopyModelModal = (model: ModelItem) => {
    copyModelRef.current?.showModal(model);
  };

  const showPublicEnumLibraryModal = () => {
    publicEnumLibraryRef.current?.showModal();
  };

  const showImportModelConfigModal = () => {
    importModelConfigRef.current?.showModal();
  };

  const updateGroupList = () => {
    getModelGroup();
  };

  const updateModelList = async () => {
    // 首先刷新 CommonProvider 中的 modelList
    if (commonContext?.refreshModelList) {
      await commonContext.refreshModelList();
    }
    getModelGroup();
  };

  const onSearch = (value: string) => {
    const keyword = value.trim();
    if (keyword) {
      setCollapsedGroupIds(new Set());
    }
    setSearchText(keyword);
  };

  // 导出模型配置：打开勾选弹窗
  const handleExportConfig = () => {
    exportModelConfigRef.current?.showModal();
  };

  const linkToDetail = (model: ModelItem) => {
    const params = new URLSearchParams({
      model_id: model.model_id,
      model_name: model.model_name,
      icn: model.icn,
      classification_id: model.classification_id,
      is_pre: model.is_pre,
    }).toString();
    router.push(`/cmdb/assetManage/management/detail/attributes?${params}`);
  };


  const getModelGroup = async () => {
    setLoading(true);
    setLoadError(false);
    try {
      const [groupData, instCount] = await Promise.all([
        getClassificationList(),
        getModelInstanceCount(),
      ]);
      const groups = deepClone(groupData).map((item: GroupItem) => ({
        ...item,
        list: [],
        count: 0,
      }));
      modelListFromContext.forEach((modelItem: ModelItem) => {
        const target = groups.find(
          (item: GroupItem) =>
            item.classification_id === modelItem.classification_id
        );
        if (target) {
          modelItem.count = instCount[modelItem.model_id] || 0;
          target.list.push(modelItem);
          target.count++;
        }
      });
      setRawModelGroup(groups);
      setModelGroup(groups);
      setGroupList(groupData);
    } catch (error) {
      console.error(error);
      setLoadError(true);
    } finally {
      setLoading(false);
    }
  };

  const linkToInstList = (item: ModelItem) => {
    const params = new URLSearchParams({
      modelId: item.model_id,
      classificationId: item.classification_id,
    }).toString();
    router.push(`/cmdb/assetData?${params}`);
  };

  const handleCopyClick = (e: React.MouseEvent, model: ModelItem) => {
    e.stopPropagation();
    showCopyModelModal(model);
  };

  const toggleModelGroup = (classificationId: string) => {
    setCollapsedGroupIds((previous) => {
      const next = new Set(previous);
      if (next.has(classificationId)) {
        next.delete(classificationId);
      } else {
        next.add(classificationId);
      }
      return next;
    });
  };

  const markDirty = () => setLayoutDirty(true);

  const toggleGroupVisible = (gi: number) => {
    setDraftLayout(prev =>
      prev.map((g, i) => (i === gi ? { ...g, is_visible: !g.is_visible } : g))
    );
    markDirty();
  };

  const toggleModelVisible = (gi: number, mi: number) => {
    setDraftLayout(prev =>
      prev.map((g, i) => {
        if (i !== gi) return g;
        return {
          ...g,
          models: g.models.map((m, j) =>
            j === mi ? { ...m, is_visible: !m.is_visible } : m
          ),
        };
      })
    );
    markDirty();
  };

  const applyModelVisibility = (next: DraftClassification[]) => {
    if (!modelVisibilityDiffers(draftLayout, next)) return;
    setDraftLayout(next);
    markDirty();
  };

  const showGroupModels = (classificationId: string) =>
    applyModelVisibility(withGroupModelsVisible(draftLayout, classificationId, true));
  const hideGroupModels = (classificationId: string) =>
    applyModelVisibility(withGroupModelsVisible(draftLayout, classificationId, false));

  const applyGroupVisibility = (next: DraftClassification[]) => {
    if (!groupVisibilityDiffers(draftLayout, next)) return;
    setDraftLayout(next);
    markDirty();
  };

  const showAllGroups = () => applyGroupVisibility(withAllGroupsVisible(draftLayout, true));
  const hideAllGroups = () => applyGroupVisibility(withAllGroupsVisible(draftLayout, false));

  const renderVisibilityAction = (label: string, icon: React.ReactNode, onClick: () => void) => (
    <Tooltip title={label}>
      <button
        type="button"
        aria-label={label}
        className="inline-flex h-5 w-5 cursor-pointer items-center justify-center text-[13px] text-[var(--color-text-3)] hover:text-[var(--color-primary)]"
        onClick={onClick}
      >
        {icon}
      </button>
    </Tooltip>
  );

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const handleGroupDragEnd = (event: DragEndEvent) => {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    setDraftLayout(prev => {
      const oldIndex = prev.findIndex(g => g.classification_id === active.id);
      const newIndex = prev.findIndex(g => g.classification_id === over.id);
      if (oldIndex < 0 || newIndex < 0) return prev;
      return arrayMove(prev, oldIndex, newIndex);
    });
    markDirty();
  };

  const handleSaveLayout = async () => {
    setSavingLayout(true);
    try {
      const payload = {
        classifications: draftLayout.map((g, idx) => ({
          classification_id: g.classification_id,
          order: idx,
          is_visible: g.is_visible,
        })),
        models: draftLayout.flatMap(g =>
          g.models.map((m, idx) => ({
            model_id: m.model_id,
            order_id: idx,
            is_visible: m.is_visible,
          }))
        ),
      };
      await saveModelLayout(payload);
      message.success(t('common.updateSuccess'));
      if (commonContext?.refreshModelList) {
        await commonContext.refreshModelList();
      }
      setManageMode(false);
      getModelGroup();
    } catch (err: any) {
      message.error(err?.message || t('common.operationFailed'));
    } finally {
      setSavingLayout(false);
    }
  };

  const handleCancelLayout = () => {
    if (layoutDirty) {
      confirmCentered(t, {
        title: t('common.prompt') || '提示',
        content: t('Model.discardLayoutConfirm') || '当前改动未保存，确认放弃？',
        onOk: () => setManageMode(false),
      });
      return;
    }
    setManageMode(false);
  };

  const selectedIndex = draftLayout.findIndex(
    (g) => g.classification_id === selectedClassificationId
  );
  const activeDraftGroup = selectedIndex >= 0 ? draftLayout[selectedIndex] : null;

  const handleModelRowDragEnd = (newList: DraftClassification['models']) => {
    if (selectedIndex < 0) return;
    setDraftLayout((prev) =>
      prev.map((g, i) => (i === selectedIndex ? { ...g, models: newList } : g))
    );
    markDirty();
  };

  const compactTableBodyCell = () => ({
    style: {
      height: 48,
      paddingBlock: 8,
      borderBottomColor: 'var(--color-border-1)',
      color: 'var(--color-text-2)',
      fontSize: 14,
    },
  });

  const manageModelColumns = [
    {
      title: (
        <span className="text-[13px] font-[500] leading-[20px] text-[var(--color-text-2)]">
          {t('Model.modelName') || '模型名称'}
        </span>
      ),
      dataIndex: 'model_name',
      key: 'model_name',
      ellipsis: true,
      onCell: compactTableBodyCell,
      render: (_: unknown, record: DraftClassification['models'][number]) => (
        <div
          className="flex items-center"
          style={{ opacity: record.is_visible ? 1 : 0.5 }}
        >
          <div
            className="flex h-[30px] w-[30px] flex-shrink-0 items-center justify-center rounded-[6px] bg-[var(--color-fill-1)]"
          >
            <ModelIcon
              icon={record.icn}
              modelId={record.model_id}
              className="block h-6 w-6 object-contain"
              alt={t('picture')}
              width={24}
              height={24}
            />
          </div>
          <span className="ml-[10px] min-w-0 truncate text-[14px] font-[500] leading-[22px] text-[var(--color-text-2)]">
            {record.model_name}
          </span>
          {record.is_custom_reporting ? (
            <CustomReportingModeBadge mode="quick" className="ml-2 shrink-0" />
          ) : null}
        </div>
      ),
    },
    {
      title: (
        <span className="text-[13px] font-[500] leading-[20px] text-[var(--color-text-2)]">
          {t('Model.modelId') || '模型ID'}
        </span>
      ),
      dataIndex: 'model_id',
      key: 'model_id',
      width: 220,
      ellipsis: true,
      onCell: compactTableBodyCell,
      render: (_: unknown, record: DraftClassification['models'][number]) => (
        <span
          style={{ opacity: record.is_visible ? 1 : 0.5 }}
          className="text-[13px] font-[400] leading-[20px] text-[var(--color-text-2)] [font-variant-numeric:tabular-nums]"
        >
          {record.model_id}
        </span>
      ),
    },
    {
      title: (
        <span className="text-[13px] font-[500] leading-[20px] text-[var(--color-text-2)]">
          {t('Model.source') || '来源'}
        </span>
      ),
      key: 'is_pre',
      width: 120,
      onCell: compactTableBodyCell,
      render: (_: unknown, record: DraftClassification['models'][number]) => (
        <span style={{ opacity: record.is_visible ? 1 : 0.5 }}>
          <SourceOriginBadge kind={record.is_pre ? 'builtin' : 'custom'} />
        </span>
      ),
    },
    {
      title: (
        <span className="inline-flex items-center gap-1 whitespace-nowrap text-[13px] font-[500] leading-[20px] text-[var(--color-text-2)]">
          <span>{t('Model.visible') || '可见'}</span>
          {activeDraftGroup ? (
            <span className="inline-flex items-center">
              {renderVisibilityAction(
                t('Model.showAll'),
                <EyeOutlined />,
                () => showGroupModels(activeDraftGroup.classification_id),
              )}
              {renderVisibilityAction(
                t('Model.hideAll'),
                <EyeInvisibleOutlined />,
                () => hideGroupModels(activeDraftGroup.classification_id),
              )}
            </span>
          ) : null}
        </span>
      ),
      key: 'is_visible',
      width: 108,
      onCell: compactTableBodyCell,
      render: (_: unknown, __: DraftClassification['models'][number], index: number) => (
        <Switch
          size="small"
          checked={draftLayout[selectedIndex]?.models[index]?.is_visible}
          onChange={() => toggleModelVisible(selectedIndex, index)}
        />
      ),
    },
  ];

  return (
    <div className={assetManageStyle.container}>
      <ListPageHeader
        title={t('Model.title')}
        description={t('Model.message')}
        filters={(
          <KeywordSearch
            allowClear
            className="w-60"
            placeholder={t('Model.searchModelPlaceholder')}
            aria-label={t('Model.searchModelPlaceholder')}
            onSearch={onSearch}
          />
        )}
        actions={(
          <>
            {showConfigButtons && (
              <ManageToolbar
                manageMode={manageMode}
                dirty={layoutDirty}
                saving={savingLayout}
                onEnter={() => setManageMode(true)}
                onCancel={handleCancelLayout}
                onSave={handleSaveLayout}
              />
            )}
            {showConfigButtons ? (
              <Dropdown
                menu={{
                  items: [
                    {
                      key: 'publicEnumLibrary',
                      icon: <SettingOutlined />,
                      label: t('PublicEnumLibrary.manage'),
                      onClick: showPublicEnumLibraryModal,
                    },
                    {
                      key: 'exportConfig',
                      icon: <DownloadOutlined />,
                      label: t('Model.exportModelConfig'),
                      onClick: handleExportConfig,
                    },
                    {
                      key: 'importConfig',
                      icon: <UploadOutlined />,
                      label: t('Model.importModelConfig'),
                      onClick: showImportModelConfigModal,
                    },
                  ] as MenuProps['items'],
                }}
                placement="bottomRight"
              >
                <Button icon={<DownOutlined />} iconPosition="end">
                  {t('seeMore')}
                </Button>
              </Dropdown>
            ) : (
              <Button
                icon={<SettingOutlined />}
                onClick={showPublicEnumLibraryModal}
              >
                {t('PublicEnumLibrary.manage')}
              </Button>
            )}
            <PermissionButton permission="Add Group" onClick={() => showGroupModal('add')}>
              {t('Model.addGroup')}
            </PermissionButton>
            <PermissionButton permission="Add Model" type="primary" icon={<PlusOutlined />} onClick={() => showModelModal('add')}>
              {t('common.new')}
            </PermissionButton>
          </>
        )}
      />
      <div className={assetManageStyle.modelSetting}>
        {manageMode ? (
          loading ? (
            <CardGridSkeleton className="grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 2xl:grid-cols-5" />
          ) : loadError ? (
            <Alert
              type="error"
              showIcon
              message={t('common.loadFailed')}
              action={(
                <Button size="small" onClick={() => setLayoutReloadKey((key) => key + 1)}>
                  {t('common.retry')}
                </Button>
              )}
            />
          ) : (
            <div className={`${assetManageStyle.managementLayout} mt-3`}>
              {/* 左栏：分类（可拖拽 + 选中 + 可见性），独立滚动 */}
              <ResizableSidebar
                storageKey="cmdb.assetManage.classification.width"
                collapseStorageKey="cmdb.assetManage.classification.collapsed"
                defaultWidth={240}
                minWidth={180}
                maxWidth={480}
              >
              <div className={assetManageStyle.managementSidebar}>
                <SidebarToolbar className="mb-1 shrink-0 border-b border-solid border-[var(--color-border-1)] bg-[var(--color-bg)] pb-1">
                  <div className="flex items-center justify-end">
                    {renderVisibilityAction(t('Model.showAll'), <EyeOutlined />, showAllGroups)}
                    {renderVisibilityAction(t('Model.hideAll'), <EyeInvisibleOutlined />, hideAllGroups)}
                  </div>
                </SidebarToolbar>
                <div className="min-h-0 flex-1 overflow-y-auto pr-2">
                <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={handleGroupDragEnd}>
                  <SortableContext items={draftLayout.map(g => g.classification_id)} strategy={verticalListSortingStrategy}>
                    <ul className="m-0 list-none p-0">
                      {draftLayout.map((group, gi) => (
                        <SortableItem key={group.classification_id} id={group.classification_id} index={gi}>
                          <div
                            onClick={() => setSelectedClassificationId(group.classification_id)}
                            className={`${assetManageStyle.managementGroupRow} min-h-9 px-2 py-[5px] text-[14px] font-[400] leading-[20px]`}
                            style={{
                              opacity: group.is_visible ? 1 : 0.5,
                              ...(group.classification_id === selectedClassificationId
                                ? {
                                  borderColor: 'transparent',
                                  background: 'var(--color-bg-active)',
                                  color: 'var(--color-primary)',
                                }
                                : {}),
                            }}
                          >
                            <span className="flex min-w-0 flex-1 items-center">
                              <HolderOutlined className="mr-1 flex-shrink-0 cursor-move text-[12px] text-current opacity-50" />
                              <span
                                className={`min-w-0 truncate text-current ${
                                  group.classification_id === selectedClassificationId
                                    ? 'font-[500]'
                                    : 'font-[400]'
                                }`}
                              >
                                {group.classification_name}
                              </span>
                              <span className="flex-shrink-0 text-[12px] font-[400] leading-[18px] text-current opacity-70 [font-variant-numeric:tabular-nums]">
                                （{group.models.length}）
                              </span>
                            </span>
                            <Tooltip title={group.is_visible ? (t('common.hide') || '隐藏') : (t('common.show') || '显示')}>
                              <span
                                className="ml-[4px] inline-flex h-[24px] w-[24px] flex-shrink-0 items-center justify-center text-[13px] text-[var(--color-text-3)]"
                                onClick={(e) => { e.stopPropagation(); toggleGroupVisible(gi); }}
                              >
                                {group.is_visible ? <EyeOutlined /> : <EyeInvisibleOutlined />}
                              </span>
                            </Tooltip>
                          </div>
                        </SortableItem>
                      ))}
                    </ul>
                  </SortableContext>
                </DndContext>
                </div>
              </div>
              </ResizableSidebar>
              {/* 右栏：选中分类下的模型，表格自身独立滚动 */}
              <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-x-hidden overflow-y-auto bg-[var(--color-bg)] p-4 text-[var(--color-text-3)] [&_.ant-table-tbody>tr>td]:!text-[14px] [&_.ant-table-tbody>tr>td]:!font-normal">
                {activeDraftGroup ? (
                  <CustomTable
                    size="small"
                    rowKey="model_id"
                    pagination={false}
                    columns={manageModelColumns}
                    dataSource={activeDraftGroup.models}
                    rowDraggable={true}
                    onRowDragEnd={(newData) => handleModelRowDragEnd(newData as DraftClassification['models'])}
                  />
                ) : (
                  <StandardEmptyState fill description={t('Model.selectClassification')} />
                )}
              </div>
            </div>
          )
        ) : loading ? (
          <CardGridSkeleton className="grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 2xl:grid-cols-5" />
        ) : loadError ? (
          <Alert
            type="error"
            showIcon
            message={t('common.loadFailed')}
            action={(
              <Button size="small" onClick={() => void getModelGroup()}>
                {t('common.retry')}
              </Button>
            )}
          />
        ) : (
            <div className={assetManageStyle.modelCardsScroll}>
              {modelGroup.length ? (
                modelGroup.map(item => {
                  const isCollapsed = collapsedGroupIds.has(
                    item.classification_id
                  );
                  const groupContentId = `model-group-${item.classification_id}`;
                  return (
                    <div
                      className={assetManageStyle.modelGroup}
                      key={item.classification_id}
                    >
                      <div className={assetManageStyle.groupTitle}>
                        <button
                          type="button"
                          className={assetManageStyle.groupToggle}
                          aria-expanded={!isCollapsed}
                          aria-controls={groupContentId}
                          onClick={() =>
                            toggleModelGroup(item.classification_id)
                          }
                        >
                          <CaretRightFilled
                            aria-hidden="true"
                            className={`${assetManageStyle.groupChevron} ${
                              isCollapsed
                                ? ''
                                : assetManageStyle.groupChevronExpanded
                            }`}
                          />
                          <span className={assetManageStyle.groupName}>
                            {item.classification_name}
                          </span>
                          <span className={assetManageStyle.groupCount}>
                            （{item.count}）
                          </span>
                        </button>
                        <div className={assetManageStyle.groupOperate}>
                          <PermissionWrapper
                            requiredPermissions={['Edit Group']}
                            instPermissions={item.permission}
                          >
                            <Button
                              type="text"
                              size="small"
                              className={assetManageStyle.groupAction}
                              aria-label={t('common.edit')}
                              icon={<EditTwoTone aria-hidden="true" />}
                              onClick={() => showGroupModal('edit', item)}
                            />
                          </PermissionWrapper>

                          {!item.is_pre && !item.list.length && (
                            <PermissionWrapper
                              requiredPermissions={['Delete Group']}
                              instPermissions={item.permission}
                            >
                              <Button
                                type="text"
                                size="small"
                                className={assetManageStyle.groupAction}
                                aria-label={t('common.delete')}
                                icon={<DeleteTwoTone aria-hidden="true" />}
                                onClick={() => showDeleteConfirm(item)}
                              />
                            </PermissionWrapper>
                          )}
                        </div>
                      </div>
                      {!isCollapsed && (
                        <ul
                          id={groupContentId}
                          className={assetManageStyle.modelList}
                        >
                          {item.list.map((model) => (
                            <li
                              className={assetManageStyle.modelListItem}
                              key={model.model_id}
                            >
                              <div
                                className={assetManageStyle.leftSide}
                                onClick={() =>
                                  linkToDetail({
                                    ...model,
                                    classification_id: item.classification_id,
                                  })
                                }
                              >
                                <div className={assetManageStyle.modelIcon}>
                                  <ModelIcon
                                    icon={model.icn}
                                    modelId={model.model_id}
                                    className={assetManageStyle.modelImage}
                                    alt={t('picture')}
                                    width={32}
                                    height={32}
                                  />
                                </div>
                                <div className={assetManageStyle.modelMeta}>
                                  <div className="flex min-w-0 items-center gap-1.5">
                                    <EllipsisWithTooltip
                                      text={model.model_name}
                                      className={assetManageStyle.modelName}
                                    />
                                    <SourceOriginBadge
                                      kind={model.is_pre ? 'builtin' : 'custom'}
                                      className="h-5 shrink-0 px-1.5 text-[11px] leading-5"
                                    />
                                  </div>
                                  <span className={assetManageStyle.modelId}>
                                    {model.model_id}
                                  </span>
                                </div>
                              </div>
                              {/* 复制按钮 */}
                              <PermissionWrapper
                                requiredPermissions={['Add Model']}
                                instPermissions={model.permission}
                              >
                                <div className={assetManageStyle.copyButton}>
                                  <Tooltip title={t('Model.copyModel')}>
                                    <Button
                                      type="primary"
                                      shape="circle"
                                      size="small"
                                      aria-label={t('Model.copyModel')}
                                      icon={<CopyOutlined aria-hidden="true" />}
                                      onClick={(e) =>
                                        handleCopyClick(e, model)
                                      }
                                    />
                                  </Tooltip>
                                </div>
                              </PermissionWrapper>
                              <button
                                type="button"
                                className={assetManageStyle.rightSide}
                                onClick={() => linkToInstList(model)}
                              >
                                <SwitcherOutlined aria-hidden="true" />
                                <span>{model.count}</span>
                              </button>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  );
                })
              ) : (
                <StandardEmptyState fill description={searchText.trim() ? t('Model.noMatchingModels') : t('common.noData')} />
              )}
            </div>
        )}
      </div>
      <GroupModal ref={groupRef} onSuccess={updateGroupList} />
      <ModelModal
        ref={modelRef}
        modelGroupList={groupList}
        onSuccess={updateModelList}
      />
      <CopyModelModal
        ref={copyModelRef}
        modelGroupList={groupList}
        onSuccess={updateModelList}
      />
      <PublicEnumLibraryModal ref={publicEnumLibraryRef} />
      <ImportModelConfigModal ref={importModelConfigRef} onSuccess={updateModelList} />
      <ExportModelConfigModal ref={exportModelConfigRef} modelGroup={rawModelGroup} />
    </div>
  );
};

export default AssetManage;
