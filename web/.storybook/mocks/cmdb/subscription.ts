import type { SubscriptionRule } from '@/app/cmdb/types/subscription';

const instances = [
  { inst_uuid: '00000000-0000-4000-8000-000000000012', inst_name: 'gateway-01' },
  { inst_uuid: '00000000-0000-4000-8000-000000000029', inst_name: 'worker-29' },
];

const rules: SubscriptionRule[] = [{
  id: 101,
  name: 'Host change notifications',
  organization: 1,
  model_id: 'bk_host',
  filter_type: 'instances',
  instance_filter: { instance_uuids: instances.map((instance) => instance.inst_uuid) },
  trigger_types: ['attribute_change'],
  trigger_config: { attribute_change: { fields: ['bk_inst_name', 'bk_cloud_id'] } },
  recipients: { users: [1001, 1002] },
  channel_ids: [11],
  is_enabled: true,
  last_triggered_at: '2026-06-29T18:20:00Z',
  last_check_time: '2026-06-29T18:10:00Z',
  created_by: 'ops-admin',
  created_at: '2026-06-15T08:00:00Z',
  updated_by: 'ops-admin',
  updated_at: '2026-06-29T18:20:00Z',
  can_manage: true,
}];

const common = {
  userList: [
    { id: '1001', username: 'ops-admin', display_name: 'Ops Admin' },
    { id: '1002', username: 'oncall-a', display_name: 'Oncall A' },
  ],
  modelList: [
    { model_id: 'bk_host', model_name: 'Host' },
    { model_id: 'bk_process', model_name: 'Process' },
  ],
};
const assets = { cloud_list: [{ proxy_id: '1', proxy_name: 'Shanghai' }] };
const modelApi = {
  getModelAttrGroupsFullInfo: async () => ({
    groups: [{
      attrs: [
        { attr_id: 'bk_inst_name', attr_name: 'Instance Name', attr_type: 'str' },
        { attr_id: 'bk_cloud_id', attr_name: 'Cloud Region', attr_type: 'cloud' },
      ],
    }],
  }),
  getModelAssociations: async () => [{ src_model_id: 'bk_host', dst_model_id: 'bk_process' }],
};

const noop = async () => undefined;

export const useSubscriptionList = () => ({
  rules,
  loading: false,
  pagination: { current: 1, pageSize: 10, total: rules.length },
  fetchRules: noop,
  refresh: noop,
});

export const useSubscriptionMutation = () => ({
  submitting: false,
  createRule: noop,
  updateRule: noop,
  deleteRule: noop,
  toggleRule: noop,
});

export const useCommon = () => common;
export const useModelApi = () => modelApi;
export const useInstanceApi = () => ({ searchInstances: async () => ({ insts: instances }) });
export const useChannelApi = () => ({ getChannelData: async () => [{ id: 11, name: 'Email' }] });
export default function useAssetDataStore<T>(select: (state: typeof assets) => T) {
  return select(assets);
}
