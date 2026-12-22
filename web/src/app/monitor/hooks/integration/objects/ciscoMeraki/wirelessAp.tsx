import { metricDisplay } from '../../metricDisplay';

export const useMerakiWirelessApConfig = () => {
  return {
    instance_type: 'cisco_meraki',
    dashboardDisplay: metricDisplay([
      { indexId: 'meraki_wireless_ap_upstream_loss_percent', displayType: 'single', width: '24%' },
      { indexId: 'meraki_wireless_ap_downstream_loss_percent', displayType: 'single', width: '24%' },
      { indexId: 'meraki_wireless_ap_ethernet_speed_mbps', displayType: 'single', width: '24%' }
    ]),
    groupIds: {},
    collectTypes: {
      'Cisco Meraki': 'http'
    }
  };
};
