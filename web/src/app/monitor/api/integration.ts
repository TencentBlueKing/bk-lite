import useApiClient from '@/utils/request';
import { useMemo } from 'react';
import { TreeSortData } from '@/app/monitor/types';
import {
  OrderParam,
  NodeConfigParam,
  InstanceInfo,
  FlowAssetPayload,
  FlowDetectParams,
  FlowGuideParams,
  FlowIntegrationApi,
  K3sCommandData,
  K3sVerificationResult,
  PluginGuideDoc,
  CollectorPackStatus,
  SnmpCollectTemplateDoc,
} from '@/app/monitor/types/integration';
import { AxiosRequestConfig } from 'axios';
import {
  demoPolicyGroupMembers,
  demoPolicyGroups,
  withMonitorUiDemoFallback,
} from '@/app/monitor/utils/uiDemoMock';

const useIntegrationApi = () => {
  const { get, post, del, put } = useApiClient();
  return useMemo(
    () => ({
      getPolicyGroups: async (
        params: {
          monitor_object_id?: React.Key;
          create_default?: boolean;
          plugin_id?: React.Key;
          collect_type?: string;
          name?: string;
          page?: number;
          page_size?: number;
        } = {}
      ) => {
        const { create_default, ...rest } = params;
        return await withMonitorUiDemoFallback(
          () => get(`/monitor/api/policy_group/`, {
            params: {
              ...rest,
              ...(create_default === false ? { create_default: 'false' } : {}),
            },
          }),
          () => demoPolicyGroups({ ...params, create_default })
        );
      },
      getPolicyGroupInstanceGroups: async (instanceIds: string[]) => {
        return await get(`/monitor/api/policy_group/instance_groups/`, {
          params: { instance_ids: JSON.stringify(instanceIds) },
        });
      },
      getPolicyGroupMembers: async (groupId: number | string) => {
        return await withMonitorUiDemoFallback(
          () => get(`/monitor/api/policy_group/members/`, {
            params: { group_id: groupId },
          }),
          () => demoPolicyGroupMembers()
        );
      },
      getPolicyGroupMembership: async (instanceId: string) => {
        return await get(`/monitor/api/policy_group/membership/`, {
          params: { instance_id: instanceId },
        });
      },
      joinPolicyGroup: async (groupId: number, instanceIds: string[]) => {
        return await post(`/monitor/api/policy_group/join/`, {
          group_id: groupId,
          instance_ids: instanceIds,
        });
      },
      leavePolicyGroup: async (instanceIds: string[]) => {
        return await post(`/monitor/api/policy_group/leave/`, {
          instance_ids: instanceIds,
        });
      },
      updatePolicyGroupRule: async (payload: {
        group_id: number;
        rule_id: number;
        threshold?: unknown;
        condition_thresholds?: Record<string, unknown>;
        trigger_count?: number;
        recovery_condition?: number;
        recovery_threshold?: { method?: string; value?: number | null } | Record<string, never>;
        alert_name?: string;
      }) => {
        return await post(`/monitor/api/policy_group/update_rule/`, payload);
      },
      updatePolicyGroupDetection: async (payload: {
        group_id: number;
        schedule?: { type: string; value: number };
        no_data?: {
          enabled: boolean;
          period?: { type: string; value: number };
          level?: string;
          alert_name?: string;
          recovery_period?: { type: string; value: number };
        };
      }) => {
        return await post(`/monitor/api/policy_group/update_detection/`, payload);
      },
      updatePolicyGroupNotice: async (payload: {
        group_id: number;
        notice: boolean;
        notice_type?: string;
        notice_type_ids?: number[];
        notice_users?: Array<string | number>;
        handlers?: Array<string | number>;
      }) => {
        return await post(`/monitor/api/policy_group/update_notice/`, payload);
      },
      updatePolicyGroupEnable: async (groupId: number, enable: boolean) => {
        return await post(`/monitor/api/policy_group/update_enable/`, {
          group_id: groupId,
          enable,
        });
      },
      copyPolicyGroup: async (groupId: number, name: string) => {
        return await post(`/monitor/api/policy_group/copy_group/`, {
          group_id: groupId,
          name,
        });
      },
      setDefaultPolicyGroup: async (groupId: number) => {
        return await post(`/monitor/api/policy_group/set_default/`, {
          group_id: groupId,
        });
      },
      deletePolicyGroup: async (groupId: number) => {
        return await post(`/monitor/api/policy_group/delete_group/`, {
          group_id: groupId,
        });
      },
      createPolicyGroup: async (payload: { name: string; template_ids: number[] }) => {
        return await post(`/monitor/api/policy_group/create_from_templates/`, payload);
      },
      setPolicyGroupTemplates: async (payload: { group_id: number; template_ids: number[] }) => {
        return await post(`/monitor/api/policy_group/set_templates/`, payload);
      },
      createStandalonePolicy: async (instanceId: string, templateId: number) => {
        return await post(`/monitor/api/policy_group/create_standalone/`, {
          instance_id: instanceId,
          template_id: templateId,
        });
      },
      getInstanceGroupRule: async (
        params: {
          monitor_object_id?: React.Key;
        } = {},
        config?: AxiosRequestConfig
      ) => {
        return await get(`/monitor/api/organization_rule/`, {
          params,
          ...config,
        });
      },
      getCloudRegionList: async (params = {}) => {
        return await get(`/monitor/api/manual_collect/cloud_region_list/`, {
          params,
        });
      },
      getInstanceChildConfig: async (data: {
        instance_id?: string | number;
        instance_type?: string;
        collect_type?: string;
        collector?: string;
        monitor_plugin_id?: string | number;
      }) => {
        return await post(`/monitor/api/node_mgmt/get_instance_asso_config/`, data);
      },
      getMonitorNodeList: async (data: {
        cloud_region_id?: number;
        page?: number;
        page_size?: number;
        is_active?: boolean;
        keyword?: string;
        monitor_plugin_id?: string | number;
      }) => {
        return await post('/monitor/api/node_mgmt/nodes/', data);
      },
      updateMonitorObject: async (data: TreeSortData[]) => {
        return await post(`/monitor/api/monitor_object/order/`, data);
      },
      importMonitorPlugin: async (data: any) => {
        return await post(`/monitor/api/monitor_plugin/import/`, data);
      },
      importMonitorMetrics: async (data: {
        monitor_plugin: number;
        monitor_object: number;
        metrics: unknown[];
        on_conflict?: 'update_custom' | 'skip';
        dry_run?: boolean;
      }) => {
        return await post('/monitor/api/metrics/import/', data, {
          suppressErrorNotification: true,
        });
      },
      exportMonitorMetrics: async (params: {
        monitor_plugin_id: number;
        monitor_object_id: number;
        include_self_monitor?: boolean;
      }) => {
        return await get('/monitor/api/metrics/export/', { params });
      },
      updateMetricsGroup: async (data: OrderParam[]) => {
        return await post('/monitor/api/metrics_group/set_order/', data);
      },
      updateMonitorMetrics: async (data: OrderParam[]) => {
        return await post('/monitor/api/metrics/set_order/', data);
      },
      batchUpdateMonitorMetrics: async (data: {
        monitor_plugin: number;
        items: Array<{
          id: number;
          display_name?: string;
          metric_group?: number;
          unit?: string;
          data_type?: string;
          description?: string;
          dimensions?: string[];
        }>;
      }) => {
        return await post('/monitor/api/metrics/batch_update/', data, {
          suppressErrorNotification: true,
        });
      },
      updateNodeChildConfig: async (data: NodeConfigParam) => {
        return await post(
          '/monitor/api/node_mgmt/batch_setting_node_child_config/',
          data
        );
      },
      checkMonitorInstance: async (
        id: string,
        data: {
          instance_id: string | number;
          instance_name: string;
        }
      ) => {
        return await post(
          `/monitor/api/monitor_instance/${id}/check_monitor_instance/`,
          data
        );
      },
      deleteInstanceGroupRule: async (
        id: number | string,
        params: {
          del_instance_org: boolean;
        }
      ) => {
        return await del(`/monitor/api/organization_rule/${id}/`, { params });
      },
      deleteMonitorInstance: async (data: {
        instance_ids: React.Key[];
        clean_child_config: boolean;
      }) => {
        return await post(
          `/monitor/api/monitor_instance/remove_monitor_instance/`,
          data
        );
      },
      clearRemovedCollector: async (data: { instance_id: React.Key }) => {
        return await post(
          '/monitor/api/monitor_instance/clear_removed_collector/',
          data
        );
      },
      reassignCollectorNode: async (data: {
        instance_id: React.Key;
        node_id: string;
      }) => {
        return await post(
          '/monitor/api/monitor_instance/reassign_collector_node/',
          data
        );
      },
      unbindMonitorPlugin: async (data: {
        instance_id: React.Key;
        monitor_plugin_id: React.Key;
      }) => {
        return await post(
          `/monitor/api/monitor_instance/unbind_monitor_plugin/`,
          data
        );
      },
      deleteMonitorMetrics: async (id: string | number) => {
        return await del(`/monitor/api/metrics/${id}/`);
      },
      deleteMetricsGroup: async (id: string | number) => {
        return await del(`/monitor/api/metrics_group/${id}/`);
      },
      getConfigContent: async (data: { ids: string[] }) => {
        return await post('/monitor/api/node_mgmt/get_config_content/', data);
      },
      getPluginChildConfig: async (data: {
        monitor_plugin_id: string | number;
      }) => {
        return await post('/monitor/api/node_mgmt/get_plugin_child_config/', data);
      },
      updateMonitorInstance: async (data: InstanceInfo) => {
        return await post(
          '/monitor/api/monitor_instance/update_monitor_instance/',
          data
        );
      },
      setInstancesGroup: async (data: {
        instance_ids: React.Key[];
        organizations: React.Key[];
      }) => {
        return await post(
          `/monitor/api/monitor_instance/set_instances_organizations/`,
          data
        );
      },
      getUiTemplate: async (data: { id: React.Key }) => {
        return await get(`/monitor/api/monitor_plugin/${String(data.id)}/ui_template/`);
      },
      getTemplateAccessGuide: async (
        id: React.Key,
        params: { organization_id: React.Key; cloud_region_id: React.Key }
      ) => {
        return await get(`/monitor/api/monitor_plugin/${String(id)}/access_guide/`, {
          params,
        });
      },
      getPluginGuide: async (id: React.Key): Promise<PluginGuideDoc> => {
        return await get(`/monitor/api/monitor_plugin/${String(id)}/guide/`);
      },
      getCollectorPackStatus: async (
        id: React.Key
      ): Promise<CollectorPackStatus> => {
        return await get(
          `/monitor/api/monitor_plugin/${String(id)}/collector_pack_status/`
        );
      },
      createCustomTemplate: async (data: Record<string, any>) => {
        return await post(`/monitor/api/monitor_plugin/`, data);
      },
      updateCustomTemplate: async (id: React.Key, data: Record<string, any>) => {
        return await put(`/monitor/api/monitor_plugin/${String(id)}/`, data);
      },
      deleteCustomTemplate: async (id: React.Key) => {
        return await del(`/monitor/api/monitor_plugin/${String(id)}/`);
      },
      restoreBuiltinPlugin: async (id: React.Key) => {
        return await post(`/monitor/api/monitor_plugin/${String(id)}/restore_builtin/`);
      },
      updateCollectTemplateConfigs: async (data: {
        instance_ids: React.Key[];
        monitor_plugin_id?: React.Key;
        discard_hand_edited?: boolean;
        force_redispatch?: boolean;
      }) => {
        return await post(
          '/monitor/api/node_mgmt/update_collect_template_configs/',
          data
        );
      },
      getUiTemplateByParams: async (params: {
        collector: string;
        collect_type: string;
        monitor_object_id: string;
        monitor_plugin_id?: string | number;
      }) => {
        return await get(`/monitor/api/monitor_plugin/ui_template_by_params/`, {
          params,
        });
      },
      getUiTemplateByPlugin: async (pluginId: React.Key) => {
        return await get(`/monitor/api/monitor_plugin/${String(pluginId)}/ui_template/`);
      },
      getSnmpCollectTemplate: async (
        pluginId: React.Key
      ): Promise<SnmpCollectTemplateDoc> => {
        return await get(`/monitor/api/monitor_plugin/${String(pluginId)}/collect_template/`);
      },
      updateSnmpCollectTemplate: async (
        pluginId: React.Key,
        data: { content: string }
      ): Promise<SnmpCollectTemplateDoc> => {
        return await put(`/monitor/api/monitor_plugin/${String(pluginId)}/collect_template/`, data);
      },
      getSqlCollectTemplate: async (pluginId: React.Key) => {
        return await get(`/monitor/api/monitor_plugin/${String(pluginId)}/collect_template/`);
      },
      updateSqlCollectTemplate: async (pluginId: React.Key, data: Record<string, any>) => {
        return await put(`/monitor/api/monitor_plugin/${String(pluginId)}/collect_template/`, data);
      },
      getInstanceListByPrimaryObject: async (
        params: {
          id?: React.Key;
          page?: number;
          page_size?: number;
          name?: string;
          vm_params?: Record<string, string | string[]>;
          unassigned?: boolean;
          need_update?: boolean;
          monitor_plugin_id?: React.Key;
          chain_problem?: 1 | boolean;
        } = {},
        config?: AxiosRequestConfig
      ) => {
        const { id, ...rest } = params;
        return await post(
          `/monitor/api/monitor_instance/${String(id)}/list_by_primary_object/`,
          rest,
          config
        );
      },
      createK8sInstance: async (
        params: {
          organizations?: React.Key[];
          id?: string;
          name?: string;
          monitor_object_id?: React.Key;
          interval?: number;
        } = {}
      ) => {
        return await post(
          `/monitor/api/manual_collect/create_manual_instance/`,
          params
        );
      },
      getK8sCommand: async (
        params: {
          instance_id?: string;
          cloud_region_id?: React.Key;
          interval?: number;
          image_registry_prefix?: string;
          tolerations?:
            | { key: string; effect: 'NoSchedule' | 'NoExecute'; value?: string }[]
            | null;
        } = {}
      ) => {
        return await post(
          `/monitor/api/manual_collect/generate_install_command`,
          params
        );
      },
      checkCollectStatus: async (
        params: {
          instance_id?: string;
          monitor_object_id?: React.Key;
        } = {}
      ) => {
        return await post(
          `/monitor/api/manual_collect/check_collect_status/`,
          params
        );
      },
      createK3sInstance: async (params: {
        organizations: React.Key[];
        instance_id: string;
        name: string;
        monitor_object_id: React.Key;
      }): Promise<{ instance_id: string }> => {
        return await post(
          '/monitor/api/k3s_onboarding/create_instance/',
          params
        );
      },
      getK3sCommands: async (params: {
        instance_id: string;
        cloud_region_id: React.Key;
      }): Promise<Omit<K3sCommandData, 'monitor_object_id' | 'instance_id' | 'cloud_region_id'>> => {
        return await post(
          '/monitor/api/k3s_onboarding/install_command/',
          params
        );
      },
      verifyK3sReporting: async (
        instanceId: string
      ): Promise<K3sVerificationResult> => {
        return await get('/monitor/api/k3s_onboarding/verify/', {
          params: { instance_id: instanceId },
        });
      },
      createFlowAsset: async (data: FlowAssetPayload) => {
        return await post('/monitor/api/manual_collect/flow_asset/', data);
      },
      updateFlowAsset: async (
        data: Partial<FlowAssetPayload> & { instance_id: string }
      ) => {
        return await post('/monitor/api/manual_collect/flow_asset/update/', data);
      },
      getFlowGuide: async (params: FlowGuideParams) => {
        return await post('/monitor/api/manual_collect/flow_access_guide/', params);
      },
      detectFlowStatus: async (data: FlowDetectParams) => {
        return await post('/monitor/api/manual_collect/flow_detect_status/', data);
      },
      createCollectDetectTask: async (data: Record<string, any>) => {
        return await post('/monitor/api/collect_detect/', data);
      },
      getCollectDetectTask: async (taskId: React.Key) => {
        return await get(`/monitor/api/collect_detect/${String(taskId)}/`);
      },
      listQcloudRegions: async (data: {
        username?: string;
        password?: string;
        collect_config_id?: string;
        collect_config_ids?: string[];
        cloud_region_id?: number | string;
        vault_credential_id?: string;
      }) => {
        return await post('/monitor/api/monitor_plugin/qcloud_regions/', data, {
          suppressErrorNotification: true,
        });
      },
      listAliyunRegions: async (data: {
        username?: string;
        password?: string;
        collect_config_id?: string;
        collect_config_ids?: string[];
        cloud_region_id?: number | string;
        vault_credential_id?: string;
      }) => {
        return await post('/monitor/api/monitor_plugin/aliyun_regions/', data, {
          suppressErrorNotification: true,
        });
      },
    } satisfies FlowIntegrationApi),
    [del, get, post, put]
  );
};

export default useIntegrationApi;
