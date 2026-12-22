import { metricDisplay, interfaceTable } from '../../metricDisplay';

export const useLoadbalanceConfig = () => {
  return {
    instance_type: 'loadbalance',
    dashboardDisplay: metricDisplay([
      { indexId: 'device_cpu_usage', displayType: 'single', width: '24%' },
      { indexId: 'device_memory_usage', displayType: 'single', width: '24%' },
      { indexId: 'device_total_incoming_traffic', displayType: 'single', width: '24%' },
      { indexId: 'device_total_outgoing_traffic', displayType: 'single', width: '24%' },
      { indexId: 'snmp_uptime', displayType: 'lineChart', width: '100%' },
      interfaceTable('detailed')
    ]),
    groupIds: {
      list: ['instance_id'],
      default: ['instance_id']
    },
    collectTypes: {
      'Loadbalance SNMP General': 'snmp',
      'Loadbalance F5 SNMP': 'snmp_f5',
      'Loadbalance Cisco ACE SNMP': 'snmp_cisco_ace',
      'Loadbalance Citrix NetScaler SNMP': 'snmp_netscaler',
      'Loadbalance A10 SNMP': 'snmp_a10',
      'Loadbalance FortiADC SNMP': 'snmp_fortiadc',
      'Loadbalance Kemp LoadMaster SNMP': 'snmp_kemp',
      'Loadbalance Superiority SNMP': 'snmp_superiority',
      'Loadbalance RELIANOID SNMP': 'snmp_relianoid',
      'Loadbalance Radware Alteon SNMP': 'snmp_alteon',
      'Loadbalance Radware SNMP': 'snmp_radware',
      'Loadbalance Array SNMP': 'snmp_array',
      'Loadbalance Flow NetFlow': 'netflow',
      'Loadbalance Flow sFlow': 'sflow'
    }
  };
};
