# -- coding: utf-8 --

from apps.cmdb.node_configs.base import BaseNodeParams
from apps.cmdb.node_configs.config_artifact import ConfigArtifactNodeParamsMixin
from apps.cmdb.node_configs.ssh.base import SSHNodeParamsMixin


class ConfigFileNodeParams(ConfigArtifactNodeParamsMixin, SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "config_file"
    plugin_name = "config_file_info"
    interval = 10 * 60

    def _get_instance_host(self, instance):
        if not isinstance(instance, dict):
            return ""
        connect_ip = str(instance.get(self.host_field) or instance.get("ip_addr") or instance.get("host") or "").strip()
        if not connect_ip:
            return ""

        inst_name = str(instance.get("inst_name") or "").strip()
        if inst_name.startswith(f"{connect_ip}[") and inst_name.endswith("]"):
            return inst_name

        cloud_label = str(instance.get("cloud_id") or instance.get("cloud") or "").strip()
        if cloud_label:
            return f"{connect_ip}[{cloud_label}]"
        return connect_ip

    @staticmethod
    def _get_connect_ip(host):
        host_str = str(host or "").strip()
        if not host_str:
            return ""
        return host_str.split("[", 1)[0].strip()

    def get_hosts(self):
        if self._active_target_instance is not None:
            return "hosts", self._get_instance_host(self._active_target_instance)
        hosts = [self._get_instance_host(item) for item in self._target_instances()]
        return "hosts", ",".join(host for host in hosts if host)

    def set_credential(self, *args, **kwargs):
        credential_data = super().set_credential(*args, **kwargs)
        params = self.instance.params or {}
        target_instance = self._current_target_instance()
        target_host = self._get_instance_host(target_instance)
        credential_data.update(
            {
                "config_file_path": params.get("config_file_path", ""),
                "collect_task_id": self.instance.id,
                "target_model_id": target_instance.get("model_id") or params.get("target_model_id") or "host",
                "callback_subject": "receive_config_file_result",
                "protocol_version": "2",
            }
        )
        if target_instance:
            credential_data.update(
                {
                    "target_instance_uuid": self._target_uuid(target_instance),
                    "connect_ip": self._get_connect_ip(target_host),
                }
            )
        return credential_data
