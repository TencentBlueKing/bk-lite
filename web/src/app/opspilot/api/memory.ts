import useApiClient from '@/utils/request';

// Storage engine types
export type StorageType = 'local' | 'mem0' | 'zep' | 'custom';

export interface MemorySpace {
  id: number;
  name: string;
  introduction: string;
  scope: 'personal' | 'team';
  team: number[];
  write_rule: string;
  default_model: string;
  memory_count: number;
  storage_type: StorageType;
  storage_config: Record<string, unknown>;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface WorkflowMemorySpaceOption {
  id: number;
  name: string;
  scope: 'personal' | 'team';
  default_model: string;
}

export interface Memory {
  id: number;
  memory_space: number;
  title: string;
  content: string;
  content_length?: number;
  content_offset?: number;
  content_truncated?: boolean;
  owner_username: string;
  owner_domain: string;
  created_by: string;
  created_at: string;
  updated_at: string;
}

// Engine types
export interface MemoryEngineInfo {
  type: StorageType;
  name: string;
  description: string;
  available: boolean;
}

export interface EngineConfigField {
  name: string;
  label: string;
  type: 'text' | 'password' | 'number' | 'select' | 'json';
  required: boolean;
  encrypted?: boolean;
  default?: unknown;
  placeholder?: string;
  options?: Array<{ value: string; label: string }>;
}

export interface EngineConfigSchema {
  type: StorageType;
  name: string;
  description: string;
  fields: EngineConfigField[];
}

export interface TestConnectionResult {
  success: boolean;
  message: string;
}

export const useMemoryApi = () => {
  const { get, post, put, del, patch } = useApiClient();

  return {
    fetchMemorySpaces: async (): Promise<MemorySpace[]> => await get('/opspilot/memory_mgmt/memory_space/'),
    fetchWorkflowMemorySpaces: async (): Promise<WorkflowMemorySpaceOption[]> => {
      const res = await get('/opspilot/memory_mgmt/memory_space/workflow_options/');
      return res.data || res;
    },

    fetchMemorySpace: async (id: number): Promise<MemorySpace> => {
      const res = await get(`/opspilot/memory_mgmt/memory_space/${id}/`);
      return res.data || res;
    },

    createMemorySpace: async (data: Partial<MemorySpace>): Promise<MemorySpace> =>
      await post('/opspilot/memory_mgmt/memory_space/', data),
    updateMemorySpace: async (id: number, data: Partial<MemorySpace>): Promise<MemorySpace> =>
      await put(`/opspilot/memory_mgmt/memory_space/${id}/`, data),
    deleteMemorySpace: async (id: number) => await del(`/opspilot/memory_mgmt/memory_space/${id}/`),
    fetchMemories: async (memorySpaceId?: number): Promise<Memory[]> => {
      const params = memorySpaceId ? `?memory_space=${memorySpaceId}` : '';
      return await get(`/opspilot/memory_mgmt/memory/${params}`);
    },

    fetchMemory: async (
      id: number,
      options?: { contentLimit?: number; contentOffset?: number }
    ): Promise<Memory> => {
      const params = new URLSearchParams();
      if (options?.contentLimit) {
        params.set('content_limit', String(options.contentLimit));
      }
      if (options?.contentOffset != null) {
        params.set('content_offset', String(options.contentOffset));
      }
      const query = params.toString();
      const res = await get(`/opspilot/memory_mgmt/memory/${id}/${query ? `?${query}` : ''}`);
      return res.data || res;
    },

    createMemory: async (data: Partial<Memory>): Promise<Memory> =>
      await post('/opspilot/memory_mgmt/memory/', data),
    updateMemory: async (
      id: number,
      data: Partial<Memory> & {
        content_offset?: number;
        content_replace_length?: number;
        expected_updated_at?: string;
      }
    ): Promise<Memory> => await patch(`/opspilot/memory_mgmt/memory/${id}/`, data),

    deleteMemory: async (id: number) => await del(`/opspilot/memory_mgmt/memory/${id}/`),
    testMemoryWrite: async (data: {
      input: string;
      write_rule: string;
      model_id: number;
      reference_memory_id?: number
    }): Promise<{ result: string }> =>
      await post('/opspilot/memory_mgmt/memory_space/test_write/', data),

    // Engine APIs
    // Memory Engine APIs
    fetchMemoryEngines: async (): Promise<MemoryEngineInfo[]> =>
      await get('/opspilot/memory_mgmt/memory_engines/'),
    fetchEngineSchema: async (engineType: StorageType): Promise<EngineConfigSchema> =>
      await get(`/opspilot/memory_mgmt/memory_engines/${engineType}/schema/`),
    testEngineConnection: async (
      engineType: StorageType,
      config: Record<string, unknown>
    ): Promise<TestConnectionResult> =>
      await post(`/opspilot/memory_mgmt/memory_engines/${engineType}/test/`, config),
  };
};
