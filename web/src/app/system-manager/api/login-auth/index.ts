import { bindDelete, bindQuery, bindUpdate } from '@/utils/bindRequest';
import useApiClient from '@/utils/request';

export interface LoginAuthBinding {
  id: number;
  name: string;
  integration_instance: number;
  integration_instance_name: string;
  provider_key?: string;
  dependency_status: {
    available: boolean;
    reason: '' | 'instance_disabled' | 'instance_not_ready' | 'capability_disabled' | 'capability_not_ready';
  };
  icon: string;
  description: string;
  order: number;
  enabled: boolean;
  external_field: string;
  platform_field: 'username' | 'phone' | 'email';
  unmatched_user_action: 'deny' | 'create';
  default_group_name: string;
  default_group_id?: number | null;
  created_by?: string;
  created_at?: string;
  updated_by?: string;
  updated_at?: string;
}

export interface AvailableInstance {
  id: number;
  name: string;
  provider_key: string;
  provider_name: string;
}

export interface LoginAuthBindingPayload {
  name: string;
  integration_instance: number;
  icon?: string;
  description?: string;
  order?: number;
  enabled?: boolean;
  external_field: string;
  platform_field: 'username' | 'phone' | 'email';
  unmatched_user_action: 'deny' | 'create';
  default_group_name?: string;
  default_group_id?: number | null;
}

export const useLoginAuthApi = () => {
  const { get, post, patch, del } = useApiClient();

  const getLoginAuthBindings = bindQuery<any>(get, '/system_mgmt/login_auth_binding/');

  async function createLoginAuthBinding(
    data: LoginAuthBindingPayload
  ): Promise<LoginAuthBinding> {
    return await post('/system_mgmt/login_auth_binding/', data);
  }

  const updateLoginAuthBinding = bindUpdate<number, Partial<LoginAuthBindingPayload>, LoginAuthBinding>(
    patch,
    '/system_mgmt/login_auth_binding/',
  );

  const deleteLoginAuthBinding = bindDelete<number, void>(del, '/system_mgmt/login_auth_binding/');

  async function getAvailableInstances(): Promise<AvailableInstance[]> {
    return await get('/system_mgmt/integration_instance/available_instances/', {
      params: { capability: 'login_auth' },
    });
  }

  return {
    getLoginAuthBindings,
    createLoginAuthBinding,
    updateLoginAuthBinding,
    deleteLoginAuthBinding,
    getAvailableInstances,
  };
};
