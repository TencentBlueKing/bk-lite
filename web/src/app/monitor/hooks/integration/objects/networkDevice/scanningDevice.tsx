import { metricDisplay, interfaceTable } from '../../metricDisplay';

export const useScanningDeviceConfig = () => {
  return {
    instance_type: 'scanning_device',
    dashboardDisplay: metricDisplay([
      { indexId: 'device_total_outgoing_traffic', displayType: 'single', width: '15%' },
      { indexId: 'snmp_uptime', displayType: 'lineChart', width: '40%' },
      { indexId: 'device_total_incoming_traffic', displayType: 'lineChart', width: '40%' },
      interfaceTable('detailed')
    ]),
    groupIds: {},
    collectTypes: {
      'Scanning Device SNMP General': 'snmp'
    }
  };
};
