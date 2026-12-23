import useApiClient from '@/utils/request';

export const useChangeRecordApi = () => {
  const { get } = useApiClient();

  return {
    // 获取变更记录列表
    getChangeRecords: (params?: any) =>
      get('/cmdb/api/change_record', { params }),

    // 获取指定实例的变更记录
    getInstanceChangeRecords: (params: any) =>
      get('/cmdb/api/change_record/', { params }),

    // 获取变更记录详情
    getChangeRecordDetail: (recordId: string | number) =>
      get(`/cmdb/api/change_record/${recordId}/`),

    // 获取变更记录枚举数据
    getChangeRecordEnumData: () =>
      get('/cmdb/api/change_record/enum_data/'),

    // 获取变更场景枚举
    getChangeRecordScenarioEnum: () =>
      get('/cmdb/api/change_record/enum_scenarios/'),

    // 导出变更记录（按当前过滤条件）
    exportChangeRecords: (params?: any) =>
      get('/cmdb/api/change_record/export/', { params, responseType: 'blob' }),
  };
};
