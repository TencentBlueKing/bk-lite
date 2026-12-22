import { metricDisplay } from '../../metricDisplay';

export const useMerakiSwitchConfig = () => {
  return {
    instance_type: 'cisco_meraki',
    dashboardDisplay: metricDisplay([
      { indexId: 'meraki_switch_port_enabled', displayType: 'single', width: '24%' },
      { indexId: 'meraki_switch_port_poe_enabled', displayType: 'single', width: '24%' }
    ]),
    groupIds: {},
    collectTypes: {
      'Cisco Meraki': 'http'
    }
  };
};
