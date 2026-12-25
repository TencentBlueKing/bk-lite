from apps.cmdb.collection.plugins.base import direct_fields
from apps.cmdb.collection.plugins.community.protocol.base import BaseProtocolCollectionPlugin


class OracleCollectionPlugin(BaseProtocolCollectionPlugin):
    supported_model_id = "oracle"
    metric_names = ("oracle_info_gauge", "oracle_instance_info_gauge", "oracle_pdb_info_gauge")

    def set_oracle_inst_name(self, data, *args, **kwargs):
        return f"{data['ip_addr']}-oracle"

    def asso_oracle_instance(self, data, *args, **kwargs):
        return self._belong_oracle("oracle_instance", data)

    def asso_oracle_pdb(self, data, *args, **kwargs):
        return self._belong_oracle("oracle_pdb", data)

    @staticmethod
    def _belong_oracle(child_model, data):
        parent_inst_name = str(data.get("parent_inst_name") or "").strip()
        if not parent_inst_name:
            ip = str(data.get("parent_ip") or data.get("ip_addr") or "").strip()
            if ip:
                parent_inst_name = f"{ip}-oracle"
        if not parent_inst_name:
            return []
        return [
            {
                "model_id": "oracle",
                "inst_name": parent_inst_name,
                "asst_id": "belong",
                "model_asst_id": f"{child_model}_belong_oracle",
            }
        ]

    field_mapping = {
        **direct_fields("version", "max_mem", "max_conn", "db_name", "database_role", "sid", "ip_addr", "port", "service_name"),
        "inst_name": set_oracle_inst_name,
    }
    field_mappings = {
        "oracle": {
            **direct_fields("version", "max_mem", "max_conn", "db_name", "database_role", "sid", "ip_addr", "port", "service_name"),
            "inst_name": set_oracle_inst_name,
            **direct_fields(
                "db_unique_name", "open_mode", "log_mode", "nls_characterset", "is_cdb", "collect_scope", "cluster_type",
                "instance_count", "pdb_count",
            ),
        },
        "oracle_instance": {
            **direct_fields("inst_name", "db_unique_name", "sid", "host_name", "ip_addr", "port", "status", "version"),
            "assos": asso_oracle_instance,
        },
        "oracle_pdb": {
            **direct_fields("inst_name", "db_unique_name", "pdb_name", "open_mode", "restricted", "service_name"),
            "assos": asso_oracle_pdb,
        },
    }
