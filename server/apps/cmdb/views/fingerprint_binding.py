from rest_framework import status
from rest_framework.viewsets import ViewSet

from apps.cmdb.models.collect_model import ScanFingerprintBinding
from apps.cmdb.services.fingerprint_binding import FingerprintBindingError, save_fingerprint_binding
from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.web_utils import WebUtils


class FingerprintBindingViewSet(ViewSet):
    @HasPermission("soid_library-View")
    def list(self, request):
        model_id = str(request.query_params.get("model_id") or "").strip()
        if not model_id:
            return WebUtils.response_error(error_message="model_id 不能为空", status_code=status.HTTP_400_BAD_REQUEST)
        binding = ScanFingerprintBinding.objects.filter(model_id=model_id).first()
        if binding is None:
            return WebUtils.response_success({"model_id": model_id, "attr_map": {}, "inst_name_template": ""})
        return WebUtils.response_success(
            {
                "model_id": binding.model_id,
                "attr_map": binding.attr_map or {},
                "inst_name_template": binding.inst_name_template or "",
            }
        )

    @HasPermission("soid_library-Add")
    def create(self, request):
        try:
            binding = save_fingerprint_binding(
                request.data.get("model_id"),
                request.data.get("attr_map") or {},
                request.data.get("inst_name_template") or "",
            )
        except FingerprintBindingError as exc:
            return WebUtils.response_error(error_message=str(exc), status_code=status.HTTP_400_BAD_REQUEST)
        return WebUtils.response_success(
            {
                "model_id": binding.model_id,
                "attr_map": binding.attr_map or {},
                "inst_name_template": binding.inst_name_template or "",
            }
        )
