'use client';

import React, {
  useState,
  useMemo,
  useEffect,
  forwardRef,
  useImperativeHandle,
} from 'react';
import Icon from '@/components/icon';
import GroupTreeSelect from '@/components/group-tree-select';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import PermissionWrapper from '@/components/permission';
import MoreActionsDropdown from '@/components/more-actions-dropdown';
import type { MoreActionsDropdownItem } from '@/components/more-actions-dropdown';
import useBtnPermissions from '@/hooks/usePermissions';
import type { DataNode } from 'antd/lib/tree';
import {
  Button,
  Form,
  Input,
  message,
  Modal,
  Segmented,
  Spin,
  Tree,
} from 'antd';
import CompactEmptyState from '@/components/compact-empty-state';
import KeywordSearch from '@/components/keyword-search';
import { useTranslation } from '@/utils/i18n';
import { useSearchParams } from 'next/navigation';
import { useDirectoryApi } from '@/app/ops-analysis/api/index';
import { useUserInfoContext } from '@/context/userInfo';
import { useOperableGroupTree } from '@/hooks/useOperableGroupTree';
import { convertGroupTreeToTreeSelectData } from '@/utils/index';
import { ExportModal, ImportModal, ImportUpdateModal } from './importExport';
import type { ImportUpdateResponse } from '@/app/ops-analysis/api/importExport';
import { canvasSelectionAfterImportUpdate } from '@/app/ops-analysis/utils/canvasImportUpdate';
import CopyCanvasModal from './copyCanvasModal';
import { ObjectType } from '@/app/ops-analysis/api/importExport';
import { buildDefaultScreenViewSets } from '@/app/ops-analysis/(pages)/view/screen/utils/viewport';
import {
  useNetworkTopologyApi,
} from '@/app/ops-analysis/api/networkTopology';
import {
  CANVAS_TYPES,
  getCanvasTypeMeta,
  isCanvasType,
  type CanvasType,
} from '@/app/ops-analysis/constants/canvasTypes';
import {
  buildDirectoryEditPayload,
  collectDirectoryChainGroupIds,
  collectDirectoryExpandKeys,
  filterGroupTreeByAllowedIds,
  getSidebarCanvasMenuKeys,
  isBuiltinCanvasGroupEditable,
  isBuiltinDirectory,
  retainAllowedGroupIds,
  shouldShowCanvasCopyAction,
} from '@/app/ops-analysis/utils/canvasDirectoryCopy';
import {
  SidebarProps,
  SidebarRef,
  DirItem,
  ModalAction,
  DirectoryType,
  FormValues,
  ItemData,
} from '@/app/ops-analysis/types';
import {
  PlusOutlined,
  BarChartOutlined,
  FolderOutlined,
  ApartmentOutlined,
  DesktopOutlined,
  FileTextOutlined,
  CheckOutlined,
  BranchesOutlined,
} from '@ant-design/icons';
import { resolveSidebarTreeSelection } from '@/app/ops-analysis/utils/sidebarSelection';
import {
  useHomepagePreference,
} from '@/app/ops-analysis/context/homepagePreference';
import {
  homepageDirectoryActionKeys,
  homepageDirectoryLoadingPlaceholderKeys,
  type HomepageDirectoryActionKey,
} from '@/app/ops-analysis/utils/homepageDirectoryActions';
import CarouselList from '@/app/ops-analysis/components/carousel/carouselList';
import AddToCarouselModal from '@/app/ops-analysis/components/carousel/addToCarouselModal';
import CarouselInfoModal from '@/app/ops-analysis/components/carousel/carouselInfoModal';
import type { CarouselSummary } from '@/app/ops-analysis/types/carousel';

const Sidebar = forwardRef<SidebarRef, SidebarProps>(
  ({
    onSelect,
    onHydrateSelection,
    onDataUpdate,
    onCanvasContentReplaced,
    beforeImportUpdate,
    panel = 'directory',
    carouselId = null,
    carouselRefreshKey = 0,
    onPanelChange,
    onSelectCarousel,
    onAutoSelectCarousel,
    prepareCarouselLeave,
    hasUnsavedCarouselChanges,
    onCarouselCreated,
    onCarouselUpdated,
    onCarouselDeleted,
  }, ref) => {
    const [form] = Form.useForm();
    const selectedCanvasType = Form.useWatch('canvasType', form) as
      | CanvasType
      | undefined;
    const { t } = useTranslation();
    const searchParams = useSearchParams();
    const { selectedGroup } = useUserInfoContext();
    const groupTree = useOperableGroupTree();
    const { hasPermission } = useBtnPermissions();
    const networkTopologyApi = useNetworkTopologyApi();
    const [dirs, setDirs] = useState<DirItem[]>([]);
    const [loading, setLoading] = useState(false);
    const [submitLoading, setSubmitLoading] = useState(false);
    const [connectionTesting, setConnectionTesting] = useState(false);
    const [searchTerm, setSearchTerm] = useState('');
    const [carouselInfoOpen, setCarouselInfoOpen] = useState(false);
    const [carouselInfoTarget, setCarouselInfoTarget] = useState<CarouselSummary | null>(null);
    const [modalVisible, setModalVisible] = useState(false);
    const [modalTitle, setModalTitle] = useState('');
    const [modalAction, setModalAction] = useState<ModalAction>('addRoot');
    const [newItemType, setNewItemType] = useState<DirectoryType>('directory');
    const [expandedKeys, setExpandedKeys] = useState<React.Key[]>([]);
    const [selectedKeys, setSelectedKeys] = useState<React.Key[]>([]);
    const { getDirectoryTree, createItem, updateItem, deleteItem, copyItem } =
      useDirectoryApi();
    const {
      state: homepageState,
      isLoading: homepageStateLoading,
      applyPersonal,
      applyGlobal,
    } = useHomepagePreference();
    const [currentDir, setCurrentDir] = useState<DirItem | null>(null);
    const [carouselTarget, setCarouselTarget] = useState<{
      resourceType: CanvasType;
      canvasId: number;
    } | null>(null);
    const [groupScopeDirectoryId, setGroupScopeDirectoryId] = useState<
      number | string | null
    >(null);
    const [exportModalVisible, setExportModalVisible] = useState(false);
    const [exportItem, setExportItem] = useState<DirItem | null>(null);
    const [importModalVisible, setImportModalVisible] = useState(false);
    const [importTargetDir, setImportTargetDir] = useState<DirItem | null>(null);
    const [importUpdateItem, setImportUpdateItem] = useState<DirItem | null>(null);
    const [copyModalVisible, setCopyModalVisible] = useState(false);
    const [copySource, setCopySource] = useState<DirItem | null>(null);
    const [copySubmitting, setCopySubmitting] = useState(false);
    const activeCanvasType =
      selectedCanvasType || (isCanvasType(newItemType) ? newItemType : undefined);
    const isCreatingCanvas = modalAction !== 'edit' && isCanvasType(newItemType);
    const showNetworkTopologyConnectionTest =
      (isCreatingCanvas || modalAction === 'edit') &&
      activeCanvasType === 'networkTopology';
    const builtinIdentityLocked =
      modalAction === 'edit' &&
      (isBuiltinDirectory(currentDir) || isBuiltinCanvasGroupEditable(currentDir));
    const builtinCanvasGroupTree =
      modalAction === 'edit' && isBuiltinCanvasGroupEditable(currentDir)
        ? filterGroupTreeByAllowedIds(
          convertGroupTreeToTreeSelectData(groupTree || []),
          collectDirectoryChainGroupIds(dirs, groupScopeDirectoryId),
        )
        : undefined;

    useImperativeHandle(
      ref,
      () => ({
        clearSelection: () => {
          setSelectedKeys([]);
        },
        setSelectedKeys: (keys: React.Key[]) => {
          setSelectedKeys(keys);
        },
      }),
      []
    );

    const autoExpandAll = (
      items: DirItem[],
      keys: React.Key[] = []
    ): React.Key[] => {
      items.forEach((item) => {
        keys.push(item.id);
        if (item.children) {
          autoExpandAll(item.children, keys);
        }
      });
      return keys;
    };

    const showModal = (
      action: ModalAction,
      title: string,
      defaultValue = '',
      dir: DirItem | null = null,
      itemType: DirectoryType = 'directory',
      options?: {
        scopeDirectoryId?: number | string | null;
        groups?: number[];
      },
    ) => {
      setModalAction(action);
      setModalTitle(title);
      setGroupScopeDirectoryId(
        action === 'edit' && isBuiltinCanvasGroupEditable(dir)
          ? (options?.scopeDirectoryId ?? null)
          : null,
      );

      const initialGroups =
        options?.groups ??
        (action === 'edit'
          ? dir?.groups || []
          : action === 'addChild'
            ? dir?.groups || []
            : []);
      const formData: any = {
        name: defaultValue,
        desc: action === 'edit' && dir ? dir.desc : '',
        groups: initialGroups,
        canvasType: isCanvasType(itemType) ? itemType : undefined,
        // 编辑网络拓扑时用占位符 `******` 兜底展示;若用户输入新 token 才覆盖。
        baseUrl: '',
        token: '',
      };

      form.setFieldsValue(formData);

      // 如果是新增操作且没有默认 groups，则设置为当前用户选中的分组
      if (action !== 'edit' && selectedGroup && !formData.groups?.length) {
        form.setFieldValue('groups', [selectedGroup.id]);
      }

      setCurrentDir(dir);
      setNewItemType(itemType);
      setModalVisible(true);

      // 编辑网络拓扑时拉详情填充 baseUrl/token_set(token 永远不返回明文)。
      if (
        action === 'edit' &&
        itemType === 'networkTopology' &&
        dir?.data_id
      ) {
        networkTopologyApi
          .getNetworkTopologyDetail(dir.data_id)
          .then((detail) => {
            form.setFieldsValue({
              baseUrl: detail.base_url ?? '',
              // 已配置 token 时显示占位符;空字符串表示未配置。
              token: detail.token_set ? '******' : '',
            });
          })
          .catch(() => undefined);
      }
    };

    const handleSubmit = async (values: FormValues) => {
      setSubmitLoading(true);
      try {
        const targetItemType =
          modalAction === 'edit'
            ? newItemType
            : isCanvasType(values.canvasType)
              ? values.canvasType
              : newItemType;

        if (modalAction === 'edit') {
          if (!currentDir) return;
          const updateData = buildDirectoryEditPayload(currentDir, {
            name: values.name,
            desc: values.desc,
            groups: values.groups,
          });
          // 网络拓扑编辑:支持改 base_url + 重置 token。
          // 占位符 `******` 或空串都表示不修改 token,后端会保留旧值。
          if (targetItemType === 'networkTopology' && !isBuiltinDirectory(currentDir)) {
            if (values.baseUrl) updateData.base_url = values.baseUrl;
            if (values.token && values.token !== '******') {
              updateData.token = values.token;
            }
          }
          await updateItem(newItemType, currentDir.data_id, updateData);
          if (onDataUpdate) {
            const updatedItem = {
              ...currentDir,
              name: builtinIdentityLocked ? currentDir.name : values.name,
              desc: builtinIdentityLocked ? currentDir.desc : values.desc,
              groups: values.groups,
            };
            onDataUpdate(updatedItem);
          }
        } else {
          const itemData: ItemData = {
            name: values.name,
            desc: values.desc,
            groups: values.groups,
          };
          if (targetItemType === 'screen') {
            itemData.view_sets = buildDefaultScreenViewSets();
          }
          if (targetItemType === 'networkTopology') {
            itemData.base_url = values.baseUrl;
            itemData.token = values.token;
          }
          if (modalAction === 'addChild' && currentDir?.data_id) {
            if (isCanvasType(targetItemType)) {
              itemData.directory = parseInt(currentDir.data_id, 10);
            } else if (targetItemType === 'directory') {
              itemData.parent = parseInt(currentDir.data_id, 10);
            }
          } else if (targetItemType === 'directory') {
            itemData.parent = null;
          }
          await createItem(targetItemType, itemData);
        }
        handleModalCancel();
        await loadDirectories();
      } catch (error) {
        console.error('Failed to handle form submission:', error);
      } finally {
        setSubmitLoading(false);
      }
    };

    const handleModalOk = async () => {
      let values;
      try {
        values = await form.validateFields();
      } catch {
        return;
      }
      try {
        await handleSubmit(values);
      } catch (error) {
        console.error('Modal action failed:', error);
      }
    };

    const handleTestNetworkConnection = async () => {
      const isEditNetworkTopology =
        modalAction === 'edit' &&
        newItemType === 'networkTopology' &&
        Boolean(currentDir?.data_id);

      try {
        const values = await form.validateFields(['baseUrl', 'token']);
        const baseUrl = typeof values.baseUrl === 'string' ? values.baseUrl.trim() : '';
        const token = typeof values.token === 'string' ? values.token.trim() : '';

        setConnectionTesting(true);
        if (isEditNetworkTopology && currentDir?.data_id) {
          const payload: { base_url?: string; token?: string } = {};
          if (baseUrl) payload.base_url = baseUrl;
          if (token && token !== '******') payload.token = token;
          await networkTopologyApi.testSavedConnection(currentDir.data_id, payload);
        } else {
          await networkTopologyApi.testConnection({
            base_url: baseUrl,
            token,
          });
        }
        message.success(t('opsAnalysisSidebar.connectionTestSuccess'));
      } catch (error) {
        const maybeValidationError = error as { errorFields?: unknown[] };
        if (!maybeValidationError?.errorFields) {
          console.error('Network topology connection test failed:', error);
          message.error(t('opsAnalysisSidebar.connectionTestFailed'));
        }
      } finally {
        setConnectionTesting(false);
      }
    };

    const handleModalCancel = () => {
      setModalVisible(false);
      form.resetFields();
      setCurrentDir(null);
      setGroupScopeDirectoryId(null);
      setConnectionTesting(false);
    };

    const handleSearch = (value: string) => setSearchTerm(value);

    const handleDelete = (item: DirItem) => {
      Modal.confirm({
        title: t('common.delConfirm'),
        content: t('common.delConfirmCxt'),
        okText: t('common.confirm'),
        cancelText: t('common.cancel'),
        okButtonProps: { danger: true },
        centered: true,
        onOk: async () => {
          try {
            await deleteItem(item.type, item.data_id);
            loadDirectories();
          } catch (error) {
            console.error('Failed to delete directory:', error);
          }
        },
      });
    };

    const mapTypeToObjectType = (type: DirectoryType): ObjectType | null => {
      return getCanvasTypeMeta(type)?.objectType || null;
    };

    const handleExport = (item: DirItem) => {
      setExportItem(item);
      setExportModalVisible(true);
    };

    const handleImport = (dir: DirItem) => {
      setImportTargetDir(dir);
      setImportModalVisible(true);
    };

    const handleCopy = (item: DirItem) => {
      if (!hasPermission(['AddChart'])) return;
      setCopySource(item);
      setCopyModalVisible(true);
    };

    const handleCopyCancel = () => {
      setCopyModalVisible(false);
      setCopySource(null);
    };

    const handleCopySubmit = async (values: {
      directory: number;
      groups: number[];
    }) => {
      if (!copySource || !isCanvasType(copySource.type)) return;
      setCopySubmitting(true);
      try {
        const copied = await copyItem(copySource.type, copySource.data_id, values);
        const copiedName =
          copied && typeof copied === 'object' && 'name' in copied
            ? String((copied as { name?: string }).name || '')
            : '';
        message.success(
          t('opsAnalysisSidebar.copySuccess', '已复制为 {name}', {
            name: copiedName || copySource.name,
          }),
        );
        handleCopyCancel();
        await loadDirectories({ expandDirectoryId: values.directory });
      } catch (error) {
        console.error('Failed to copy canvas:', error);
      } finally {
        setCopySubmitting(false);
      }
    };

    const getDirectoryIcon = (type: DirectoryType) => {
      const meta = getCanvasTypeMeta(type);
      if (!meta) {
        return type === 'directory' ? <FolderOutlined className="mr-1" /> : '';
      }

      const className = 'mr-1 text-sm';
      const iconMap = {
        dashboard: <BarChartOutlined className={`${className} text-purple-600`} />,
        topology: <Icon type="tuoputu" className="mr-1" />,
        architecture: <ApartmentOutlined className={`${className} text-green-600`} />,
        screen: <DesktopOutlined className={`${className} text-cyan-600`} />,
        report: <FileTextOutlined className={`${className} text-orange-600`} />,
        networkTopology: <BranchesOutlined className={`${className} text-blue-600`} />,
      };
      return iconMap[meta.icon];
    };

    const renderCanvasTypeIcon = (type: CanvasType) => {
      const className = 'text-base';
      const iconMap = {
        dashboard: <BarChartOutlined className={`${className} text-purple-600`} />,
        topology: <Icon type="tuoputu" className={`${className} text-blue-600`} />,
        architecture: <ApartmentOutlined className={`${className} text-green-600`} />,
        screen: <DesktopOutlined className={`${className} text-cyan-600`} />,
        report: <FileTextOutlined className={`${className} text-orange-600`} />,
        networkTopology: <BranchesOutlined className={`${className} text-blue-600`} />,
      };
      return iconMap[type];
    };

    const hasChildren = (item: DirItem): boolean => {
      if (!item.children || item.children.length === 0) {
        return false;
      }

      return item.children.some(
        (child) =>
          isCanvasType(child.type) ||
          (child.type === 'directory' && hasChildren(child))
      );
    };

    const applyHomepageAction = async (item: DirItem, key: HomepageDirectoryActionKey) => {
      const dashboardId = Number(item.data_id);
      try {
        if (key === 'setPersonal') {
          await applyPersonal({ action: 'set', dashboard_id: dashboardId });
          message.success(t('opsHomepage.setPersonalSuccess'));
          return;
        }
        if (key === 'clearPersonal') {
          await applyPersonal({ action: 'clear' });
          message.success(t('opsHomepage.clearPersonalSuccess'));
          return;
        }
        if (key === 'setGlobal') {
          await applyGlobal({ action: 'set', dashboard_id: dashboardId });
          message.success(t('opsHomepage.setGlobalSuccess'));
          return;
        }
        await applyGlobal({ action: 'restore' });
        message.success(t('opsHomepage.restoreGlobalSuccess'));
      } catch {
        // 请求层已经提示失败，设置首页后不跳转。
      }
    };

    const withHomepageActions = (
      item: DirItem,
      items: MoreActionsDropdownItem[],
    ): MoreActionsDropdownItem[] => {
      const labels: Record<HomepageDirectoryActionKey, string> = {
        setPersonal: t('opsHomepage.setPersonal'),
        clearPersonal: t('opsHomepage.clearPersonal'),
        setGlobal: t('opsHomepage.setGlobal'),
        restoreGlobal: t('opsHomepage.restoreGlobal'),
      };
      if (homepageStateLoading) {
        const placeholders = homepageDirectoryLoadingPlaceholderKeys(item);
        if (!placeholders.length) {
          return items;
        }
        return [
          ...items,
          ...placeholders.map((key) => ({
            key: `homepage-${key}-loading`,
            label: labels[key],
            disabled: true,
          })),
        ];
      }
      const keys = homepageDirectoryActionKeys(item, homepageState);
      if (!keys.length) {
        return items;
      }
      return [
        ...items,
        ...keys.map((key) => ({
          key: `homepage-${key}`,
          label: labels[key],
          onClick: () => {
            void applyHomepageAction(item, key);
          },
        })),
      ];
    };

    const menuItemsFor = (
      item: DirItem,
      parentId: string | null = null,
      parentItem: DirItem | null = null,
    ): MoreActionsDropdownItem[] => {
      const isRoot = parentId === null;
      const isGroup = item.type === 'directory';
      const canDelete = item.type !== 'directory' || !hasChildren(item);
      const isBuiltIn = !!item.is_build_in;
      const isCatalogue = item.type === 'directory';
      const editPermission = isCatalogue ? 'EditCatalogue' : 'EditChart';
      const deletePermission = isCatalogue ? 'DeleteCatalogue' : 'DeleteChart';

      const copyAction: MoreActionsDropdownItem = {
        key: 'copy',
        label: t('common.copy'),
        permission: 'AddChart',
        onClick: () => handleCopy(item),
      };
      const exportAction: MoreActionsDropdownItem = {
        key: 'export',
        label: t('opsAnalysisSidebar.exportYaml'),
        onClick: () => handleExport(item),
      };
      const importUpdateAction: MoreActionsDropdownItem = {
        key: 'importUpdate',
        label: t('opsAnalysisSidebar.importUpdate'),
        permission: 'EditChart',
        onClick: () => {
          if (!hasPermission(['EditChart'])) return;
          setImportUpdateItem(item);
        },
      };
      const showResourceActions = shouldShowCanvasCopyAction(item);

      // 内置目录与五种内置画布：有目录编辑权时可改所属组织；内容与删除仍只读。
      if (isBuiltIn) {
        if (isCatalogue) {
          return withHomepageActions(item, [
            {
              key: 'edit',
              label: t('common.edit'),
              permission: 'EditCatalogue',
              onClick: () => {
                if (!hasPermission(['EditCatalogue'])) return;
                showModal(
                  'edit',
                  t('opsAnalysisSidebar.editGroup'),
                  item.name,
                  item,
                  'directory',
                );
              },
            },
          ]);
        }
        const menuKeys = getSidebarCanvasMenuKeys(item, {
          canEditCatalogue: hasPermission(['EditCatalogue']),
        });
        const parentDirectoryId =
          parentItem?.type === 'directory' ? parentItem.data_id : null;
        const builtinCanvasActions: MoreActionsDropdownItem[] = [];
        if (menuKeys.includes('editGroup')) {
          builtinCanvasActions.push({
            key: 'editGroup',
            label: t('opsAnalysisSidebar.editGroup'),
            onClick: () => {
              if (!hasPermission(['EditCatalogue'])) return;
              const allowedGroupIds = collectDirectoryChainGroupIds(
                dirs,
                parentDirectoryId,
              );
              showModal(
                'edit',
                t('opsAnalysisSidebar.editGroup'),
                item.name,
                item,
                item.type,
                {
                  scopeDirectoryId: parentDirectoryId,
                  groups: retainAllowedGroupIds(item.groups, allowedGroupIds),
                },
              );
            },
          });
        }
        if (menuKeys.includes('copy') && showResourceActions) {
          builtinCanvasActions.push(copyAction);
        }
        if (menuKeys.includes('export') && showResourceActions) {
          builtinCanvasActions.push(exportAction);
        }
        if (menuKeys.includes('edit')) {
          builtinCanvasActions.push({
            key: 'edit',
            label: t('common.edit'),
            disabled: true,
          });
        }
        if (menuKeys.includes('delete')) {
          builtinCanvasActions.push({
            key: 'delete',
            label: t('common.delete'),
            disabled: true,
          });
        }
        const builtinCarouselAction = addToCarouselAction(item);
        if (builtinCarouselAction) {
          builtinCanvasActions.push(builtinCarouselAction);
        }
        return withHomepageActions(item, builtinCanvasActions);
      }

      const items: MoreActionsDropdownItem[] = [];
      if (isGroup) {
        items.push(
          {
            key: 'add-canvas',
            label: t('opsAnalysisSidebar.addCanvas'),
            permission: 'AddChart',
            onClick: () => {
              if (!hasPermission(['AddChart'])) return;
              showModal(
                'addChild',
                t('opsAnalysisSidebar.addCanvas'),
                '',
                item,
                'dashboard',
              );
            },
          },
          {
            key: 'import',
            label: t('opsAnalysisSidebar.importYaml'),
            permission: 'AddChart',
            onClick: () => {
              if (!hasPermission(['AddChart'])) return;
              handleImport(item);
            },
          },
        );
      }
      if (isRoot) {
        items.push({
          key: 'addGroup',
          label: t('opsAnalysisSidebar.addGroup'),
          permission: 'AddCatalogue',
          onClick: () => {
            if (!hasPermission(['AddCatalogue'])) return;
            setNewItemType('directory');
            showModal(
              'addChild',
              t('opsAnalysisSidebar.addGroup'),
              '',
              item,
              'directory',
            );
          },
        });
      }
      items.push(
        {
          key: 'edit',
          label: t('common.edit'),
          permission: editPermission,
          onClick: () => {
            if (!hasPermission([editPermission])) return;
            showModal(
              'edit',
              item.type === 'directory'
                ? t('opsAnalysisSidebar.editGroup')
                : t(getCanvasTypeMeta(item.type)?.editLabelKey || 'common.edit'),
              item.name,
              item,
              item.type,
            );
          },
        },
        {
          key: 'delete',
          label: t('common.delete'),
          permission: deletePermission,
          disabled: !canDelete,
          onClick: () => {
            if (!hasPermission([deletePermission])) return;
            handleDelete(item);
          },
        },
      );
      if (showResourceActions) {
        items.push(copyAction, exportAction, importUpdateAction);
      }
      const carouselAction = addToCarouselAction(item);
      if (carouselAction) {
        items.push(carouselAction);
      }
      return withHomepageActions(item, items);
    };

    const addToCarouselAction = (item: DirItem): MoreActionsDropdownItem | null => {
      if (!isCanvasType(item.type) || !hasPermission(['EditChart'])) {
        return null;
      }
      const resourceType = item.type;
      const canvasId = Number(item.data_id);
      if (!Number.isFinite(canvasId)) {
        return null;
      }
      return {
        key: 'addToCarousel',
        label: t('opsCarousel.addToCarousel'),
        onClick: () => setCarouselTarget({ resourceType, canvasId }),
      };
    };

    const buildTreeData = (
      items: DirItem[],
      parentId: string | null = null,
      parentItem: DirItem | null = null,
    ): DataNode[] =>
      items.map((item) => ({
        key: item.id,
        data: { type: item.type },
        selectable: item.type !== 'directory',
        title: (
          <span className="flex justify-between items-center w-full py-1">
            <span
              className={`flex items-center min-w-0 flex-1 ${item.type === 'directory' ? 'cursor-default' : 'cursor-pointer'}`}
            >
              {getDirectoryIcon(item.type)}
              <EllipsisWithTooltip
                className="max-w-[126px] whitespace-nowrap overflow-hidden text-ellipsis"
                text={item.name || '--'}
              />
              {isBuiltinDirectory(item) && (
                <span className="ml-1 text-[10px] text-[var(--color-text-4)]">({t('common.builtIn')})</span>
              )}
            </span>
            <MoreActionsDropdown
              items={menuItemsFor(item, parentId, parentItem)}
              placement="bottomLeft"
              stopPropagation
              labelAlign="start"
              buttonClassName="flex-shrink-0"
            />
          </span>
        ),
        children: item.children
          ? buildTreeData(item.children, item.id, item)
          : undefined,
      }));

    const filterDirRecursively = (
      items: DirItem[],
      term: string
    ): DirItem[] => {
      if (!term) return items;

      return items.reduce<DirItem[]>((filtered, item) => {
        const matchesName = item.name
          .toLowerCase()
          .includes(term.toLowerCase());
        const filteredChildren = item.children
          ? filterDirRecursively(item.children, term)
          : [];

        if (matchesName || filteredChildren.length > 0) {
          filtered.push({
            ...item,
            children:
              filteredChildren.length > 0 ? filteredChildren : undefined,
          });
        }

        return filtered;
      }, []);
    };

    const filteredDirs = useMemo(
      () => filterDirRecursively(dirs, searchTerm),
      [dirs, searchTerm]
    );

    useEffect(() => {
      if (!searchTerm) {
        setExpandedKeys(autoExpandAll(dirs));
      }
    }, [dirs]);

    useEffect(() => {
      if (searchTerm && filteredDirs.length > 0) {
        setExpandedKeys(autoExpandAll(filteredDirs));
      }
    }, [searchTerm, filteredDirs]);

    const findItemById = (
      items: DirItem[],
      id: string
    ): DirItem | undefined => {
      for (const item of items) {
        if (item.id === id) return item;
        if (item.children) {
          const found = findItemById(item.children, id);
          if (found) return found;
        }
      }
      return undefined;
    };

    // 根据data_id查找项目
    const findItemByDataId = (
      items: DirItem[],
      id: string
    ): DirItem | undefined => {
      for (const item of items) {
        if (item.id === id) return item;
        if (item.children) {
          const found = findItemByDataId(item.children, id);
          if (found) return found;
        }
      }
      return undefined;
    };

    // 根据URL参数选中对应项目
    const selectItemFromUrlParams = (items: DirItem[]) => {
      const urlType = searchParams.get('type');
      const urlId = searchParams.get('id');

      if (!urlType || !urlId) return;

      const item = findItemByDataId(items, urlId);
      if (
        item &&
        item.type === urlType &&
        isCanvasType(item.type)
      ) {
        setSelectedKeys([item.id]);
        const hydrate = panel === 'carousel' ? onHydrateSelection : onSelect;
        if (hydrate) {
          hydrate(item.type, item);
        }
      }
    };

    const loadDirectories = async (options?: { expandDirectoryId?: number }) => {
      try {
        setLoading(true);
        const data = await getDirectoryTree();
        setDirs(data);
        selectItemFromUrlParams(data);
        if (options?.expandDirectoryId != null) {
          const extraKeys = collectDirectoryExpandKeys(
            data,
            options.expandDirectoryId,
          );
          setExpandedKeys((keys) =>
            Array.from(new Set([...keys, ...extraKeys])),
          );
        }
      } catch (error) {
        console.error('Failed to load directories:', error);
      } finally {
        setLoading(false);
      }
    };

    useEffect(() => {
      loadDirectories();
    }, []);

    return (
      <div className="flex h-full min-h-0 flex-col p-4">
        <h3 className="text-base font-semibold mb-4">
          {t('opsAnalysisSidebar.title')}
        </h3>
        <Segmented
          block
          className="mb-4"
          value={panel}
          options={[
            { label: t('opsCarousel.directory'), value: 'directory' },
            { label: t('opsCarousel.carousel'), value: 'carousel' },
          ]}
          onChange={(value) => onPanelChange?.(value as 'directory' | 'carousel')}
        />
        <div className="flex items-center mb-4">
          <KeywordSearch
            size="small"
            placeholder={t('common.search')}
            allowClear
            className="w-full"
            onSearch={handleSearch}
          />
          {panel === 'carousel' ? (
            hasPermission(['AddChart']) ? (
              <Button
                type="primary"
                icon={<PlusOutlined />}
                className="ml-2"
                aria-label={t('opsCarousel.newList')}
                onClick={() => {
                  setCarouselInfoTarget(null);
                  setCarouselInfoOpen(true);
                }}
              />
            ) : null
          ) : (
            <PermissionWrapper requiredPermissions={['AddCatalogue']}>
              <Button
                type="primary"
                icon={<PlusOutlined />}
                className="ml-2"
                onClick={() =>
                  showModal('addRoot', t('opsAnalysisSidebar.addDir'))
                }
              />
            </PermissionWrapper>
          )}
        </div>

        <div className="min-h-0 flex-1 overflow-auto">
          {panel === 'carousel' ? (
            <CarouselList
              keyword={searchTerm}
              refreshKey={carouselRefreshKey}
              selectedId={carouselId}
              onSelect={(id) => onSelectCarousel?.(id)}
              onAutoSelect={onAutoSelectCarousel}
              onEditBasic={(carousel) => {
                setCarouselInfoTarget(carousel);
                setCarouselInfoOpen(true);
              }}
              hasUnsavedCarouselChanges={hasUnsavedCarouselChanges}
              onDeleted={(id) => onCarouselDeleted?.(id)}
            />
          ) : (
          <Spin spinning={loading}>
            {filteredDirs.length > 0 ? (
              <Tree
                key={searchTerm}
                blockNode
                treeData={buildTreeData(filteredDirs)}
                expandedKeys={expandedKeys}
                selectedKeys={selectedKeys}
                onExpand={(keys) => setExpandedKeys(keys)}
                onSelect={(selectedKeys, info) => {
                  const selection = resolveSidebarTreeSelection({
                    selectedKeys,
                    nodeKey: info.node.key,
                    selected: info.selected,
                  });
                  setSelectedKeys(selection.selectedKeys);
                  if (onSelect && selection.navigationKey) {
                    const item = findItemById(
                      filteredDirs,
                      selection.navigationKey,
                    );
                    if (item && item.type !== 'directory') {
                      onSelect(item.type, item);
                    }
                  }
                }}
                className="bg-transparent"
                style={{ overflow: 'hidden' }}
              />
            ) : (
              <CompactEmptyState description={t('common.noData')} />
            )}
          </Spin>
          )}
        </div>

        <CarouselInfoModal
          open={carouselInfoOpen}
          carousel={carouselInfoTarget}
          onClose={() => setCarouselInfoOpen(false)}
          beforeSubmit={prepareCarouselLeave}
          onCreated={(detail) => {
            onCarouselCreated?.(
              detail.id,
              (detail.items?.length ?? 0) === 0 && hasPermission(['EditChart']),
            );
          }}
          onUpdated={() => onCarouselUpdated?.()}
        />

        <Modal
          title={modalTitle}
          open={modalVisible}
          centered
          width={isCreatingCanvas ? 760 : 520}
          onCancel={handleModalCancel}
          footer={[
            showNetworkTopologyConnectionTest ? (
              <Button
                key="testConnection"
                onClick={handleTestNetworkConnection}
                loading={connectionTesting}
              >
                {t('opsAnalysisSidebar.testConnection')}
              </Button>
            ) : null,
            <Button key="cancel" onClick={handleModalCancel}>
              {t('common.cancel')}
            </Button>,
            <Button
              key="submit"
              type="primary"
              onClick={handleModalOk}
              loading={submitLoading}
            >
              {t('common.confirm')}
            </Button>,
          ]}
          styles={{
            body: {
              maxHeight: 'calc(100vh - 200px)',
              overflowY: 'auto',
            },
          }}
        >
          <Form
            form={form}
            className="mt-5"
            layout="vertical"
          >
            {isCreatingCanvas && (
              <Form.Item
                label={t('opsAnalysisSidebar.canvasType')}
                required
              >
                <Form.Item
                  name="canvasType"
                  noStyle
                  rules={[{ required: true, message: t('common.selectMsg') }]}
                >
                  <Input type="hidden" />
                </Form.Item>
                <div
                  role="radiogroup"
                  aria-label={t('opsAnalysisSidebar.canvasType')}
                  className="grid grid-cols-1 gap-2 sm:grid-cols-2 md:grid-cols-3"
                >
                  {CANVAS_TYPES.map((canvasType) => {
                    const meta = getCanvasTypeMeta(canvasType)!;
                    const selected = activeCanvasType === canvasType;

                    return (
                      <button
                        key={canvasType}
                        type="button"
                        role="radio"
                        aria-checked={selected}
                        onClick={() => {
                          form.setFieldValue('canvasType', canvasType);
                          form.validateFields(['canvasType']).catch(() => undefined);
                          setNewItemType(canvasType);
                        }}
                        className={`group relative flex min-h-[104px] w-full cursor-pointer overflow-hidden rounded-md border px-3 py-3 text-left transition-all focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-primary)] focus-visible:ring-offset-2 ${
                          selected
                            ? 'border-[var(--color-primary)] bg-[color-mix(in_srgb,var(--color-primary)_8%,var(--color-bg))] shadow-[0_2px_8px_color-mix(in_srgb,var(--color-primary)_12%,transparent)]'
                            : 'border-[var(--color-border-1)] bg-[var(--color-bg)] hover:border-[var(--color-primary)] hover:bg-[var(--color-fill-1)]'
                        }`}
                      >
                        <span
                          aria-hidden="true"
                          className={`absolute right-3 top-3 flex h-5 w-5 items-center justify-center rounded-full text-[10px] transition-all ${
                            selected
                              ? 'scale-100 bg-[var(--color-primary)] text-white opacity-100 shadow-sm'
                              : 'scale-90 bg-[var(--color-fill-2)] text-transparent opacity-0'
                          }`}
                        >
                          <CheckOutlined />
                        </span>
                        <span className="block min-w-0 pr-6">
                          <span className="flex items-center gap-2.5">
                            <span
                              className={`flex h-8 w-8 flex-none items-center justify-center rounded-md border transition-colors ${
                                selected
                                  ? 'border-[color-mix(in_srgb,var(--color-primary)_24%,var(--color-border-1))] bg-[var(--color-bg)] shadow-sm'
                                  : 'border-[var(--color-border-1)] bg-[var(--color-fill-1)] group-hover:border-[color-mix(in_srgb,var(--color-primary)_24%,var(--color-border-1))] group-hover:bg-[var(--color-bg)]'
                              }`}
                            >
                              {renderCanvasTypeIcon(canvasType)}
                            </span>
                            <span
                              className={`block text-sm font-semibold ${
                                selected ? 'text-[var(--color-primary)]' : 'text-[var(--color-text-1)]'
                              }`}
                            >
                              {t(meta.nameKey)}
                            </span>
                          </span>
                          <span
                            className={`mt-2 block text-xs leading-5 ${
                              selected ? 'text-[var(--color-text-2)]' : 'text-[var(--color-text-3)]'
                            }`}
                          >
                            {t(meta.descriptionKey)}
                          </span>
                        </span>
                      </button>
                    );
                  })}
                </div>
              </Form.Item>
            )}
            <Form.Item
              name="name"
              label={t('opsAnalysisSidebar.nameLabel')}
              rules={[{ required: true, message: t('common.inputMsg') }]}
            >
              <Input
                placeholder={t('opsAnalysisSidebar.inputPlaceholder')}
                disabled={builtinIdentityLocked}
              />
            </Form.Item>
            {showNetworkTopologyConnectionTest && (
              <>
                <Form.Item
                  name="baseUrl"
                  label={t('opsAnalysisSidebar.baseUrlLabel')}
                  rules={[
                    // 编辑模式下 baseUrl 可留空(表示不改);创建模式必填。
                    { required: isCreatingCanvas, message: t('common.inputMsg') },
                    { type: 'url', message: t('opsAnalysisSidebar.baseUrlFormat') },
                  ]}
                >
                  <Input
                    placeholder={t('opsAnalysisSidebar.baseUrlPlaceholder')}
                    allowClear
                  />
                </Form.Item>
                <Form.Item
                  name="token"
                  label={t('opsAnalysisSidebar.tokenLabel')}
                  style={{ marginBottom: 8 }}
                  // 占位符 `******` 在编辑模式代表「保持原 token」,空字符串
                  // 代表「未配置」;两者都不再强制 >=4 字符。
                  rules={[
                    {
                      required: isCreatingCanvas,
                      message: t('common.inputMsg'),
                    },
                    {
                      validator: (_rule, value) => {
                        if (!value) return Promise.resolve();
                        if (value === '******') return Promise.resolve();
                        if (value.length < 4) {
                          return Promise.reject(
                            new Error(t('opsAnalysisSidebar.tokenMinLength')),
                          );
                        }
                        return Promise.resolve();
                      },
                    },
                  ]}
                >
                  <Input.Password
                    placeholder={t('opsAnalysisSidebar.tokenPlaceholder')}
                    autoComplete="new-password"
                  />
                </Form.Item>
              </>
            )}
            <Form.Item
              name="groups"
              label={t('common.group')}
              rules={[
                {
                  required: true,
                  message: `${t('common.selectMsg')}${t('common.group')}`,
                },
              ]}
            >
              <GroupTreeSelect
                treeData={builtinCanvasGroupTree}
                placeholder={`${t('common.selectMsg')}${t('common.group')}`}
                multiple={true}
                mode="ownership"
              />
            </Form.Item>
            {newItemType !== 'directory' && (
              <Form.Item name="desc" label={t('opsAnalysisSidebar.descLabel')}>
                <Input.TextArea
                  autoSize={{ minRows: 3 }}
                  disabled={builtinIdentityLocked}
                  placeholder={`${t('common.inputMsg')} ${t('opsAnalysisSidebar.descLabel')}`}
                />
              </Form.Item>
            )}
          </Form>
        </Modal>

        {exportItem && (
          <ExportModal
            visible={exportModalVisible}
            onCancel={() => {
              setExportModalVisible(false);
              setExportItem(null);
            }}
            objectType={mapTypeToObjectType(exportItem.type)!}
            objectId={parseInt(exportItem.data_id, 10)}
            objectName={exportItem.name}
          />
        )}

        <ImportModal
          visible={importModalVisible}
          onCancel={() => {
            setImportModalVisible(false);
            setImportTargetDir(null);
          }}
          targetDirectoryId={importTargetDir ? parseInt(importTargetDir.data_id, 10) : null}
          onSuccess={() => {
            loadDirectories();
          }}
        />

        {importUpdateItem && isCanvasType(importUpdateItem.type) && (
          <ImportUpdateModal
            visible
            objectType={importUpdateItem.type}
            objectId={parseInt(importUpdateItem.data_id, 10)}
            objectName={importUpdateItem.name}
            beforeSubmit={
              beforeImportUpdate
                ? () => beforeImportUpdate(importUpdateItem)
                : undefined
            }
            onCancel={() => setImportUpdateItem(null)}
            onSuccess={async (result: ImportUpdateResponse) => {
              const updated = canvasSelectionAfterImportUpdate(importUpdateItem, result);
              setImportUpdateItem(null);
              onDataUpdate?.(updated);
              onCanvasContentReplaced?.(updated);
              await loadDirectories();
            }}
          />
        )}

        <AddToCarouselModal
          open={carouselTarget != null}
          resourceType={carouselTarget?.resourceType ?? null}
          canvasId={carouselTarget?.canvasId ?? null}
          onClose={() => setCarouselTarget(null)}
        />
        <CopyCanvasModal
          open={copyModalVisible}
          directories={dirs}
          currentGroupId={selectedGroup?.id != null ? Number(selectedGroup.id) : null}
          confirmLoading={copySubmitting}
          onCancel={handleCopyCancel}
          onOk={handleCopySubmit}
        />
      </div>
    );
  }
);

Sidebar.displayName = 'Sidebar';
export default Sidebar;
