import { metricDisplay, interfaceTable } from '../../metricDisplay';

export const useConsoleServerConfig = () => {
  return {
    instance_type: 'console_server',
    dashboardDisplay: metricDisplay([
      { indexId: 'snmp_uptime', displayType: 'lineChart', width: '40%' },
      { indexId: 'device_total_incoming_traffic', displayType: 'lineChart', width: '30%' },
      { indexId: 'device_total_outgoing_traffic', displayType: 'lineChart', width: '30%' },
      interfaceTable('traffic')
    ]),
    groupIds: {
      list: ['instance_id'],
      default: ['instance_id']
    },
    collectTypes: {
      'ConsoleServer Opengear SNMP': 'snmp_opengear',
      'ConsoleServer WTI SNMP': 'snmp_wti',
      'ConsoleServer Avocent ACS SNMP': 'snmp_avocent',
      'ConsoleServer Perle IOLAN SNMP': 'snmp_perle',
      'ConsoleServer Raritan SX SNMP': 'snmp_raritan',
      'ConsoleServer Lantronix SLC SNMP': 'snmp_lantronix'
    }
  };
};
