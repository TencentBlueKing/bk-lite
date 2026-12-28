import { merakiObject } from './merakiDisplay';

export const useMerakiWirelessApConfig = () => merakiObject(
  'meraki_wireless_ap_upstream_loss_percent',
  'meraki_wireless_ap_downstream_loss_percent',
  'meraki_wireless_ap_ethernet_speed_mbps'
);
