from apps.cmdb.constants.constants import VIEW
from apps.core.openapi.secret_views import APISecretRequired, SecretAPIView, open_api_success

from .auth import CMDBOpenAPIContext
from .services import CMDBOpenAPIService, serialize_instance


class CMDBOpenAPIView(SecretAPIView):
    permission_classes = [APISecretRequired]
    context_class = CMDBOpenAPIContext

    def service(self, request):
        return CMDBOpenAPIService(CMDBOpenAPIContext.from_request(request))


class OpenClassificationListView(CMDBOpenAPIView):
    def get(self, request):
        return open_api_success(self.service(request).list_classifications())


class OpenModelListView(CMDBOpenAPIView):
    def get(self, request):
        return open_api_success(self.service(request).list_models())


class OpenModelDetailView(CMDBOpenAPIView):
    def get(self, request, model_id):
        return open_api_success(self.service(request).get_model(model_id))


class OpenModelAttrsView(CMDBOpenAPIView):
    def get(self, request, model_id):
        return open_api_success(self.service(request).get_model_attrs(model_id))


class OpenModelAssociationsView(CMDBOpenAPIView):
    def get(self, request, model_id):
        return open_api_success(self.service(request).get_model_associations(model_id))


class OpenInstanceCollectionView(CMDBOpenAPIView):
    def get(self, request, model_id):
        return open_api_success(self.service(request).list_instances(model_id, request.query_params))

    def post(self, request, model_id):
        return open_api_success(
            self.service(request).create_instance(model_id, request.data),
            status_code=201,
        )


class OpenInstanceDetailView(CMDBOpenAPIView):
    def get(self, request, model_id, inst_uuid):
        service = self.service(request)
        service.context.require_feature("asset_info-View")
        return open_api_success(serialize_instance(service._get_instance(model_id, inst_uuid, VIEW)))

    def patch(self, request, model_id, inst_uuid):
        return open_api_success(self.service(request).update_instance(model_id, inst_uuid, request.data))

    def delete(self, request, model_id, inst_uuid):
        return open_api_success(self.service(request).delete_instance(model_id, inst_uuid))


class OpenInstanceAssociationsView(CMDBOpenAPIView):
    def get(self, request, model_id, inst_uuid):
        return open_api_success(self.service(request).list_instance_associations(model_id, inst_uuid))

    def post(self, request, model_id, inst_uuid):
        return open_api_success(
            self.service(request).create_instance_association(model_id, inst_uuid, request.data),
            status_code=201,
        )


class OpenInstanceAssociationDetailView(CMDBOpenAPIView):
    def delete(self, request, model_id, inst_uuid, dst_inst_uuid, model_asst_id):
        return open_api_success(self.service(request).delete_instance_association(model_id, inst_uuid, dst_inst_uuid, model_asst_id))


class OpenBatchCreateView(CMDBOpenAPIView):
    def post(self, request, model_id):
        return open_api_success(
            self.service(request).batch_create_instances(model_id, request.data),
            status_code=201,
        )


class OpenBatchUpdateView(CMDBOpenAPIView):
    def post(self, request, model_id):
        return open_api_success(self.service(request).batch_update_instances(model_id, request.data))


class OpenBatchDeleteView(CMDBOpenAPIView):
    def post(self, request, model_id):
        return open_api_success(self.service(request).batch_delete_instances(model_id, request.data))
