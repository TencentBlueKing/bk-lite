import { metricObject, groupByFields, metricTiles } from '../../metricDisplay';

export const useActiveDirectoryConfig = () => metricObject('active_directory', groupByFields('instance_id'), [
  ...metricTiles(
    { displayType: 'single', width: '15%' },
    'ad_ldap_successful_binds_persec',
    'ad_ldap_client_sessions',
    'ad_ldap_bind_time',
    'ad_ds_threads_in_use'
  ),
  { indexId: 'ad_ldap_probe_result_code', displayType: 'single', width: '15%', displayDimension: ['endpoint'] }
], { 'Active Directory': 'host' });
