import { metricDisplay, interfaceTable } from '../../metricDisplay';

export const useWanoptConfig = () => {
  return {
    instance_type: 'wanopt',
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
      'Wanopt Cisco WAAS SNMP': 'snmp_cisco_waas',
      'Wanopt Exinda SNMP': 'snmp_exinda',
      'Wanopt Venturi SNMP': 'snmp_venturi',
      'Wanopt Riverbed SNMP': 'snmp_riverbed',
      'Wanopt BlueCoat SNMP': 'snmp_bluecoat'
    }
  };
};
