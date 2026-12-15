/** 从实例 ID 判断这台无线设备会不会上报逐 AP 数据。 */

const PER_AP = /snmp_huawei_ac|snmp_aruba_instant/;
const UNSUPPORTED_AC = /snmp_cisco_wireless|snmp_aruba_wireless|snmp_h3c/;

export type WirelessApModelKind = 'perAp' | 'unsupported' | 'other';

export const wirelessApModelKind = (instanceId = ''): WirelessApModelKind => {
  if (PER_AP.test(instanceId)) return 'perAp';
  if (UNSUPPORTED_AC.test(instanceId)) return 'unsupported';
  return 'other';
};
