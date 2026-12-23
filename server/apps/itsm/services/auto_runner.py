import requests

from apps.core.logger import itsm_logger as logger
from apps.core.utils.ssrf_validator import SSRFError, SSRFValidator
from apps.itsm.models import DataTable, DataTableRow
from apps.itsm.services.auto_action_policy import supports_action


def run_auto_action(ticket, kind: str, config: dict, operator: str) -> tuple[str, dict]:
    """执行已支持的自动动作。"""
    config = config or {}
    if not supports_action("auto", kind) or kind == "job_template":
        return "skipped", {"reason": "自动动作已停用或需要由作业模板执行器处理"}
    if kind == "integration":
        from apps.itsm.services.integrations import run_for_ticket

        return run_for_ticket(ticket, config, operator)
    if kind == "table" and config.get("table_key"):
        table = DataTable.objects.filter(domain=ticket.domain, key=config["table_key"]).first()
        if table is None:
            return "skipped", {"reason": "数据表不存在"}
        DataTableRow.objects.create(
            table=table,
            domain=ticket.domain,
            data=config.get("data") or {"ticket": ticket.sn},
            created_by=operator,
            updated_by=operator,
        )
        return "done", {"table": table.key}
    if kind == "http":
        return _run_http(config)
    return "skipped", {"reason": "未配置可执行动作"}


def _run_http(config: dict) -> tuple[str, dict]:
    url = str(config.get("url") or "")
    try:
        SSRFValidator().validate_url(url)
        response = requests.request(str(config.get("method") or "GET"), url, timeout=3, allow_redirects=False)
    except (SSRFError, requests.RequestException) as exc:
        logger.warning("自动节点 HTTP 失败 error_type=%s", type(exc).__name__)
        return "failed", {"error_type": type(exc).__name__}
    return ("done" if 200 <= response.status_code < 300 else "failed"), {"status_code": response.status_code}
