"""保留 OpsPilot 现有的调用身份接口。"""

from apps.core.utils.caller_identity import (
    CALLER_IDENTITY_CONFIG_KEY,
    CallerIdentityError,
    capture_caller_identity,
    mark_api_secret_identity,
)

__all__ = ["CALLER_IDENTITY_CONFIG_KEY", "CallerIdentityError", "capture_caller_identity", "mark_api_secret_identity"]
