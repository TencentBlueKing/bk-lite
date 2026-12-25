'use client';
import React, {
  useEffect,
  useState,
  useRef,
  useCallback,
  useMemo
} from 'react';
import { Alert, Button, Checkbox, Form, InputNumber, Select, Segmented } from 'antd';
import useApiClient from '@/utils/request';
import { useTranslation } from '@/utils/i18n';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { TableDataItem } from '@/app/node-manager/types';
import { ControllerInstallFields } from '@/app/node-manager/types/cloudregion';
import { ManualInstallController } from '@/app/node-manager/types/controller';
import { usePathname, useSearchParams } from 'next/navigation';
import {
  CPU_ARCHITECTURE_OPTIONS,
  OPERATE_SYSTEMS
} from '@/app/node-manager/constants/cloudregion';
import CustomTable from '@/components/custom-table';
import BatchEditModal from './batchEditModal';
import ExcelImportModal from './excelImportModal';
import { useTableConfig } from './tableConfig';
import { useTableRenderer } from './tableRenderer';
import { CopyOutlined, DownOutlined, UploadOutlined } from '@ant-design/icons';
import { Dropdown, Modal } from 'antd';
import type { MenuProps } from 'antd';
import { v4 as uuidv4 } from 'uuid';
import { cloneDeep } from 'lodash';
import useNodeManagerApi from '@/app/node-manager/api';
import useControllerApi from '@/app/node-manager/api/useControllerApi';
import useCloudId from '@/app/node-manager/hooks/useCloudRegionId';
import { useInstallWays } from '@/app/node-manager/hooks/node';
import { useHandleCopy } from '@/app/node-manager/hooks';
import { useUserInfoContext } from '@/context/userInfo';
import { hasModulePrivilege } from '@/utils/moduleAccess';
import { useOperableFlatGroups, useOperableGroupTree } from '@/hooks/useOperableGroupTree';
import { useClientData } from '@/context/client';
import { getSoldModulePushTargets } from '@/app/node-manager/utils/modulePush';
import { asControllerInstallInstant } from '@/app/node-manager/utils/installerProgress';
import { message } from 'antd';
import {
  applyIpAsDefaultNodeName,
  applyWinrmCertificateValidation,
  DEFAULT_WINRM_CERTIFICATE_VALIDATION,
  mergeCurrentOrganization,
  pickLatestPackage
} from './utils';
import { buildOrganizationOptions } from './excelImportUtils';
import {
  collectIpsFromRows,
  findInstallIpUniquenessError
} from './ipUniqueness';
import WinrmCertificateValidationField from '@/app/node-manager/components/winrm-certificate-validation-field';
import WinrmSchemeField from '@/app/node-manager/components/winrm-scheme-field';
import {
  applyWinrmScheme,
  defaultWinrmPort,
  isWinrmSchemePortMismatch,
  type WinrmScheme
} from '@/app/node-manager/utils/winrm';
import { countAccessAssets } from '@/utils/assetRows';
import { rowsAfterExcelImport } from './installNodeCount';
import {
  BULK_DEFAULT_EXPIRE_COUNT,
  BULK_DEFAULT_EXPIRE_UNIT,
  BULK_DEFAULT_SUCCESS_COUNT,
  BULK_EXPIRE_UNIT_MAX,
  BULK_EXPIRE_UNITS,
  BULK_INSTALL_METHOD,
  BULK_SUCCESS_COUNT_OPTIONS,
  BulkExpireUnit,
  bulkExpireDays,
  bulkExpirePreviewTime,
  clampBulkExpireCount,
  copyBulkCommand,
  dedupeControllerPackages,
  saveBlobAsFile,
  installMethodForPlatform,
  installWaysForOs
} from './bulkInstall';
import { BulkInstallBatch } from '@/app/node-manager/types/controller';

interface InstallConfigProps {
  onNext: (data: any) => void;
  cancel: () => void;
}

interface ControllerPlatformOption {
  os: string;
  cpuArchitecture: string;
  description?: string;
}

const fieldHintTextClass =
  'text-xs font-normal leading-[18px] text-[var(--color-text-3)]';
const fieldHintClass = `mt-2 ${fieldHintTextClass}`;

const InstallConfig: React.FC<InstallConfigProps> = ({ onNext, cancel }) => {
  const { t } = useTranslation();
  const { isLoading } = useApiClient();
  const { installController, getNodeList } = useNodeManagerApi();
  const {
    manualInstallController,
    getControllerList,
    createBulkInstall,
    copyBulkInstall,
    downloadBulkBootstrap
  } = useControllerApi();
  const { handleCopy } = useHandleCopy();
  const commonContext = useUserInfoContext();
  const operableGroupTree = useOperableGroupTree();
  const operableFlatGroups = useOperableFlatGroups();
  const pathname = usePathname();
  const { clientData } = useClientData();
  const { convertToLocalizedTime } = useLocalizedTime();
  const formatInstallTime = (value: string | number) => {
    const instant = typeof value === 'number'
      ? new Date(value).toISOString()
      : asControllerInstallInstant(value);
    if (Number.isNaN(new Date(instant).getTime())) {
      return String(value);
    }
    return convertToLocalizedTime(instant);
  };
  const soldPushTargets = useMemo(
    () => getSoldModulePushTargets(clientData),
    [clientData]
  );
  const { getPackages } = useNodeManagerApi();
  const cloudId = useCloudId();
  const searchParams = useSearchParams();
  const [form] = Form.useForm();
  const expiresCount = Form.useWatch('expires_count', form);
  const expiresUnit = Form.useWatch('expires_unit', form) as BulkExpireUnit | undefined;
  const expireUnit = expiresUnit ?? BULK_DEFAULT_EXPIRE_UNIT;
  const expireCount = typeof expiresCount === 'number' ? expiresCount : null;
  const expireDays = expireCount == null ? null : bulkExpireDays(expireCount, expireUnit);
  const expirePreviewAt =
    expireCount == null ? null : bulkExpirePreviewTime(expireCount, expireUnit, Date.now());
  const expireUnitLabels: Record<BulkExpireUnit, string> = {
    day: t('node-manager.cloudregion.node.bulkExpireUnitDay', '天'),
    month: t('node-manager.cloudregion.node.bulkExpireUnitMonth', '月'),
    year: t('node-manager.cloudregion.node.bulkExpireUnitYear', '年')
  };
  const installWays = useInstallWays();
  const name = searchParams.get('name') || '';
  const groupList = (hasModulePrivilege(commonContext.roles, pathname)
    ? operableFlatGroups
    : commonContext.groups || []
  ).map((item) => ({ label: item.name, value: item.id }));
  const excelGroupList = useMemo(
    () =>
      buildOrganizationOptions(
        operableGroupTree?.length
          ? operableGroupTree
          : commonContext?.groups || []
      ),
    [operableGroupTree, commonContext?.groups]
  );
  const batchEditModalRef = useRef<any>(null);
  const excelImportModalRef = useRef<any>(null);
  const hasFetchedPlatformsRef = useRef<boolean>(false);
  const [confirmLoading, setConfirmLoading] = useState<boolean>(false);
  const [selectedRowKeys, setSelectedRowKeys] = useState<React.Key[]>([]);
  const [versionLoading, setVersionLoading] = useState<boolean>(false);
  const [platformLoading, setPlatformLoading] = useState<boolean>(false);
  const [installMethod, setInstallMethod] = useState<string>('remoteInstall');
  const [bulkBatch, setBulkBatch] = useState<BulkInstallBatch | null>(null);
  const [winrmCertValidation, setWinrmCertValidation] =
    useState<boolean>(DEFAULT_WINRM_CERTIFICATE_VALIDATION);
  const [winrmScheme, setWinrmScheme] = useState<WinrmScheme>('https');
  const [os, setOs] = useState<string>('');
  const [cpuArchitecture, setCpuArchitecture] = useState<string>('');
  const [controllerPlatforms, setControllerPlatforms] = useState<
    ControllerPlatformOption[]
  >([]);
  const [sidecarVersionList, setSidecarVersionList] = useState<TableDataItem[]>(
    []
  );
  const [tableData, setTableData] = useState<TableDataItem[]>([]);
  const { confirm } = Modal;
  const currentOrganizationId = commonContext.selectedGroup?.id;
  const lockedOrganizationIds = useMemo(
    () => mergeCurrentOrganization(undefined, currentOrganizationId),
    [currentOrganizationId]
  );
  const { renderTableColumn, renderActionColumn } = useTableRenderer(
    lockedOrganizationIds
  );

  useEffect(() => {
    form.setFieldsValue({ push_targets: soldPushTargets });
  }, [form, soldPushTargets]);
  const createInfoItem = useCallback(
    (
      targetOS: string,
      validateWinrmCertificate = DEFAULT_WINRM_CERTIFICATE_VALIDATION,
      scheme: WinrmScheme = 'https'
    ) => ({
      key: uuidv4(),
      ip: null,
      organizations: mergeCurrentOrganization(undefined, currentOrganizationId),
      port: targetOS === 'windows' ? defaultWinrmPort(scheme) : 22,
      username: targetOS === 'windows' ? 'Administrator' : 'root',
      auth_type: 'password',
      password: null,
      winrm_scheme: targetOS === 'windows' ? scheme : 'https',
      winrm_transport: 'ntlm',
      winrm_cert_validation:
        targetOS === 'windows' && scheme === 'https'
          ? validateWinrmCertificate
          : targetOS !== 'windows',
      node_name: null
    }),
    [currentOrganizationId]
  );
  const INFO_ITEM = useMemo(
    () => createInfoItem(os, winrmCertValidation, winrmScheme),
    [createInfoItem, os, winrmCertValidation, winrmScheme]
  );

  useEffect(() => {
    if (tableData.length === 0) {
      setTableData([{ ...INFO_ITEM, key: uuidv4() }]);
    }
  }, [INFO_ITEM]);

  // 获取表格配置
  const tableConfig = useTableConfig(installMethod, os);
  const installNodeCount = useMemo(
    () => countAccessAssets(tableData, tableConfig, INFO_ITEM),
    [tableData, tableConfig, INFO_ITEM]
  );

  // 添加行
  const addInfoItem = useCallback(
    (row: TableDataItem) => {
      setTableData((prev) => {
        const data = cloneDeep(prev);
        const index = data.findIndex((item) => item.key === row.key);
        data.splice(index + 1, 0, {
          ...cloneDeep(INFO_ITEM),
          key: uuidv4()
        });
        return data;
      });
    },
    [INFO_ITEM]
  );

  // 删除行
  const deleteInfoItem = useCallback((row: TableDataItem) => {
    setTableData((prev) => {
      const data = cloneDeep(prev);
      const index = data.findIndex((item) => item.key === row.key);
      if (index !== -1) {
        data.splice(index, 1);
      }
      return data;
    });
    // 同步清理已删除行的选中状态
    setSelectedRowKeys((prev) => prev.filter((k) => k !== row.key));
  }, []);

  const tableColumns = useMemo(() => {
    const columns = tableConfig.map((columnConfig: any) =>
      renderTableColumn(columnConfig, tableData, setTableData)
    );
    // 添加操作列
    columns.push(renderActionColumn(tableData, addInfoItem, deleteInfoItem));
    return columns;
  }, [
    tableConfig,
    tableData,
    groupList,
    cloudId,
    addInfoItem,
    deleteInfoItem,
    renderTableColumn,
    renderActionColumn
  ]);

  const isRemote = useMemo(() => {
    return installMethod === 'remoteInstall';
  }, [installMethod]);
  const isBulk = installMethod === BULK_INSTALL_METHOD;
  const installWayOptions = useMemo(
    () =>
      installWaysForOs(
        installWays,
        os,
        {
          label: t('node-manager.cloudregion.node.bulkInstall'),
          value: BULK_INSTALL_METHOD
        },
        cpuArchitecture
      ),
    [cpuArchitecture, installWays, os, t]
  );

  const availableOSOptions = useMemo(() => {
    const osSet = new Set(controllerPlatforms.map((item) => item.os));
    return OPERATE_SYSTEMS.filter((item) => osSet.has(item.value));
  }, [controllerPlatforms]);

  const architectureOptions = useMemo(() => {
    const architectureSet = new Set(
      controllerPlatforms
        .filter((item) => item.os === os)
        .map((item) => item.cpuArchitecture)
    );

    return (CPU_ARCHITECTURE_OPTIONS[os] || []).filter((item) =>
      architectureSet.has(item.value)
    );
  }, [controllerPlatforms, os]);

  const selectedPlatform = useMemo(() => {
    return (
      controllerPlatforms.find(
        (item) => item.os === os && item.cpuArchitecture === cpuArchitecture
      ) || null
    );
  }, [controllerPlatforms, cpuArchitecture, os]);

  const filteredSidecarVersionList = useMemo(
    () => dedupeControllerPackages(sidecarVersionList, isBulk),
    [isBulk, sidecarVersionList]
  );

  const noVersionAvailable = useMemo(() => {
    if (versionLoading) {
      return false;
    }
    return !!selectedPlatform && filteredSidecarVersionList.length === 0;
  }, [filteredSidecarVersionList.length, selectedPlatform, versionLoading]);

  const getControllerPlatforms = useCallback(async () => {
    setPlatformLoading(true);
    try {
      const response = await getControllerList({});
      const controllerList = Array.isArray(response)
        ? response
        : response?.items || response?.results || [];
      const dedupedPlatforms = new Map<string, ControllerPlatformOption>();

      controllerList.forEach((item: any) => {
        const targetOS = item.node_operating_system || item.os || 'linux';
        const targetArchitecture =
          item.cpu_architecture || item.cpuArchitecture || 'x86_64';
        const key = `${targetOS}::${targetArchitecture}`;

        if (!dedupedPlatforms.has(key)) {
          dedupedPlatforms.set(key, {
            os: targetOS,
            cpuArchitecture: targetArchitecture,
            description: item.display_description || item.description || ''
          });
        }
      });

      const nextPlatforms = Array.from(dedupedPlatforms.values());
      setControllerPlatforms(nextPlatforms);
    } finally {
      setPlatformLoading(false);
    }
  }, [getControllerList]);

  useEffect(() => {
    if (platformLoading) {
      return;
    }

    if (!controllerPlatforms.length) {
      if (os) {
        setOs('');
      }
      if (cpuArchitecture) {
        setCpuArchitecture('');
      }
      setSidecarVersionList([]);
      form.setFieldsValue({
        os: undefined,
        cpu_architecture: undefined,
        sidecar_package: null
      });
      return;
    }

    const nextOs = availableOSOptions.some((item) => item.value === os)
      ? os
      : availableOSOptions[0]?.value || '';

    const nextArchitectureSet = new Set(
      controllerPlatforms
        .filter((item) => item.os === nextOs)
        .map((item) => item.cpuArchitecture)
    );

    const nextArchitecture = nextArchitectureSet.has(cpuArchitecture)
      ? cpuArchitecture
      : CPU_ARCHITECTURE_OPTIONS[nextOs]?.find((item) =>
        nextArchitectureSet.has(item.value)
      )?.value || '';

    if (nextOs !== os || nextArchitecture !== cpuArchitecture) {
      form.setFieldValue('sidecar_package', null);
    }

    const nextMethod = installMethodForPlatform(
      installMethod,
      nextOs,
      nextArchitecture
    );
    if (nextMethod !== installMethod) {
      setInstallMethod(nextMethod);
    }

    if (nextOs !== os) {
      setOs(nextOs);
      setWinrmScheme('https');
      setWinrmCertValidation(DEFAULT_WINRM_CERTIFICATE_VALIDATION);
      setTableData([
        {
          ...createInfoItem(
            nextOs,
            DEFAULT_WINRM_CERTIFICATE_VALIDATION,
            'https'
          ),
          key: uuidv4()
        }
      ]);
      setSelectedRowKeys([]);
    }

    if (nextArchitecture !== cpuArchitecture) {
      setCpuArchitecture(nextArchitecture);
      return;
    }
    form.setFieldsValue({
      os: nextOs || undefined,
      cpu_architecture: nextArchitecture || undefined
    });
  }, [
    availableOSOptions,
    controllerPlatforms,
    cpuArchitecture,
    createInfoItem,
    form,
    installMethod,
    os,
    platformLoading
  ]);

  useEffect(() => {
    if (isLoading || hasFetchedPlatformsRef.current) {
      return;
    }

    hasFetchedPlatformsRef.current = true;
    getControllerPlatforms();
  }, [getControllerPlatforms, isLoading]);

  useEffect(() => {
    if (!isLoading && os && cpuArchitecture) {
      getSidecarList();
      return;
    }
    setSidecarVersionList([]);
  }, [cpuArchitecture, isLoading, os]);

  useEffect(() => {
    form.setFieldValue('install', installMethod);
  }, [form, installMethod]);

  const handleBatchEdit = () => {
    const selectedRows = tableData.filter((item) =>
      selectedRowKeys.includes(item.key as string)
    );
    batchEditModalRef.current?.showModal({
      columns: tableConfig,
      selectedRows,
      groupList
    });
  };

  const handleBatchEditSuccess = (editedFields: any) => {
    const updatedData = tableData.map((item) => {
      if (selectedRowKeys.includes(item.key as string)) {
        const rowWithIpDefault = Object.prototype.hasOwnProperty.call(
          editedFields,
          'ip'
        )
          ? applyIpAsDefaultNodeName(item, editedFields.ip)
          : item;
        const nodeNameWasSynced =
          rowWithIpDefault.node_name !== item.node_name;
        const updatedRow = {
          ...rowWithIpDefault,
          ...editedFields,
          ...(Object.prototype.hasOwnProperty.call(editedFields, 'organizations')
            ? {
              organizations: mergeCurrentOrganization(
                editedFields.organizations,
                currentOrganizationId
              )
            }
            : {})
        };
        if (
          nodeNameWasSynced ||
          Object.prototype.hasOwnProperty.call(editedFields, 'node_name')
        ) {
          updatedRow.node_name_error = null;
        }
        return updatedRow;
      }
      return item;
    });
    setTableData(updatedData);
  };

  const handleBatchDelete = () => {
    confirm({
      title: t('common.prompt'),
      content: t('node-manager.cloudregion.integrations.batchDeleteConfirm'),
      centered: true,
      onOk() {
        const updatedData = tableData.filter(
          (item) => !selectedRowKeys.includes(item.key as string)
        );
        // 如果删除后为空，保留一条空行
        if (updatedData.length === 0) {
          setTableData([{ ...INFO_ITEM, key: uuidv4() }]);
        } else {
          setTableData(updatedData);
        }
        setSelectedRowKeys([]);
      }
    });
  };

  const loadExistingNodeIps = useCallback(async (): Promise<string[]> => {
    try {
      const res = await getNodeList({
        cloud_region_id: cloudId,
        page: 1,
        page_size: 500
      });
      return collectIpsFromRows(res?.items || []);
    } catch {
      return [];
    }
  }, [cloudId, getNodeList]);

  const handleImport = async () => {
    const nodeIps = await loadExistingNodeIps();
    excelImportModalRef.current?.showModal({
      title: t('node-manager.cloudregion.integrations.importData'),
      columns: tableConfig,
      groupList: excelGroupList,
      existingIps: nodeIps,
      occupiedIps: collectIpsFromRows(tableData)
    });
  };

  const handleImportSuccess = (importedData: any[]) => {
      const newRows = importedData.map((row) => ({
        ...createInfoItem(os, winrmCertValidation, winrmScheme),
        ...row,
        organizations: mergeCurrentOrganization(
          row.organizations,
          currentOrganizationId
        ),
        winrm_scheme: winrmScheme,
        key: uuidv4()
      }));
    setTableData(
      rowsAfterExcelImport(tableData, newRows, tableConfig, INFO_ITEM)
    );
  };

  const batchMenuItems: MenuProps['items'] = [
    {
      key: 'batchEdit',
      label: t('common.batchEdit')
    },
    {
      key: 'batchDelete',
      label: t('common.batchDelete'),
      disabled: tableData.length === 1
    }
  ];

  const handleBatchMenuClick: MenuProps['onClick'] = (e) => {
    if (e.key === 'batchEdit') {
      handleBatchEdit();
    } else if (e.key === 'batchDelete') {
      handleBatchDelete();
    }
  };

  const validateTableData = (existingIps: string[] = []): boolean => {
    if (!tableConfig) return true;
    let hasError = false;
    const newData = [...tableData];
    // 先清除所有字段的错误状态
    newData.forEach((row, index) => {
      tableConfig.forEach((column: any) => {
        const { name } = column;
        newData[index] = {
          ...newData[index],
          [`${name}_error`]: null
        };
      });
    });
    // 验证所有字段
    tableConfig.forEach((column: any) => {
      const { name, rules = [], required = false } = column;
      tableData.forEach((row, index) => {
        let value = row[name];
        let errorMsg: string | null = null;
        // 特殊处理：如果是password字段且auth_type为private_key，则验证private_key字段
        if (name === 'password' && row['auth_type'] === 'private_key') {
          value = row['private_key'];
        }

        // 如果字段标记为required，进行必填验证
        if (required) {
          if (
            value === undefined ||
            value === null ||
            value === '' ||
            (Array.isArray(value) && value.length === 0)
          ) {
            errorMsg = t('common.required');
          }
        }
        // 如果有rules配置，按照rules验证（只支持pattern类型）
        if (rules.length > 0 && !errorMsg) {
          for (const rule of rules) {
            // 正则验证（只在有值时验证）
            if (rule.type === 'pattern') {
              if (value !== undefined && value !== null && value !== '') {
                const regex = new RegExp(rule.pattern);
                if (!regex.test(String(value))) {
                  errorMsg = rule.message || t('common.required');
                  break;
                }
              }
            }
          }
        }
        if (
          !errorMsg &&
          name === 'port' &&
          os === 'windows' &&
          isWinrmSchemePortMismatch(row.winrm_scheme || winrmScheme, Number(value))
        ) {
          errorMsg = t('node-manager.cloudregion.node.winrmSchemePortMismatch');
        }
        if (errorMsg) {
          hasError = true;
          newData[index] = {
            ...newData[index],
            [`${name}_error`]: errorMsg
          };
        }
      });
    });
    const ipUniquenessError = findInstallIpUniquenessError(newData, existingIps);
    if (ipUniquenessError) {
      hasError = true;
      const errorMsg =
        ipUniquenessError.kind === 'exists'
          ? t('node-manager.cloudregion.node.ipExistsInCloudRegion', '', {
            ip: ipUniquenessError.ip
          })
          : t('node-manager.cloudregion.node.duplicateIp', '', {
            ip: ipUniquenessError.ip
          });
      newData.forEach((row, index) => {
        if (String(row.ip || '').trim() === ipUniquenessError.ip) {
          newData[index] = {
            ...newData[index],
            ip_error: errorMsg
          };
        }
      });
      message.error(errorMsg);
    }
    // 更新数据源以显示错误状态
    setTableData(newData);
    if (hasError) {
      return false;
    }
    return true;
  };

  const rowSelection = {
    selectedRowKeys,
    onChange: (newSelectedRowKeys: React.Key[]) => {
      setSelectedRowKeys(newSelectedRowKeys);
    }
  };

  const changeCollectType = (id: string) => {
    setInstallMethod(id);
    setBulkBatch(null);
    setWinrmScheme('https');
    setWinrmCertValidation(DEFAULT_WINRM_CERTIFICATE_VALIDATION);
    setTableData([
      {
        ...createInfoItem(os, DEFAULT_WINRM_CERTIFICATE_VALIDATION, 'https'),
        key: uuidv4()
      }
    ]);
    setSelectedRowKeys([]);
  };

  const changeWinrmScheme = (scheme: WinrmScheme) => {
    setWinrmScheme(scheme);
    if (scheme === 'http') {
      setWinrmCertValidation(false);
    }
    setTableData((rows) => applyWinrmScheme(rows, scheme));
  };

  const changeWinrmCertValidation = (enabled: boolean) => {
    setWinrmCertValidation(enabled);
    setTableData((rows) =>
      applyWinrmCertificateValidation(rows, enabled)
    );
  };

  const getSidecarList = async () => {
    setVersionLoading(true);
    try {
      const data = await getPackages({
        os,
        cpu_architecture: cpuArchitecture,
        type: 'controller',
        object: 'Controller'
      });
      const packages = Array.isArray(data) ? data : [];
      setSidecarVersionList(packages);
      const latestPackage = pickLatestPackage(packages);
      form.setFieldValue('sidecar_package', latestPackage?.id ?? null);
    } finally {
      setVersionLoading(false);
    }
  };

  const handleGenerateBulkCommand = async () => {
    setConfirmLoading(true);
    try {
      const values = await form.validateFields();
      const expiresInDays = bulkExpireDays(
        values.expires_count ?? BULK_DEFAULT_EXPIRE_COUNT,
        values.expires_unit ?? BULK_DEFAULT_EXPIRE_UNIT
      );
      if (expiresInDays == null) {
        return;
      }
      const payload = await createBulkInstall({
        cloud_region_id: cloudId,
        package_id: Number(values.sidecar_package),
        max_success_count: values.max_success_count ?? BULK_DEFAULT_SUCCESS_COUNT,
        expires_in_days: expiresInDays,
        push_targets: values.push_targets || []
      });
      setBulkBatch(payload);
      message.success(t('node-manager.cloudregion.node.bulkCommandReady'));
    } finally {
      setConfirmLoading(false);
    }
  };

  const openBulkProgress = () => {
    if (!bulkBatch) {
      return;
    }
    onNext({
      installMethod: BULK_INSTALL_METHOD,
      os,
      bulkBatchId: bulkBatch.batch_id,
      command: bulkBatch.command
    });
  };

  const handleCreate = async () => {
    if (isBulk) {
      await handleGenerateBulkCommand();
      return;
    }
    setConfirmLoading(true);
    try {
      const values = await form.validateFields();
      const existingIps = await loadExistingNodeIps();
      if (!validateTableData(existingIps)) {
        setConfirmLoading(false);
        return;
      }
      // 根据安装方式准备不同的节点数据
      const nodes: any[] = [];
      const params: any = {
        cloud_region_id: cloudId,
        work_node: name,
        package_id: values.sidecar_package || '',
        cpu_architecture: cpuArchitecture,
        push_targets: values.push_targets || []
      };
      if (isRemote) {
        params.nodes = tableData.map((item) => ({
          ip: item.ip,
          os: os,
          cpu_architecture: cpuArchitecture,
          organizations: mergeCurrentOrganization(
            item.organizations,
            currentOrganizationId
          ),
          port: item.port,
          username: item.username,
          password: item.private_key ? '' : item.password,
          private_key: item.private_key || '',
          winrm_scheme: item.winrm_scheme,
          winrm_transport: item.winrm_transport,
          winrm_cert_validation: item.winrm_cert_validation,
          node_name: item.node_name
        }));
      } else {
        params.nodes = tableData.map((item) => ({
          ip: item.ip,
          organizations: mergeCurrentOrganization(
            item.organizations,
            currentOrganizationId
          ),
          node_name: item.node_name,
          node_id: item.key
        }));
        params.os = os;
      }
      let result;
      let manualTaskList: TableDataItem[] = [];
      if (isRemote) {
        result = (await installController(params)) || {};
      } else {
        const manualParams: ManualInstallController = {
          cloud_region_id: cloudId,
          os: os,
          cpu_architecture: cpuArchitecture,
          package_id: values.sidecar_package || '',
          push_targets: values.push_targets || [],
          nodes: tableData.map((item) => ({
            ip: item.ip,
            node_name: item.node_name,
            organizations: mergeCurrentOrganization(
              item.organizations,
              currentOrganizationId
            ),
            node_id: item.key as string,
            cpu_architecture: cpuArchitecture
          }))
        };
        result = await manualInstallController(manualParams);
        manualTaskList = (result || []).map((item: any) => ({
          ...item,
          os,
          cpu_architecture: cpuArchitecture
        }));
      }
      message.success(t('common.operationSuccessful'));
      onNext({
        taskIds: isRemote
          ? result?.task_id
          : manualTaskList.map((item: TableDataItem) => item.node_id),
        installMethod,
        os,
        cpu_architecture: cpuArchitecture,
        nodes,
        manualTaskList, // 手动安装时传递任务列表
        packageId: values.sidecar_package || ''
      });
    } finally {
      setConfirmLoading(false);
    }
  };

  return (
    <div className="w-full min-w-0 max-w-full">
      <Form
        form={form}
        name="basic"
        layout="vertical"
        onValuesChange={(changed) => {
          if ('expires_unit' in changed) {
            form.setFieldValue(
              'expires_count',
              clampBulkExpireCount(form.getFieldValue('expires_count'), changed.expires_unit)
            );
          }
          if (
            'max_success_count' in changed ||
            'expires_count' in changed ||
            'expires_unit' in changed ||
            'sidecar_package' in changed ||
            'push_targets' in changed
          ) {
            setBulkBatch(null);
          }
        }}
      >
        <Form.Item
          name="os"
          required
          label={t('node-manager.cloudregion.Configuration.system')}
        >
          <Segmented
            options={availableOSOptions}
            value={os}
            onChange={(value) => {
              setOs(value);
              setBulkBatch(null);
              setWinrmScheme('https');
              setWinrmCertValidation(DEFAULT_WINRM_CERTIFICATE_VALIDATION);
              setTableData([
                {
                  ...createInfoItem(
                    value,
                    DEFAULT_WINRM_CERTIFICATE_VALIDATION,
                    'https'
                  ),
                  key: uuidv4()
                }
              ]);
              setSelectedRowKeys([]);
              form.setFieldValue('sidecar_package', null);
            }}
            disabled={platformLoading || availableOSOptions.length <= 1}
          />
        </Form.Item>
        <Form.Item<ControllerInstallFields>
          name="cpu_architecture"
          required
          label={t('node-manager.cloudregion.node.cpuArchitecture')}
          rules={[{ required: true, message: t('common.required') }]}
        >
          <Segmented
            options={architectureOptions}
            disabled={platformLoading || architectureOptions.length <= 1}
            value={cpuArchitecture}
            onChange={(value) => {
              setCpuArchitecture(value);
              setBulkBatch(null);
              setInstallMethod((current) =>
                installMethodForPlatform(current, os, value)
              );
              form.setFieldValue('cpu_architecture', value);
              form.setFieldValue('sidecar_package', null);
            }}
          />
        </Form.Item>
        <Form.Item<ControllerInstallFields>
          required
          label={t('node-manager.cloudregion.node.installationMethod')}
        >
          <Form.Item name="install" noStyle>
            <Segmented
              options={installWayOptions}
              value={installMethod}
              onChange={changeCollectType}
            />
          </Form.Item>
          <div className={fieldHintClass}>
            {isBulk
              ? t(
                os === 'windows'
                  ? 'node-manager.cloudregion.node.windowsBulkInstallDes'
                  : 'node-manager.cloudregion.node.bulkInstallDes'
              )
              : isRemote
                ? t(
                  os === 'windows'
                    ? 'node-manager.cloudregion.node.windowsRemoteInstallDes'
                    : 'node-manager.cloudregion.node.installWayDes'
                )
                : t('node-manager.cloudregion.node.autoInstallDes')}
          </div>
        </Form.Item>
        {isRemote && os === 'windows' && (
          <>
            <WinrmSchemeField
              value={winrmScheme}
              onChange={changeWinrmScheme}
            />
            {winrmScheme === 'https' && (
              <WinrmCertificateValidationField
                checked={winrmCertValidation}
                onChange={changeWinrmCertValidation}
              />
            )}
          </>
        )}
        <Form.Item<ControllerInstallFields>
          required
          label={t('node-manager.cloudregion.node.sidecarVersion')}
        >
          <Form.Item
            name="sidecar_package"
            noStyle
            rules={[{ required: true, message: t('common.required') }]}
          >
            <Select
              style={{
                width: 300
              }}
              showSearch
              allowClear
              placeholder={t('common.pleaseSelect')}
              loading={versionLoading}
              filterOption={(input, option) =>
                (option?.label || '')
                  .toLowerCase()
                  .includes(input.toLowerCase())
              }
              options={filteredSidecarVersionList.map((item) => ({
                value: item.id,
                label: item.version
              }))}
            />
          </Form.Item>
          <div className={fieldHintClass}>
            {isBulk
              ? t(
                os === 'windows'
                  ? 'node-manager.cloudregion.node.windowsBulkSidecarVersionDes'
                  : 'node-manager.cloudregion.node.bulkSidecarVersionDes'
              )
              : t('node-manager.cloudregion.node.sidecarVersionDes', undefined, {
                architecture: cpuArchitecture === 'arm64' ? 'ARM64' : cpuArchitecture
              })}
          </div>
          {noVersionAvailable && (
            <div className="mt-[8px] max-w-[420px]">
              <Alert
                type="warning"
                showIcon
                message={t('node-manager.cloudregion.node.noControllerVersionTitle')}
                description={t('node-manager.cloudregion.node.noControllerVersionDesc', undefined, {
                  architecture: cpuArchitecture === 'arm64' ? 'ARM64' : cpuArchitecture,
                  os: os === 'windows' ? 'Windows' : 'Linux'
                })}
              />
            </div>
          )}
        </Form.Item>
        {soldPushTargets.length > 0 && (
          <Form.Item label={t('node-manager.cloudregion.node.pushTargets')}>
            <Form.Item
              name="push_targets"
              noStyle
              initialValue={soldPushTargets}
            >
              <Checkbox.Group
                options={soldPushTargets.map((target) => ({
                  label:
                    target === 'cmdb'
                      ? t('node-manager.cloudregion.node.pushTargetCmdb')
                      : t('node-manager.cloudregion.node.pushTargetMonitor'),
                  value: target
                }))}
              />
            </Form.Item>
            <div className={fieldHintClass}>
              {t('node-manager.cloudregion.node.pushTargetsHint')}
            </div>
          </Form.Item>
        )}
        {isBulk && (
          <>
            <Form.Item
              required
              label={t('node-manager.cloudregion.node.bulkMaxSuccessCount')}
            >
              <Form.Item
                name="max_success_count"
                noStyle
                initialValue={BULK_DEFAULT_SUCCESS_COUNT}
                rules={[{ required: true, message: t('common.required') }]}
              >
                <Select
                  style={{ width: 300 }}
                  options={BULK_SUCCESS_COUNT_OPTIONS.map((count) => ({
                    value: count,
                    label: t('node-manager.cloudregion.node.bulkSuccessCountOption', '', { count })
                  }))}
                />
              </Form.Item>
              <div className={fieldHintClass}>
                {t('node-manager.cloudregion.node.bulkMaxSuccessCountHint')}
              </div>
            </Form.Item>
            <Form.Item
              required
              label={t('node-manager.cloudregion.node.bulkExpireDays')}
            >
              <div className="flex w-[300px]">
                <Form.Item
                  name="expires_count"
                  noStyle
                  initialValue={BULK_DEFAULT_EXPIRE_COUNT}
                  rules={[
                    {
                      validator: (_, value) => {
                        if (bulkExpireDays(value, expireUnit) == null) {
                          return Promise.reject(new Error(t('node-manager.cloudregion.node.bulkExpireInvalid')));
                        }
                        return Promise.resolve();
                      }
                    }
                  ]}
                >
                  <InputNumber
                    min={1}
                    max={BULK_EXPIRE_UNIT_MAX[expireUnit]}
                    precision={0}
                    step={1}
                    style={{ width: 180 }}
                  />
                </Form.Item>
                <Form.Item
                  name="expires_unit"
                  noStyle
                  initialValue={BULK_DEFAULT_EXPIRE_UNIT}
                >
                  <Select
                    className="ml-2"
                    style={{ width: 112 }}
                    options={BULK_EXPIRE_UNITS.map((unit) => ({
                      value: unit,
                      label: expireUnitLabels[unit]
                    }))}
                  />
                </Form.Item>
              </div>
              {expireDays != null && expirePreviewAt != null && (
                <div className={fieldHintClass}>
                  {t('node-manager.cloudregion.node.bulkExpirePreview', '', {
                    days: expireDays,
                    time: formatInstallTime(expirePreviewAt)
                  })}
                </div>
              )}
              <div className={fieldHintClass}>
                {t('node-manager.cloudregion.node.bulkExpireDaysHint')}
              </div>
            </Form.Item>
            {bulkBatch && (
              <div className="mb-[16px]">
                {os === 'windows' && bulkBatch.download?.filename && (
                  <div className="mb-[8px]">
                    <Button
                      type="link"
                      htmlType="button"
                      className="h-auto px-0 text-[14px] underline"
                      onClick={() => {
                        const filename = bulkBatch.download?.filename;
                        if (!filename) {
                          return;
                        }
                        void downloadBulkBootstrap(bulkBatch.batch_id)
                          .then((blob) => {
                            saveBlobAsFile(blob, filename);
                          })
                          .catch(() => {
                            message.error(
                              t('node-manager.cloudregion.node.downloadFailed')
                            );
                          });
                      }}
                    >
                      {bulkBatch.download.filename}
                    </Button>
                  </div>
                )}
                <div className="mb-[8px] flex items-center justify-between gap-[8px]">
                  <span className="text-[14px]">
                    {t('node-manager.cloudregion.node.bulkCommand')}
                  </span>
                  <Button
                    icon={<CopyOutlined />}
                    onClick={() => {
                      void copyBulkCommand({
                        requestCopy: () => copyBulkInstall(bulkBatch.batch_id),
                        writeClipboard: (command) => {
                          handleCopy({ value: command });
                        }
                      });
                    }}
                  >
                    {t('node-manager.cloudregion.node.bulkCopyCommand')}
                  </Button>
                </div>
                <pre className="max-w-full overflow-x-auto whitespace-pre-wrap break-all rounded border border-[var(--color-border-1)] bg-[var(--color-bg-7)] p-[12px] text-[12px]">
                  {bulkBatch.command}
                </pre>
                <div className={fieldHintClass}>
                  {os === 'windows'
                    ? t('node-manager.cloudregion.node.windowsBulkCommandHint')
                    : t('node-manager.cloudregion.node.bulkCommandHint')}
                </div>
                <div className={`mt-1 ${fieldHintTextClass}`}>
                  {t('node-manager.cloudregion.node.bulkExpiresAt', '', {
                    time: formatInstallTime(bulkBatch.expires_at)
                  })}
                </div>
              </div>
            )}
          </>
        )}
        {!isBulk && (
        <>
        <div className="flex items-center justify-between mb-[10px]">
          <div className="flex items-center gap-[8px]">
            <span className="text-[14px]">
              {t('node-manager.cloudregion.node.installInfo')}
              <span
                className="text-[#ff4d4f] align-middle text-[14px] ml-[4px]"
                style={{ fontFamily: 'SimSun, sans-serif' }}
              >
                *
              </span>
            </span>
            <span
              aria-live="polite"
              className="text-sm tabular-nums text-[var(--color-text-2)]"
            >
              {t('node-manager.cloudregion.node.installNodeCount', '', {
                count: installNodeCount
              })}
            </span>
            <span className={fieldHintTextClass}>
              {t('node-manager.cloudregion.node.installNodeCountHint')}
            </span>
          </div>
          <div className="flex gap-[8px]">
            <Button
              icon={<UploadOutlined />}
              type="primary"
              onClick={handleImport}
            >
              {t('common.import')}
            </Button>
            <Dropdown
              menu={{
                items: batchMenuItems,
                onClick: handleBatchMenuClick
              }}
              disabled={!selectedRowKeys.length}
            >
              <Button>
                {t('node-manager.cloudregion.integrations.batchOperation')}
                <DownOutlined className="ml-[4px]" />
              </Button>
            </Dropdown>
          </div>
        </div>
        <Form.Item
          name="nodes"
          rules={[
            {
              required: true,
              validator: async () => {
                if (!tableData.length) {
                  return Promise.reject(new Error(t('common.required')));
                }
                return Promise.resolve();
              }
            }
          ]}
        >
          <CustomTable
            rowKey="key"
            scroll={{ x: 'max-content' }}
            columns={tableColumns}
            dataSource={tableData}
            rowSelection={rowSelection}
          />
        </Form.Item>
        </>
        )}
      </Form>
      <div className="mt-2.5 flex flex-wrap items-center gap-2">
        {isBulk ? (
          <>
            <Button
              type="primary"
              autoInsertSpace={false}
              loading={confirmLoading}
              disabled={noVersionAvailable}
              onClick={handleCreate}
            >
              {bulkBatch
                ? t('node-manager.cloudregion.node.bulkRegenerateCommand')
                : t('node-manager.cloudregion.node.bulkGenerateCommand')}
            </Button>
            <Button
              autoInsertSpace={false}
              disabled={!bulkBatch}
              onClick={openBulkProgress}
            >
              {t('node-manager.cloudregion.node.bulkViewProgress')}
            </Button>
          </>
        ) : (
          <Button
            type="primary"
            autoInsertSpace={false}
            loading={confirmLoading}
            disabled={noVersionAvailable}
            onClick={handleCreate}
          >
            {`${t('node-manager.cloudregion.node.toInstall')} (${
              tableData.length
            })`}
          </Button>
        )}
        <Button autoInsertSpace={false} onClick={cancel}>
          {t('common.cancel')}
        </Button>
      </div>
      <BatchEditModal
        ref={batchEditModalRef}
        onSuccess={handleBatchEditSuccess}
      />
      <ExcelImportModal
        ref={excelImportModalRef}
        onSuccess={handleImportSuccess}
      />
    </div>
  );
};

export default InstallConfig;
