"""Cloud object constructors keep their public field contracts."""

import pytest

from common.cmp.cloud_apis.cloud_object.base import BaseResourceInfo, HostMachine, TKECloudNodeList, TKEInstance, VM


def test_node_constructor_keeps_fields_order_and_object_identity():
    finalizers = ["ready"]
    node = TKECloudNodeList(name="node", finalizers=finalizers, cloud_type="tke", resource_id="n-1")

    assert list(node.to_dict()) == [
        "cloud_type", "resource_id", "resource_name", "desc", "tag", "extra", "name", "generate_name",
        "self_link", "uuid", "creation_timestamp", "finalizers", "cluster_name", "type", "ip", "port",
        "username", "phase",
    ]
    assert node.finalizers is finalizers
    assert node.to_dict() is node.__dict__


def test_base_constructor_keeps_falsy_normalization_and_mutable_defaults():
    first = BaseResourceInfo(tag=None, extra=None)
    second = BaseResourceInfo(tag=None, extra=None)
    assert first.tag == [] and first.tag is not second.tag
    assert first.extra == {} and first.extra is not second.extra

    shared_one = TKECloudNodeList()
    shared_two = TKECloudNodeList()
    assert shared_one.finalizers is shared_two.finalizers


def test_special_field_transforms_and_order_remain_explicit():
    vm = VM(image=None, security_group=None)
    assert vm.image == ""
    assert vm.security_group == ""

    host = HostMachine(cpu_usage=1, memory_usage=2)
    fields = list(host.to_dict())
    assert fields.index("memory_usage") < fields.index("cpu_usage")

    instance = TKEInstance(cluster="cluster", target="target")
    fields = list(instance.to_dict())
    assert fields.index("target") < fields.index("role")


def test_unknown_fields_are_rejected_without_becoming_attributes():
    with pytest.raises(TypeError, match="unexpected keyword argument 'unknown'"):
        TKECloudNodeList(unknown="value")


@pytest.mark.parametrize("resource", BaseResourceInfo.__subclasses__())
def test_resource_payload_only_contains_declared_fields(resource):
    import inspect

    fields = set(inspect.signature(resource).parameters) - {"kwargs"}
    if resource.__name__ == "BucketFile":
        fields.remove("file_type")
        fields.add("type")
    assert set(resource().to_dict()) == fields | set(inspect.signature(BaseResourceInfo).parameters)
