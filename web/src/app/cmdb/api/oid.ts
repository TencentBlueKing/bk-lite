import useApiClient from '@/utils/request';

export const useOidApi = () => {
  const { get, post, put, del } = useApiClient();

  return {
    // 获取OID列表
    getOidList: (params?: any) =>
      get('/cmdb/api/oid/', { params }),

    // 创建OID
    createOid: (params: any) =>
      post('/cmdb/api/oid/', params),

    // 更新OID
    updateOid: (oidId: string, params: any) =>
      put(`/cmdb/api/oid/${oidId}/`, params),

    // 删除OID
    deleteOid: (oidId: string) =>
      del(`/cmdb/api/oid/${oidId}/`),
  };
};
