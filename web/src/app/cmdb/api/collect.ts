import useApiClient from '@/utils/request';

export const useCollectApi = () => {
  const { get, post, put, del } = useApiClient();

  return {
    // 获取采集任务列表
    getCollectList: (params?: any) =>
      get('/cmdb/api/collect/', { params }),

    // 获取采集任务详情
    getCollectDetail: (
      collectId: string,
      config?: { suppressErrorNotification?: boolean },
    ) => get(`/cmdb/api/collect/${collectId}/`, config),

    // 创建采集任务
    createCollect: (params: any) =>
      post('/cmdb/api/collect/', params),

    // 更新采集任务
    updateCollect: (collectId: string, params: any) =>
      put(`/cmdb/api/collect/${collectId}/`, params),

    // 删除采集任务
    deleteCollect: (collectId: string) =>
      del(`/cmdb/api/collect/${collectId}/`),

    // 执行采集任务
    executeCollect: (collectId: string) =>
      post(`/cmdb/api/collect/${collectId}/exec_task/`),
    collectNow: (collectId: string) =>
      post(`/cmdb/api/collect/${collectId}/collect_now/`, {}),
    getCollectRun: (
      collectId: string,
      config?: { suppressErrorNotification?: boolean },
    ) => get(`/cmdb/api/collect/${collectId}/collect_run/`, config),

    setCollectEnabled: (collectId: string, enabled: boolean) =>
      post(`/cmdb/api/collect/${collectId}/set_enabled/`, { enabled }),
    startAccessCheck: (collectId: string) =>
      post(`/cmdb/api/collect/${collectId}/access_check/`, {}),
    getAccessCheck: (
      collectId: string,
      config?: { suppressErrorNotification?: boolean }
    ) => get(`/cmdb/api/collect/${collectId}/access_check/`, config),

    // 获取采集任务信息
    getCollectInfo: (collectId: string) =>
      get(`/cmdb/api/collect/${collectId}/info/`),

    // 获取采集模型树
    getCollectModelTree: (config?: { suppressErrorNotification?: boolean }) =>
      get('/cmdb/api/collect/collect_model_tree/', config),

    // 获取模型实例
    getCollectModelInstances: (params?: any) =>
      get('/cmdb/api/collect/model_instances/', { params }),

    // 获取采集节点
    getCollectNodes: (params?: any) =>
      get('/cmdb/api/collect/nodes/', { params }),

    // 获取区域列表
    getCollectRegions: (params: any) =>
      post('/cmdb/api/collect/list_regions', params),

    // 获取插件文档
    getCollectModelDoc: (id: string) =>
      get('/cmdb/api/collect/collect_model_doc', { params: { id } }),

    // 获取任务状态统计
    getTaskStatus: () =>
      get('/cmdb/api/collect/task_status'),

    // 获取采集任务聚合概览（卡片用）
    getTaskOverview: () =>
      get('/cmdb/api/collect/task_overview/'),
    getCollectTaskNames: () =>
      get('/cmdb/api/collect/collect_task_names/'),
    getNetworkConfigBrands: () =>
      get('/cmdb/api/collect/network_config_file_supported_brands/'),
    saveUnknownSoidMappings: (
      collectId: string,
      params: { items: Array<{ soid: string; device_type: string; brand: string; model: string }> }
    ) => post(`/cmdb/api/collect/${collectId}/unknown_soid_mappings/`, params),

    writeUnknownDevices: (collectId: string, params: { ip_addrs: string[] }) =>
      post(`/cmdb/api/collect/${collectId}/write_unknown_devices/`, params),

    // PC 发现连接测试（未落库表单直连，不写 CMDB）
    pcTestConnection: (params: any) =>
      post('/cmdb/api/collect/pc_test_connection/', params),
    listCollectReconcile: (modelId: string) =>
      get('/cmdb/api/collect_reconcile/', { params: { model_id: modelId } }),
    getCollectReconcile: (id: number) => get(`/cmdb/api/collect_reconcile/${id}/`),
    createCollectReconcile: (params: {
      name: string;
      model_id: string;
      task_ids: number[];
      field_orders?: Record<string, number[]>;
    }) => post('/cmdb/api/collect_reconcile/', params),

    updateCollectReconcile: (id: number, params: Record<string, unknown>) =>
      put(`/cmdb/api/collect_reconcile/${id}/`, params),
    deleteCollectReconcile: (id: number) =>
      del(`/cmdb/api/collect_reconcile/${id}/`),
    getReconcileCandidates: (modelId: string) =>
      get(`/cmdb/api/collect_reconcile/candidates/?model_id=${encodeURIComponent(modelId)}`),
    saveReconcileStaleDays: (days: number) =>
      post('/cmdb/api/collect_reconcile/stale_days/', { days }),
  };
};
