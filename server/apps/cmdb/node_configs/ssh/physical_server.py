# -- coding: utf-8 --
# @File: physical_server.py
# @Time: 2025/12/08 14:27
# @Author: roger
from apps.cmdb.node_configs.base import BaseNodeParams
from apps.cmdb.node_configs.ssh.base import SSHNodeParamsMixin


class PhysicalServerNodeParams(SSHNodeParamsMixin, BaseNodeParams):
    supported_model_id = "physical_server"  # 模型id
    supported_driver_type = "job"
