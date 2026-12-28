from plugins.inputs.network_topo.protocol_oids import ALL_PROTOCOL_OID_MAP, PROTOCOL_OID_GROUPS, flatten_oid_registry

REQUIRED_TAGS = {
    # system
    "1.3.6.1.2.1.1.5": ("System-SysName", "system"),
    # interfaces（新增 IFXTable-IfName）
    "1.3.6.1.2.1.31.1.1.1.1": ("IFXTable-IfName", "interfaces"),
    "1.3.6.1.2.1.2.2.1.2": ("IFTable-IfDescr", "interfaces"),
    # lldp 本地端口表与远端补充
    "1.0.8802.1.1.2.1.3.7.1.2": ("LLDP-LocPortIdSubtype", "neighbors"),
    "1.0.8802.1.1.2.1.3.7.1.3": ("LLDP-LocPortId", "neighbors"),
    "1.0.8802.1.1.2.1.3.7.1.4": ("LLDP-LocPortDesc", "neighbors"),
    "1.0.8802.1.1.2.1.4.1.1.4": ("LLDP-RemChassisIdSubtype", "neighbors"),
    "1.0.8802.1.1.2.1.4.1.1.5": ("LLDP-RemChassisId", "neighbors"),
    "1.0.8802.1.1.2.1.4.1.1.6": ("LLDP-RemPortIdSubtype", "neighbors"),
    "1.0.8802.1.1.2.1.4.1.1.8": ("LLDP-RemPortDesc", "neighbors"),
    # cdp 补充
    "1.3.6.1.4.1.9.9.23.1.2.1.1.3": ("CDP-AddressType", "neighbors"),
    "1.3.6.1.4.1.9.9.23.1.2.1.1.4": ("CDP-Address", "neighbors"),
    "1.3.6.1.4.1.9.9.23.1.2.1.1.6": ("CDP-DeviceId", "neighbors"),
    "1.3.6.1.4.1.9.9.23.1.2.1.1.7": ("CDP-DevicePort", "neighbors"),
    "1.3.6.1.4.1.9.9.23.1.2.1.1.8": ("CDP-Platform", "neighbors"),
    "1.3.6.1.4.1.9.9.23.1.2.1.1.17": ("CDP-SysName", "neighbors"),
    # fdp
    "1.3.6.1.4.1.1991.1.1.3.20.1.2.1.1.3": ("FDP-DeviceId", "neighbors"),
    "1.3.6.1.4.1.1991.1.1.3.20.1.2.1.1.6": ("FDP-Version", "neighbors"),
    "1.3.6.1.4.1.1991.1.1.3.20.1.2.1.1.7": ("FDP-DevicePort", "neighbors"),
    "1.3.6.1.4.1.1991.1.1.3.20.1.2.1.1.8": ("FDP-Platform", "neighbors"),
    # 华为 HGMP NDP 一跳邻居表
    "1.3.6.1.4.1.2011.6.7.5.6.1.1": ("HNDP-RemDeviceId", "neighbors"),
    "1.3.6.1.4.1.2011.6.7.5.6.1.2": ("HNDP-RemPortName", "neighbors"),
    "1.3.6.1.4.1.2011.6.7.5.6.1.3": ("HNDP-RemDeviceName", "neighbors"),
    # bridge / fdb / qbridge
    "1.3.6.1.2.1.17.1.4.1.2": ("BRIDGE-BasePortIfIndex", "bridge"),
    "1.3.6.1.2.1.17.4.3.1.2": ("FDB-Port", "fdb"),
    "1.3.6.1.2.1.17.4.3.1.3": ("FDB-Status", "fdb"),
    "1.3.6.1.2.1.17.7.1.2.2.1.2": ("QBRIDGE-FdbPort", "fdb"),
    "1.3.6.1.2.1.17.7.1.2.2.1.3": ("QBRIDGE-FdbStatus", "fdb"),
}


def test_registry_covers_required_oids_with_groups():
    for oid, (tag, group) in REQUIRED_TAGS.items():
        meta = ALL_PROTOCOL_OID_MAP.get(oid)
        assert meta is not None, f"missing OID {oid} ({tag})"
        assert meta["tag"] == tag
        assert meta["group"] == group


def test_every_registry_entry_has_group():
    for entry in flatten_oid_registry():
        assert entry.get("group"), f"OID {entry['key']} missing group"


def test_fdp_is_a_selectable_protocol_group():
    assert "fdp" in PROTOCOL_OID_GROUPS


def test_huawei_ndp_is_a_selectable_protocol_group():
    assert "huawei_ndp" in PROTOCOL_OID_GROUPS


def test_index_parsing_preserves_interface_address_and_neighbor_identity():
    cases = [
        ("1.3.6.1.2.1.1.5", ".0", "scalar", ""),
        ("1.3.6.1.2.1.2.2.1.2", ".35", "ifindex", "35"),
        ("1.3.6.1.2.1.4.22.1.2", ".7.192.0.2.10", "ipaddr", "192.0.2.10"),
        ("1.0.8802.1.1.2.1.4.1.1.5", ".42.7.9", "lldp_remote_port", "42.7.9"),
        ("1.3.6.1.2.1.17.4.3.1.2", ".0.1.2.3.4.5", "mac_address", "0.1.2.3.4.5"),
    ]
    for root, suffix, kind, expected in cases:
        meta = ALL_PROTOCOL_OID_MAP[root]
        assert meta["index_kind"] == kind
        parse = meta["index_parser"]
        assert parse(root + suffix, root) == expected
        assert parse(root, root) == ("" if kind == "scalar" else None)
