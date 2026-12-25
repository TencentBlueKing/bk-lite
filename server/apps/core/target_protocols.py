"""作业与补丁目标共用的 SSH、WinRM 连接协议选项。"""


class SSHCredentialType:
    """SSH 凭据类型"""

    PASSWORD = "password"
    KEY = "key"

    CHOICES = (
        (PASSWORD, "密码"),
        (KEY, "密钥"),
    )


class WinRMScheme:
    """WinRM 连接协议"""

    HTTP = "http"
    HTTPS = "https"

    CHOICES = (
        (HTTP, "HTTP"),
        (HTTPS, "HTTPS"),
    )


class WinRMTransport:
    """WinRM 认证传输方式"""

    BASIC = "basic"
    NTLM = "ntlm"
    KERBEROS = "kerberos"
    CREDSSP = "credssp"

    CHOICES = (
        (BASIC, "Basic"),
        (NTLM, "NTLM"),
        (KERBEROS, "Kerberos"),
        (CREDSSP, "CredSSP"),
    )
