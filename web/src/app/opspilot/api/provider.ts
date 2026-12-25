import useApiClient from '@/utils/request';
import {GroupOrderPayload, Model, ModelGroup, ModelGroupPayload, ModelVendor, ModelVendorPayload, ProtocolType, VendorType,} from '../types/provider';

export const useProviderApi = () => {
  const { get, post, put, del, patch } = useApiClient();

  interface TestVendorConnectionPayload {
    api_base: string;
    skip_ssl_verify?: boolean;
    api_key?: string;
    password_changed?: boolean;
    original_id?: number;
    protocol_type?: ProtocolType;
    vendor_type?: VendorType;
  }

  return {
    fetchModels: async (type: string, params?: Record<string, unknown>): Promise<Model[]> =>
      get(`/opspilot/model_provider_mgmt/${type}/`, params ? { params } : undefined),
    fetchModelsByVendor: async (type: string, vendorId: number, search?: string): Promise<Model[]> => {
      const params: Record<string, unknown> = { vendor: vendorId };
      const keyword = search?.trim();
      if (keyword) {
        params.search = keyword;
      }
      return get(`/opspilot/model_provider_mgmt/${type}/by_vendor/`, { params });
    },

    fetchModelDetail: async (type: string, id: number): Promise<Model> =>
      get(`/opspilot/model_provider_mgmt/${type}/${id}/`),
    addProvider: async (type: string, payload: Record<string, unknown>): Promise<Model> =>
      post(`/opspilot/model_provider_mgmt/${type}/`, payload),
    updateProvider: async (type: string, id: number, payload: Record<string, unknown>): Promise<Model> =>
      put(`/opspilot/model_provider_mgmt/${type}/${id}/`, payload),
    patchProvider: async (type: string, id: number, payload: Record<string, unknown>): Promise<Model> =>
      patch(`/opspilot/model_provider_mgmt/${type}/${id}/`, payload),
    deleteProvider: async (type: string, id: number): Promise<void> => {
      await del(`/opspilot/model_provider_mgmt/${type}/${id}/`);
    },
    fetchVendors: async (params?: Record<string, unknown>): Promise<ModelVendor[]> =>
      get('/opspilot/model_provider_mgmt/model_vendor/', params ? { params } : undefined),
    fetchVendorDetail: async (id: number): Promise<ModelVendor> =>
      get(`/opspilot/model_provider_mgmt/model_vendor/${id}/`),
    createVendor: async (payload: ModelVendorPayload): Promise<ModelVendor> =>
      post('/opspilot/model_provider_mgmt/model_vendor/', payload),
    updateVendor: async (id: number, payload: Partial<ModelVendorPayload>): Promise<ModelVendor> =>
      put(`/opspilot/model_provider_mgmt/model_vendor/${id}/`, payload),
    patchVendor: async (id: number, payload: Partial<ModelVendorPayload>): Promise<ModelVendor> =>
      patch(`/opspilot/model_provider_mgmt/model_vendor/${id}/`, payload),
    deleteVendor: async (id: number): Promise<void> => {
      await del(`/opspilot/model_provider_mgmt/model_vendor/${id}/`);
    },
    testVendorConnection: async (payload: TestVendorConnectionPayload): Promise<{ success: boolean; message?: string }> => {
      try {
        await post('/opspilot/model_provider_mgmt/model_vendor/test_connection/', payload);
        return { success: true };
      } catch (err: any) {
        return { success: false, message: err?.message };
      }
    },

    syncVendorModels: async (id: number): Promise<void> => {
      await post(`/opspilot/model_provider_mgmt/model_vendor/${id}/sync_models/`, undefined, {
        suppressErrorNotification: true,
      });
    },

    fetchModelGroups: async (_type: string, provider_type?: string): Promise<ModelGroup[]> => {
      const params = provider_type ? { provider_type } : {};
      return get(`/opspilot/model_provider_mgmt/model_type/`, { params });
    },

    createModelGroup: async (_type: string, payload: ModelGroupPayload): Promise<ModelGroup> =>
      post(`/opspilot/model_provider_mgmt/model_type/`, payload),
    updateModelGroup: async (_type: string, groupId: string, payload: Partial<ModelGroupPayload>): Promise<ModelGroup> =>
      put(`/opspilot/model_provider_mgmt/model_type/${groupId}/`, payload),
    deleteModelGroup: async (_type: string, groupId: string): Promise<void> => {
      await del(`/opspilot/model_provider_mgmt/model_type/${groupId}/`);
    },
    updateGroupOrder: async (_type: string, payload: GroupOrderPayload): Promise<ModelGroup> =>
      put(`/opspilot/model_provider_mgmt/model_type/change_index/`, payload),
  };
};
