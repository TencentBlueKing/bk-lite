from django.db.models import Count, Q, QuerySet

from apps.node_mgmt.utils.task_result_schema import normalize_task_result_for_read, project_task_status_from_summary


def collector_task_page(task_id, authorized_nodes: QuerySet, query: dict) -> dict:
    """安装和操作任务共用节点分页。状态筛选只影响明细，汇总始终覆盖当前任务的全部授权节点。"""
    statuses = query.get("status")
    rows = authorized_nodes.filter(status__in=statuses) if statuses else authorized_nodes
    page, page_size = query["page"], query["page_size"]
    start = (page - 1) * page_size
    total = rows.count()
    rows = rows.select_related("node").prefetch_related("node__nodeorganization_set").order_by("id")
    items = [
        {
            "node_id": row.node_id,
            "status": row.status,
            "result": normalize_task_result_for_read(row.result),
            "ip": row.node.ip,
            "os": row.node.operating_system,
            "node_name": row.node.name,
            "organizations": [rel.organization for rel in row.node.nodeorganization_set.all()],
            "install_method": row.node.install_method,
        }
        for row in rows[start : start + page_size]
    ]
    summary = authorized_nodes.aggregate(
        total=Count("id"),
        waiting=Count("id", filter=Q(status="waiting")),
        running=Count("id", filter=Q(status="running")),
        success=Count("id", filter=Q(status="success")),
        error=Count("id", filter=Q(status="error")),
        timeout=Count("id", filter=Q(result__overall_status="timeout")),
        cancelled=Count("id", filter=Q(result__overall_status="cancelled")),
    )
    return {
        "task_id": task_id,
        "status": project_task_status_from_summary(summary),
        "summary": summary,
        "items": items,
        "count": total,
        "page": page,
        "page_size": page_size,
    }
