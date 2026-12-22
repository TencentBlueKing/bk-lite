import { metricDisplay } from '../../metricDisplay';

export const useCiscoMerakiConfig = () => {
  return {
    instance_type: 'cisco_meraki',
    dashboardDisplay: metricDisplay([
      { indexId: 'meraki_org_connect_status', displayType: 'single', width: '24%' },
      { indexId: 'meraki_org_network_count', displayType: 'single', width: '24%' },
      { indexId: 'meraki_device_inventory_count', displayType: 'single', width: '24%' },
      { indexId: 'meraki_wireless_ap_count', displayType: 'single', width: '24%' },
      { indexId: 'meraki_switch_port_active_count', displayType: 'single', width: '24%' },
      { indexId: 'meraki_appliance_vpn_network_count', displayType: 'single', width: '24%' }
    ]),
    groupIds: {},
    collectTypes: {
      'Cisco Meraki': 'http'
    }
  };
};
