import { metricDisplay } from '../../metricDisplay';

export const useMerakiDeviceConfig = () => {
  return {
    instance_type: 'cisco_meraki',
    dashboardDisplay: metricDisplay([
      { indexId: 'meraki_device_availability_status', displayType: 'single', width: '24%' },
      { indexId: 'meraki_device_uplink_latency_ms', displayType: 'single', width: '24%' },
      { indexId: 'meraki_device_uplink_loss_percent', displayType: 'single', width: '24%' }
    ]),
    groupIds: {},
    collectTypes: {
      'Cisco Meraki': 'http'
    }
  };
};
