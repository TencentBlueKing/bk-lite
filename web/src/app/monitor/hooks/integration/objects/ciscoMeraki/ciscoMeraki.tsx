import { merakiObject } from './merakiDisplay';

export const useCiscoMerakiConfig = () => merakiObject(
  'meraki_org_connect_status',
  'meraki_org_network_count',
  'meraki_device_inventory_count',
  'meraki_wireless_ap_count',
  'meraki_switch_port_active_count',
  'meraki_appliance_vpn_network_count'
);
