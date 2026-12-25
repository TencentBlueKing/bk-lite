"""阿里云只读查询。调用方提供 SDK 客户端和本端的错误记录方式。"""

import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import oss2
from alibabacloud_alb20200616 import models as alb_20200616_models
from alibabacloud_alidns20150109 import models as alidns_20150109_models
from alibabacloud_alikafka20190916 import models as alikafka_20190916_models
from alibabacloud_cas20200407 import models as cas_20200407_models
from alibabacloud_cdn20180510 import models as cdn_20180510_models
from alibabacloud_cs20151215 import models as cs20151215_models
from alibabacloud_domain20180129 import models as domain_20180129_models
from alibabacloud_mse20190531 import models as mse20190531_models
from alibabacloud_tea_util import models as util_models
from alibabacloud_waf_openapi20211001 import models as waf_openapi_20211001_models
from aliyunsdkecs.request.v20140526 import ListTagResourcesRequest
from aliyunsdkslb.request.v20140515 import DescribeServerCertificatesRequest
from aliyunsdkvpc.request.v20160428 import DescribeRouteEntryListRequest
from Tea.core import TeaCore

from common.cmp.cloud_apis.resource_apis.aliyun_request_params import (
    set_optional_params,
)
from common.cmp.cloud_apis.resource_apis.resource_format.common.base_format import (
    get_format_method,
)
from common.cmp.utils import set_dir_size


def list_domains(client, on_error, /, **kwargs):
    try:
        all_domain_list = []
        scroll_domain_list_request = domain_20180129_models.ScrollDomainListRequest()
        runtime = util_models.RuntimeOptions()
        while True:
            resp = client.domain_client.scroll_domain_list_with_options(scroll_domain_list_request, runtime)

            result = TeaCore.to_map(resp.body)
            domain = result.get("Data", {}).get("Domain", [])
            if domain:
                all_domain_list.extend(domain)
            total_count = result.get("TotalItemNum", 0)
            if total_count == 0:
                break
            scroll_id = result.get("ScrollId", {})
            scroll_domain_list_request.scroll_id = scroll_id
        return {"result": True, "data": all_domain_list}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": repr(e)}


def get_domain_parsing(client, on_error, /, domain_name, **kwargs):
    describe_domain_records_request = alidns_20150109_models.DescribeDomainRecordsRequest()
    describe_domain_records_request.domain_name = domain_name
    describe_domain_records_request.page_number = 1
    describe_domain_records_request.page_size = 50
    runtime = util_models.RuntimeOptions()
    domain_records = []
    try:
        while True:
            resp = client.dns_client.describe_domain_records_with_options(describe_domain_records_request, runtime)
            # 处理分页
            result = TeaCore.to_map(resp.body)
            domain_record = result.get("DomainRecords", {}).get("Record", [])
            if domain_record:
                domain_records.extend(domain_record)
            if not domain_record:
                break
            describe_domain_records_request.page_number += 1
        return domain_records
    except Exception as e:
        on_error(e)
        raise e


def list_parsings(client, on_error, /, domains=None, **kwargs):
    if not domains:
        domains = client.list_domains()
        if not domains.get("result"):
            return {"result": False, "message": domains.get("message")}
        domains = domains.get("data", [])
    parsings = []
    for domain in domains:
        domain_name = domain.get("DomainName", "")
        domain_id = domain.get("InstanceId", "")
        try:
            domain_parsings = client.get_domain_parsing(domain_name)
            for domain_parsing in domain_parsings:
                domain_parsing["DomainId"] = domain_id
                domain_parsing["Remark"] = domain_parsing.get("Remark", "")
            parsings.extend(domain_parsings)
        except Exception as e:
            on_error(e)
            return {"result": False, "message": "get_domain_parsing error"}

    return {"result": True, "data": parsings}


def list_cdn(client, on_error, /):
    describe_cdn_service_request = cdn_20180510_models.DescribeCdnServiceRequest()
    runtime = util_models.RuntimeOptions()
    try:
        resp = client.cdn_client.describe_cdn_service_with_options(describe_cdn_service_request, runtime)
        result = TeaCore.to_map(resp.body)
        result = [result]
        return {"result": True, "data": result}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": repr(e)}


def list_waf(client, on_error, /, **kwargs):
    describe_instance_info_request = waf_openapi_20211001_models.DescribeInstanceRequest()
    describe_instance_info_request.region_id = client.RegionId
    runtime = util_models.RuntimeOptions()
    try:
        resp = client.waf_client.describe_instance_with_options(describe_instance_info_request, runtime)
        result = TeaCore.to_map(resp.body)
        if result and result.get("InstanceId", None):
            result = [result]
            return {"result": True, "data": result}
        return {"result": True, "data": []}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": repr(e)}


def list_cas(client, on_error, /, **kwargs):
    list_user_certificate_order_request = cas_20200407_models.ListUserCertificateOrderRequest()
    runtime = util_models.RuntimeOptions()
    # 分页查询
    list_user_certificate_order_request.current_page = 1
    list_user_certificate_order_request.show_size = 50
    list_user_certificate_order_request.order_type = "CERT"

    try:
        cas = []
        while True:
            resp = client.cas_client.list_user_certificate_order_with_options(list_user_certificate_order_request, runtime)
            result = TeaCore.to_map(resp.body)
            page_cas = result.get("CertificateOrderList", [])
            if not page_cas:
                break
            cas.extend(page_cas)
            time.sleep(1)
            list_user_certificate_order_request.current_page += 1

        return {"result": True, "data": cas}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": repr(e)}


def list_kafka_consumer_group(client, on_error, /, **kwargs):
    kafka_instances = kwargs.get("kafka_instances", [])
    if not kafka_instances:
        kafka_instances = client.list_kafka()
    if kafka_instances.get("result"):
        kafka_instances = kafka_instances.get("data", [])
    if not kafka_instances:
        return {"result": True, "data": []}
    get_consumer_group_list_request = alikafka_20190916_models.GetConsumerListRequest()
    runtime = util_models.RuntimeOptions()
    kafka_consumer_groups = []
    try:
        for kafka_instance in kafka_instances:
            get_consumer_group_list_request.instance_id = kafka_instance.get("InstanceId")
            get_consumer_group_list_request.region_id = client.RegionId
            get_consumer_group_list_request.current_page = 1
            get_consumer_group_list_request.page_size = 100
            while True:
                resp = client.kafka_client.get_consumer_list_with_options(get_consumer_group_list_request, runtime)
                result = TeaCore.to_map(resp.body)
                consumer_groups = result.get("ConsumerList", {}).get("ConsumerVO", [])
                if not consumer_groups:
                    break
                kafka_consumer_groups.extend(consumer_groups)
                get_consumer_group_list_request.current_page += 1
        return {"result": True, "data": kafka_consumer_groups}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": repr(e)}


def get_kafka_topic_subscribe_status(client, on_error, /, instance_id, topic):
    get_topic_subscribe_status_request = alikafka_20190916_models.GetTopicSubscribeStatusRequest()
    runtime = util_models.RuntimeOptions()
    get_topic_subscribe_status_request.instance_id = instance_id
    get_topic_subscribe_status_request.region_id = client.RegionId
    get_topic_subscribe_status_request.topic = topic
    try:
        resp = client.kafka_client.get_topic_subscribe_status_with_options(get_topic_subscribe_status_request, runtime)
        result = TeaCore.to_map(resp.body)
        consumer_groups = result.get("TopicSubscribeStatus", {}).get("ConsumerGroups", [])

        return {"result": True, "data": {topic: consumer_groups}}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": repr(e)}


def list_kafka_topic(client, on_error, /, **kwargs):
    kafka_instances = kwargs.get("kafka_instances", [])
    if not kafka_instances:
        kafka_instances = client.list_kafka()
    if kafka_instances.get("result"):
        kafka_instances = kafka_instances.get("data", [])
    if not kafka_instances:
        return {"result": True, "data": []}
    kafka_topics = []
    get_topic_list_request = alikafka_20190916_models.GetTopicListRequest()
    runtime = util_models.RuntimeOptions()
    try:
        for kafka_instance in kafka_instances:
            get_topic_list_request.instance_id = kafka_instance.get("InstanceId")
            get_topic_list_request.region_id = client.RegionId
            get_topic_list_request.current_page = 1
            get_topic_list_request.page_size = 100
            while True:
                resp = client.kafka_client.get_topic_list_with_options(get_topic_list_request, runtime)
                result = TeaCore.to_map(resp.body)
                topics = result.get("TopicList", {}).get("TopicVO", [])
                total = result.get("Total")
                if not topics:
                    break
                kafka_topics.extend(topics)
                if total <= get_topic_list_request.current_page * get_topic_list_request.page_size:
                    break
                get_topic_list_request.current_page += 1
        # 开启多线程查询topic订阅状态
        pool = ThreadPoolExecutor(max_workers=10)
        futures = []
        for kafka_topic in kafka_topics:
            instance_id = kafka_topic.get("InstanceId")
            topic = kafka_topic.get("Topic")
            futures.append(pool.submit(client.get_kafka_topic_subscribe_status, instance_id, topic))
        topic_group_map = {}
        for future in as_completed(futures):
            result = future.result()
            if result.get("result"):
                topic_group_map.update(result.get("data"))
        for kafka_topic in kafka_topics:
            topic = kafka_topic.get("Topic")
            kafka_topic["ConsumerGroups"] = topic_group_map.get(topic, [])
        return {"result": True, "data": kafka_topics}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": repr(e)}


def list_k8s_clusters(client, on_error, /):
    describe_clusters_request = cs20151215_models.DescribeClustersV1Request()
    runtime = util_models.RuntimeOptions()
    describe_clusters_request.region_id = client.RegionId
    describe_clusters_request.page_number = 1
    describe_clusters_request.page_size = 100
    k8s_clusters = []
    try:
        while True:
            resp = client.cs_client.describe_clusters_v1with_options(describe_clusters_request, {}, runtime)
            result = TeaCore.to_map(resp.body)
            clusters = result.get("clusters", [])
            if not clusters:
                break
            k8s_clusters.extend(clusters)
            total = result.get("page_info").get("total", 0)
            if total <= describe_clusters_request.page_number * describe_clusters_request.page_size:
                break
            describe_clusters_request.page_number += 1
        return {"result": True, "data": k8s_clusters}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": repr(e)}


def list_mse_clusters(client, on_error, /):
    list_clusters_request = mse20190531_models.ListClustersRequest()
    runtime = util_models.RuntimeOptions()
    list_clusters_request.region_id = client.RegionId
    list_clusters_request.page_num = 1
    list_clusters_request.page_size = 100
    mse_clusters = []
    try:
        while True:
            resp = client.mse_client.list_clusters_with_options(list_clusters_request, runtime)
            result = TeaCore.to_map(resp.body)
            clusters = result.get("Data", [])
            if not clusters:
                break
            mse_clusters.extend(clusters)
            total = result.get("TotalCount", 0)
            if total <= list_clusters_request.page_num * list_clusters_request.page_size:
                break
            list_clusters_request.page_num += 1
        return {"result": True, "data": mse_clusters}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": repr(e)}


def list_mse_namespaces(client, on_error, /, **kwargs):
    mse_clusters = kwargs.get("mse_clusters", [])
    if not mse_clusters:
        mse_clusters = client.list_mse_clusters()
    if mse_clusters.get("result"):
        mse_clusters = mse_clusters.get("data", [])
    else:
        return {"result": False, "message": mse_clusters.get("message")}
    if not mse_clusters:
        return {"result": True, "data": []}
    mse_namespaces = []
    try:
        for mse_cluster in mse_clusters:
            list_mse_namespace_request = mse20190531_models.ListEngineNamespacesRequest()
            runtime = util_models.RuntimeOptions()
            list_mse_namespace_request.instance_id = mse_cluster.get("InstanceId")

            resp = client.mse_client.list_engine_namespaces_with_options(list_mse_namespace_request, runtime)
            result = TeaCore.to_map(resp.body)
            namespaces = result.get("Data", [])
            if not namespaces:
                break
            for namespace in namespaces:
                namespace["ClusterId"] = mse_cluster.get("InstanceId")
            mse_namespaces.extend(namespaces)

        return {"result": True, "data": mse_namespaces}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": repr(e)}


def list_mse_service(client, on_error, /, **kwargs):
    mse_namespaces = kwargs.get("mse_namespaces", [])
    if not mse_namespaces:
        mse_namespaces = client.list_mse_namespaces()
    if mse_namespaces.get("result"):
        mse_namespaces = mse_namespaces.get("data", [])
    else:
        return {"result": False, "message": mse_namespaces.get("message")}
    if not mse_namespaces:
        return {"result": True, "data": []}
    mse_services = []
    try:
        for mse_namespace in mse_namespaces:
            list_mse_service_request = mse20190531_models.ListAnsServicesRequest()
            runtime = util_models.RuntimeOptions()
            list_mse_service_request.instance_id = mse_namespace.get("ClusterId", "")
            list_mse_service_request.namespace_id = mse_namespace.get("Namespace", "")
            list_mse_service_request.page_num = 1
            list_mse_service_request.page_size = 100
            while True:
                resp = client.mse_client.list_ans_services_with_options(list_mse_service_request, runtime)
                result = TeaCore.to_map(resp.body)
                services = result.get("Data", [])
                if not services:
                    break
                for service in services:
                    service["ClusterId"] = mse_namespace.get("ClusterId")
                    service["Namespace"] = mse_namespace.get("Namespace")
                mse_services.extend(services)
                total = result.get("TotalCount", 0)
                if total <= list_mse_service_request.page_num * list_mse_service_request.page_size:
                    break
                list_mse_service_request.page_num += 1
        return {"result": True, "data": mse_services}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": repr(e)}


def list_mse_inst(client, on_error, /, **kwargs):
    mse_services = kwargs.get("mse_services", [])
    if not mse_services:
        mse_services = client.list_mse_service()
    if mse_services.get("result"):
        mse_services = mse_services.get("data", [])
    else:
        return {"result": False, "message": mse_services.get("message")}
    if not mse_services:
        return {"result": True, "data": []}
    mse_insts = []
    try:
        for mse_service in mse_services:
            list_mse_inst_request = mse20190531_models.ListAnsInstancesRequest()
            runtime = util_models.RuntimeOptions()
            list_mse_inst_request.service_name = mse_service.get("Name")
            list_mse_inst_request.instance_id = mse_service.get("ClusterId")
            list_mse_inst_request.namespace_id = mse_service.get("Namespace")
            list_mse_inst_request.page_num = 1
            list_mse_inst_request.page_size = 100
            while True:
                resp = client.mse_client.list_ans_instances_with_options(list_mse_inst_request, runtime)
                result = TeaCore.to_map(resp.body)
                insts = result.get("Data", [])
                if not insts:
                    break
                for inst in insts:
                    # 用于标记关联
                    inst["ServiceNameRel"] = mse_service.get("Name")
                    inst["ClusterId"] = mse_service.get("ClusterId")
                    inst["Namespace"] = mse_service.get("Namespace")
                mse_insts.extend(insts)
                total = result.get("TotalCount", 0)
                if total <= list_mse_inst_request.page_num * list_mse_inst_request.page_size:
                    break
                list_mse_inst_request.page_num += 1
        return {"result": True, "data": mse_insts}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": repr(e)}


def list_albs(client, on_error, /, **kwargs):
    list_load_balancers_request = alb_20200616_models.ListLoadBalancersRequest()
    runtime = util_models.RuntimeOptions()
    list_load_balancers_request.region_id = client.RegionId
    list_load_balancers_request.page_number = 1
    list_load_balancers_request.page_size = 100
    alb_instances = []
    try:
        while True:
            resp = client.alb_client.list_load_balancers_with_options(list_load_balancers_request, runtime)
            result = TeaCore.to_map(resp.body)
            instances = result.get("LoadBalancers", {})
            if not instances:
                break
            for i in instances:
                i.update(region_id=client.RegionId)
            alb_instances.extend(instances)
            total = result.get("TotalCount", 0)
            if total <= list_load_balancers_request.page_number * list_load_balancers_request.page_size:
                break
            list_load_balancers_request.page_number += 1
        return {"result": True, "data": alb_instances}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": repr(e)}


def list_resource_tags(client, on_error, /, **kwargs):
    request = ListTagResourcesRequest.ListTagResourcesRequest()
    list_optional_params = ["Tags", "ResourceIds", "ResourceIds", "TagFilters"]
    try:
        request.set_ResourceType(kwargs["ResourceType"])
        request = set_optional_params(request, list_optional_params, kwargs)
    except Exception as e:
        on_error(e)
        return {"result": False, "message": str(e)}
    return client._handle_list_request("tag", request)


def list_load_balancers(client, on_error, /, ids=None, **kwargs):
    try:
        if ids:
            kwargs["LoadBalancerId"] = ids[0]
        list_optional_params = [
            "ServerId",
            "AddressIPVersion",
            "LoadBalancerStatus",
            "LoadBalancerId",
            "LoadBalancerName",
            "ServerIntranetAddress",
            "AddressType",
            "InternetChargeType",
            "VpcId",
            "VSwitchId",
            "NetworkType",
            "Address",
            "MasterZoneId",
            "SlaveZoneId",
            "Tags",
            "PayType",
            "ResourceGroupId",
            "PageNumber",
            "PageSize",
        ]
        action_name = "DescribeLoadBalancers"
        request = client._set_common_request_params(action_name, list_optional_params, **kwargs)
        result = client._handle_list_request_with_page_c("load_balancer", request)
        for index, items in enumerate(result["data"]):
            if items.get("resource_id"):
                ret = client.get_load_balancer_detail(LoadBalancerId=items.get("resource_id"))
                if not ret.get("result"):
                    continue
                result["data"][index]["backend_servers"] = (
                    ret["data"]["BackendServers"].get("BackendServer") if isinstance(ret["data"].get("BackendServers"), dict) else []
                )
                if isinstance(ret["data"].get("ListenerPortsAndProtocal"), dict):
                    result["data"][index]["port"] = ret["data"]["ListenerPortsAndProtocal"].get("ListenerPortAndProtocal", [])
        return result
    except Exception as e:
        on_error(e)
        return {"result": False, "message": str(e)}


def list_server_certificates(client, on_error, /, ids=None, **kwargs):
    try:
        if ids:
            kwargs["ServerCertificateId"] = ids[0]
        request = DescribeServerCertificatesRequest.DescribeServerCertificatesRequest()
        list_optional_params = ["ServerCertificateId", "ResourceGroupId"]
        request = set_optional_params(request, list_optional_params, kwargs)
        ali_result = client._get_result(request, True)
        data = client._format_resource_result("server_certificate", ali_result)
        return {"result": True, "data": data}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": str(e)}


def list_vserver_groups(client, on_error, /, load_balancer_id, **kwargs):
    try:
        if not load_balancer_id:
            return {"result": False, "message": "need param LoadBalancerId"}
        kwargs["LoadBalancerId"] = load_balancer_id
        kwargs["IncludeRule"] = True
        kwargs["IncludeListener"] = True
        list_optional_params = ["LoadBalancerId", "IncludeRule", "IncludeListener"]
        action_name = "DescribeVServerGroups"
        request = client._set_common_request_params(action_name, list_optional_params, **kwargs)
        ali_res = client._get_result_c(request, True)
        data = client._format_resource_result("vserver_groups", ali_res)
        for index, item in enumerate(data):
            if item.get("resource_id"):
                ret = client.get_vserver_group(VServerGroupId=item["resource_id"])
                if ret["result"]:
                    item["backend_servers"] = ret["data"]["BackendServers"]["BackendServer"]
                    item["load_balancer"] = ret["data"].get("LoadBalancerId", "")
        return {"result": True, "data": data}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": str(e)}


def list_object(client, on_error, /, location, **kwargs):

    try:
        bucket = oss2.Bucket(client.auth, "http://oss-" + location + ".aliyuncs.com", kwargs["BucketName"])
        file_path = kwargs.get("file_path", "")
        object_list = bucket.list_objects(prefix=file_path, delimiter="/")
        ali_result = [item.key for item in object_list.object_list]
        ali_result.extend(object_list.prefix_list)
        return {"result": True, "data": ali_result}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": str(e)}


def list_bucket_file(client, on_error, /, bucket_name, location):
    format_func = get_format_method(client.cloud_type, "bucket_file")
    try:
        bucket = oss2.Bucket(client.auth, "http://oss-" + location + ".aliyuncs.com", bucket_name)
        file_path = ""
        object_lists = bucket.list_objects(prefix=file_path).object_list
        for item in object_lists:
            if item.key.endswith("/"):
                item.type = "DIR"
                item.parent = "/".join(item.key.split("/")[:-2]) if "/" in item.key.strip("/") else ""
                item.name = item.key.split("/")[-2]
            else:
                item.type = "FILE"
                item.parent = "/".join(item.key.split("/")[:-1]) if "/" in item.key else ""
                item.name = item.key.split("/")[-1]
        top_dir_list = [item for item in object_lists if item.parent == "" and item.type == "DIR"]
        for top_dir in top_dir_list:
            set_dir_size(top_dir, object_lists)
        ali_result = [format_func(item, bucket=bucket_name, location=location) for item in object_lists]
        return {"result": True, "data": ali_result}
    except Exception as e:
        on_error(e)
        return {"result": False, "message": str(e)}


def list_route_entry(client, on_error, /, **kwargs):
    try:
        if "RouteTableId" not in kwargs:
            return {"result": False, "message": "need param RouteTableId"}
        list_optional_params = [
            "RouteTableId",
            "RouteEntryId",
            "DestinationCidrBlock",
            "RouteEntryName",
            "IpVersion",
            "RouteEntryType",
            "NextHopId",
            "NextHopType",
            "MaxResult",
            "NextToken",
        ]
        request = DescribeRouteEntryListRequest.DescribeRouteEntryListRequest()
        kwargs["list_optional_params"] = list_optional_params
        return client._handle_list_request_with_next_token("route_entry", request, **kwargs)
    except Exception as e:
        on_error(e)
        return {"result": False, "data": [], "message": str(e)}
