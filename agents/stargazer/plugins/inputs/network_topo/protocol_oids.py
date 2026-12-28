def _parse_default_index(oid, root_oid):
    if oid == root_oid:
        return None
    return oid.rsplit(".", 1)[-1]


def _parse_ipaddr_index(oid, root_oid):
    if oid == root_oid:
        return None
    return ".".join(oid.rsplit(".", 4)[-4:])


def _parse_suffix_index(oid, root_oid):
    if oid == root_oid:
        return None
    return oid[len(root_oid) + 1 :]


def _parse_scalar_index(oid, root_oid):
    return ""


_INDEX_PARSERS = {
    "default": _parse_default_index,
    "ipaddr": _parse_ipaddr_index,
    "suffix": _parse_suffix_index,
    "scalar": _parse_scalar_index,
}


def _oids(group, index_kind, ifindex_type, entries):
    """同一张表的各列共享索引解析方式和拓扑分组。"""
    return [
        {
            "key": key,
            "tag": tag,
            "ifindex_type": ifindex_type,
            "index_kind": index_kind,
            "index_parser": _INDEX_PARSERS[ifindex_type],
            "group": group,
        }
        for key, tag in entries
    ]


PROTOCOL_OID_GROUPS = {
    "system": {
        "oids": _oids("system", "scalar", "scalar", [("1.3.6.1.2.1.1.5", "System-SysName")]),
    },
    "arp": {
        "default_confidence": 0.6,
        "oids": _oids(
            "arp",
            "ipaddr",
            "ipaddr",
            [
                ("1.3.6.1.2.1.4.22.1.1", "ARP-IfIndex"),
                ("1.3.6.1.2.1.4.22.1.2", "ARP-PhysAddress"),
            ],
        ),
    },
    "lldp": {
        "default_confidence": 0.95,
        "oids": [
            *_oids(
                "neighbors",
                "lldp_local_port",
                "suffix",
                [
                    ("1.0.8802.1.1.2.1.3.7.1.2", "LLDP-LocPortIdSubtype"),
                    ("1.0.8802.1.1.2.1.3.7.1.3", "LLDP-LocPortId"),
                    ("1.0.8802.1.1.2.1.3.7.1.4", "LLDP-LocPortDesc"),
                ],
            ),
            *_oids(
                "neighbors",
                "lldp_remote_port",
                "suffix",
                [
                    ("1.0.8802.1.1.2.1.4.1.1.4", "LLDP-RemChassisIdSubtype"),
                    ("1.0.8802.1.1.2.1.4.1.1.5", "LLDP-RemChassisId"),
                    ("1.0.8802.1.1.2.1.4.1.1.6", "LLDP-RemPortIdSubtype"),
                    ("1.0.8802.1.1.2.1.4.1.1.7", "LLDP-RemPortId"),
                    ("1.0.8802.1.1.2.1.4.1.1.8", "LLDP-RemPortDesc"),
                ],
            ),
            *_oids("neighbors", "lldp_remote_system", "suffix", [("1.0.8802.1.1.2.1.4.1.1.9", "LLDP-RemSysName")]),
        ],
    },
    "cdp": {
        "default_confidence": 0.9,
        "oids": _oids(
            "neighbors",
            "cdp_cache",
            "suffix",
            [
                ("1.3.6.1.4.1.9.9.23.1.2.1.1.3", "CDP-AddressType"),
                ("1.3.6.1.4.1.9.9.23.1.2.1.1.4", "CDP-Address"),
                ("1.3.6.1.4.1.9.9.23.1.2.1.1.6", "CDP-DeviceId"),
                ("1.3.6.1.4.1.9.9.23.1.2.1.1.7", "CDP-DevicePort"),
                ("1.3.6.1.4.1.9.9.23.1.2.1.1.8", "CDP-Platform"),
                ("1.3.6.1.4.1.9.9.23.1.2.1.1.17", "CDP-SysName"),
            ],
        ),
    },
    "fdp": {
        "default_confidence": 0.9,
        "oids": _oids(
            "neighbors",
            "fdp_cache",
            "suffix",
            [
                ("1.3.6.1.4.1.1991.1.1.3.20.1.2.1.1.3", "FDP-DeviceId"),
                ("1.3.6.1.4.1.1991.1.1.3.20.1.2.1.1.6", "FDP-Version"),
                ("1.3.6.1.4.1.1991.1.1.3.20.1.2.1.1.7", "FDP-DevicePort"),
                ("1.3.6.1.4.1.1991.1.1.3.20.1.2.1.1.8", "FDP-Platform"),
            ],
        ),
    },
    "huawei_ndp": {
        "default_confidence": 0.92,
        "oids": _oids(
            "neighbors",
            "huawei_ndp_neighbor",
            "suffix",
            [
                ("1.3.6.1.4.1.2011.6.7.5.6.1.1", "HNDP-RemDeviceId"),
                ("1.3.6.1.4.1.2011.6.7.5.6.1.2", "HNDP-RemPortName"),
                ("1.3.6.1.4.1.2011.6.7.5.6.1.3", "HNDP-RemDeviceName"),
            ],
        ),
    },
    "fdb": {
        "default_confidence": 0.7,
        "oids": [
            *_oids("bridge", "bridge_port", "default", [("1.3.6.1.2.1.17.1.4.1.2", "BRIDGE-BasePortIfIndex")]),
            *_oids(
                "fdb",
                "mac_address",
                "suffix",
                [
                    ("1.3.6.1.2.1.17.4.3.1.1", "FDB-MacAddress"),
                    ("1.3.6.1.2.1.17.4.3.1.2", "FDB-Port"),
                    ("1.3.6.1.2.1.17.4.3.1.3", "FDB-Status"),
                    ("1.3.6.1.2.1.17.7.1.2.2.1.2", "QBRIDGE-FdbPort"),
                    ("1.3.6.1.2.1.17.7.1.2.2.1.3", "QBRIDGE-FdbStatus"),
                ],
            ),
        ],
    },
    "interface": {
        "oids": _oids(
            "interfaces",
            "ifindex",
            "default",
            [
                ("1.3.6.1.2.1.31.1.1.1.1", "IFXTable-IfName"),
                ("1.3.6.1.2.1.2.2.1.2", "IFTable-IfDescr"),
                ("1.3.6.1.2.1.2.2.1.6", "IFTable-PhysAddress"),
                ("1.3.6.1.2.1.31.1.1.1.18", "IFTable-IfAlias"),
            ],
        ),
    },
    "ipaddr": {
        "oids": _oids("ip", "ipaddr", "ipaddr", [("1.3.6.1.2.1.4.20.1.1", "IpAddr-IpAddr")]),
    },
}


def flatten_oid_registry(group_names=None):
    names = group_names or PROTOCOL_OID_GROUPS.keys()
    registry = []
    for group_name in names:
        group = PROTOCOL_OID_GROUPS[group_name]
        for oid_meta in group["oids"]:
            registry.append(
                {
                    **oid_meta,
                    "protocol": group_name,
                    "default_confidence": group.get("default_confidence"),
                }
            )
    return registry


ALL_PROTOCOL_OID_REGISTRY = flatten_oid_registry()
ALL_PROTOCOL_OID_MAP = {entry["key"]: entry for entry in ALL_PROTOCOL_OID_REGISTRY}
NETWORK_TOPO_REGISTRY = flatten_oid_registry(("system", "arp", "interface", "ipaddr"))
NETWORK_TOPO_OIDS = [entry["key"] for entry in NETWORK_TOPO_REGISTRY]


def _matches_root(oid, root_oid):
    return oid == root_oid or oid.startswith(f"{root_oid}.")


def get_root_oid(oid, roots=None):
    candidate_roots = roots or ALL_PROTOCOL_OID_MAP.keys()
    matches = [root_oid for root_oid in candidate_roots if _matches_root(oid, root_oid)]
    if not matches:
        return None
    return max(matches, key=len)


def get_oid_meta(root_oid):
    return ALL_PROTOCOL_OID_MAP.get(root_oid, {})
