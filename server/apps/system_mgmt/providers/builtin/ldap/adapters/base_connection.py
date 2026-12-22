from apps.system_mgmt.providers.runtime import CapabilityExecutionResult

from . import client


class LDAPBaseConnectionAdapter:
    @classmethod
    def test_connection(cls, config: dict, provider_key: str, capability_key: str, **kwargs):
        result = client.test_ldap_connection(config, require_base_dn=True)
        if result.success:
            return CapabilityExecutionResult.success_result("LDAP base connection is ready")
        return result
