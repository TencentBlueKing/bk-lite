import { metricDisplay } from '../../metricDisplay';

export const useActiveDirectoryConfig = () => {
  return {
    instance_type: 'active_directory',
    dashboardDisplay: metricDisplay([
      { indexId: 'ad_ldap_successful_binds_persec', displayType: 'single', width: '15%' },
      { indexId: 'ad_ldap_client_sessions', displayType: 'single', width: '15%' },
      { indexId: 'ad_ldap_bind_time', displayType: 'single', width: '15%' },
      { indexId: 'ad_ds_threads_in_use', displayType: 'single', width: '15%' },
      { indexId: 'ad_ldap_probe_result_code', displayType: 'single', width: '15%', displayDimension: ['endpoint'] }
    ]),
    groupIds: {
      list: ['instance_id'],
      default: ['instance_id']
    },
    collectTypes: {
      'Active Directory': 'host'
    }
  };
};
