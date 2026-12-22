import { metricDisplay } from '../../metricDisplay';

export const useMerakiApplianceConfig = () => {
  return {
    instance_type: 'cisco_meraki',
    dashboardDisplay: metricDisplay([
      { indexId: 'meraki_appliance_vpn_peer_reachable', displayType: 'single', width: '24%' },
      { indexId: 'meraki_appliance_vpn_avg_latency_ms', displayType: 'single', width: '24%' },
      { indexId: 'meraki_appliance_utilization_percent', displayType: 'single', width: '24%' }
    ]),
    groupIds: {},
    collectTypes: {
      'Cisco Meraki': 'http'
    }
  };
};
