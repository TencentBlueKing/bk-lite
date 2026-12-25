DEFAULT_PERMISSION = ["View", "Operate"]

VERIFY_TOKEN_USER_NOT_FOUND_MESSAGE = "User not found"
VERIFY_TOKEN_USER_NOT_FOUND_CODE = "USER_NOT_FOUND"
PASSWORD_CHANGED_TOKEN_MESSAGE = "Token has been revoked due to password change"
PASSWORD_CHANGED_ERROR_CODE = "PASSWORD_CHANGED"

# 节点查询协议 node_type，监控、CMDB 和节点管理共用。
CONTAINER_NODE_TYPE = "container"

# 节点与补丁管理共用的 CPU 架构。仓库特有别名由补丁适配器处理。
X86_64_ARCH = "x86_64"
ARM64_ARCH = "arm64"
CPU_ARCH_ALIASES = {
    "x86_64": X86_64_ARCH,
    "amd64": X86_64_ARCH,
    "arm64": ARM64_ARCH,
    "aarch64": ARM64_ARCH,
}
