import useApiClient from '@/utils/request';

export const useCollectApi = () => {
  const { get, post, put, del } = useApiClient();

  // 获取采集任务列表
  const getCollectList = (params?: any) =>
    get('/cmdb/api/collect/', { params });

  // 获取采集任务详情
  const getCollectDetail = (
    collectId: string,
    config?: { suppressErrorNotification?: boolean },
  ) => get(`/cmdb/api/collect/${collectId}/`, config);

  // 创建采集任务
  const createCollect = (params: any) =>
    post('/cmdb/api/collect/', params);

  // 更新采集任务
  const updateCollect = (collectId: string, params: any) =>
    put(`/cmdb/api/collect/${collectId}/`, params);

  // 删除采集任务
  const deleteCollect = (collectId: string) =>
    del(`/cmdb/api/collect/${collectId}/`);

  // 执行采集任务
  const executeCollect = (collectId: string) =>
    post(`/cmdb/api/collect/${collectId}/exec_task/`);

  const collectNow = (collectId: string) =>
    post(`/cmdb/api/collect/${collectId}/collect_now/`, {});

  const getCollectRun = (
    collectId: string,
    config?: { suppressErrorNotification?: boolean },
  ) => get(`/cmdb/api/collect/${collectId}/collect_run/`, config);

  const setCollectEnabled = (collectId: string, enabled: boolean) =>
    post(`/cmdb/api/collect/${collectId}/set_enabled/`, { enabled });

  const startAccessCheck = (collectId: string) =>
    post(`/cmdb/api/collect/${collectId}/access_check/`, {});

  const getAccessCheck = (
    collectId: string,
    config?: { suppressErrorNotification?: boolean }
  ) => get(`/cmdb/api/collect/${collectId}/access_check/`, config);


  // 获取采集任务信息
  const getCollectInfo = (collectId: string) =>
    get(`/cmdb/api/collect/${collectId}/info/`);

  // 获取采集模型树
  const getCollectModelTree = (config?: { suppressErrorNotification?: boolean }) =>
    get('/cmdb/api/collect/collect_model_tree/', config);

  // 获取模型实例
  const getCollectModelInstances = (params?: any) =>
    get('/cmdb/api/collect/model_instances/', { params });

  // 获取采集节点
  const getCollectNodes = (params?: any) =>
    get('/cmdb/api/collect/nodes/', { params });

  // 获取区域列表
  const getCollectRegions = (params: any) =>
    post('/cmdb/api/collect/list_regions', params);

  // 获取插件文档
  const getCollectModelDoc = (id: string) =>
    get('/cmdb/api/collect/collect_model_doc', { params: { id } });

  // 获取任务状态统计
  const getTaskStatus = () =>
    get('/cmdb/api/collect/task_status');

  // 获取采集任务聚合概览（卡片用）
  const getTaskOverview = () =>
    get('/cmdb/api/collect/task_overview/');

  const getCollectTaskNames = () =>
    get('/cmdb/api/collect/collect_task_names/');

  const getNetworkConfigBrands = () =>
    get('/cmdb/api/collect/network_config_file_supported_brands/');

  const saveUnknownSoidMappings = (
    collectId: string,
    params: { items: Array<{ soid: string; device_type: string; brand: string; model: string }> }
  ) => post(`/cmdb/api/collect/${collectId}/unknown_soid_mappings/`, params);

  const writeUnknownDevices = (collectId: string, params: { ip_addrs: string[] }) =>
    post(`/cmdb/api/collect/${collectId}/write_unknown_devices/`, params);

  // PC 发现连接测试（未落库表单直连，不写 CMDB）
  const pcTestConnection = (params: any) =>
    post('/cmdb/api/collect/pc_test_connection/', params);

  const listCollectReconcile = (modelId: string) =>
    get('/cmdb/api/collect_reconcile/', { params: { model_id: modelId } });
  const getCollectReconcile = (id: number) => get(`/cmdb/api/collect_reconcile/${id}/`);
  const createCollectReconcile = (params: {
    name: string;
    model_id: string;
    task_ids: number[];
    field_orders?: Record<string, number[]>;
  }) => post('/cmdb/api/collect_reconcile/', params);
  const updateCollectReconcile = (id: number, params: Record<string, unknown>) =>
    put(`/cmdb/api/collect_reconcile/${id}/`, params);
  const deleteCollectReconcile = (id: number) =>
    del(`/cmdb/api/collect_reconcile/${id}/`);
  const getReconcileCandidates = (modelId: string) =>
    get(`/cmdb/api/collect_reconcile/candidates/?model_id=${encodeURIComponent(modelId)}`);
  const saveReconcileStaleDays = (days: number) =>
    post('/cmdb/api/collect_reconcile/stale_days/', { days });

  return {
    getCollectList,
    getCollectDetail,
    createCollect,
    updateCollect,
    deleteCollect,
    executeCollect,
    collectNow,
    getCollectRun,
    setCollectEnabled,
    startAccessCheck,
    getAccessCheck,
    getCollectInfo,
    getCollectModelTree,
    getCollectModelInstances,
    getCollectNodes,
    getCollectRegions,
    getCollectModelDoc,
    getTaskStatus,
    getTaskOverview,
    getCollectTaskNames,
    getNetworkConfigBrands,
    saveUnknownSoidMappings,
    writeUnknownDevices,
    pcTestConnection,
    listCollectReconcile,
    getCollectReconcile,
    createCollectReconcile,
    updateCollectReconcile,
    deleteCollectReconcile,
    getReconcileCandidates,
    saveReconcileStaleDays,
  };
};
