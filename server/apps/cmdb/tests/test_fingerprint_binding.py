import pytest

from apps.cmdb.models.collect_model import ScanFingerprintBinding
from apps.cmdb.services.fingerprint_binding import FingerprintBindingError, save_fingerprint_binding

pytestmark = pytest.mark.django_db


def test_binding_is_one_row_per_model():
    save_fingerprint_binding("pos_terminal", {"host": "ip_addr", "port": "listen_port"}, "{host}-{port}")
    save_fingerprint_binding("pos_terminal", {"host": "ip_addr", "process": "process_cmd"}, "{host}")
    assert ScanFingerprintBinding.objects.filter(model_id="pos_terminal").count() == 1
    saved = ScanFingerprintBinding.objects.get(model_id="pos_terminal")
    assert saved.attr_map == {"host": "ip_addr", "process": "process_cmd"}
    assert saved.inst_name_template == "{host}"


def test_binding_rejects_duplicate_attribute():
    with pytest.raises(FingerprintBindingError, match="同一个属性"):
        save_fingerprint_binding("pos_terminal", {"host": "ip_addr", "port": "ip_addr"})


def test_binding_rejects_builtin_model():
    with pytest.raises(FingerprintBindingError, match="内置模型"):
        save_fingerprint_binding("mysql", {"host": "ip_addr"})


def test_binding_rejects_unknown_template_token():
    with pytest.raises(FingerprintBindingError, match="shop"):
        save_fingerprint_binding("pos_terminal", {"host": "ip_addr"}, "{host}-{shop}")
