import { merakiObject } from './merakiDisplay';

export const useMerakiDeviceConfig = () => merakiObject(
  'meraki_device_availability_status',
  'meraki_device_uplink_latency_ms',
  'meraki_device_uplink_loss_percent'
);
