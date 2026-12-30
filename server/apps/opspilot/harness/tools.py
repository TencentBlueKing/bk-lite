import json
from functools import cached_property

from .tool_search import EndpointIndex, ToolIndex
from .types import RunError

SEARCH = "tool_search"
DEFAULT_SEARCH_LIMIT = 8
_SOURCE_LABELS = {
    "openapi_http": "平台业务接口",
    "ops_analysis_dashboard": "运营分析看板与数据源",
    "attachment": "附件交付",
    "python": "工作区计算",
    "date": "日期时间",
    "conversation_skill_package": "会话技能包",
}
DISCOVERY = {
    "name": SEARCH,
    "active": True,
    "description": "按工具名、用途或参数搜索已授权工具。匹配的定义从下一轮起直接可用。空查询浏览目录，使用 offset 翻页。",
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "简短关键词或准确工具名。省略或留空可浏览。"},
            "limit": {"type": "integer", "minimum": 1, "default": DEFAULT_SEARCH_LIMIT, "description": "本次返回条数，可按需要调整。"},
            "offset": {"type": "integer", "minimum": 0, "description": "从第几个匹配项开始，首项为 0。"},
        },
        "additionalProperties": False,
    },
}


def _tool_name(schema):
    # OpenAI wraps functions, Anthropic puts the name on the schema itself.
    return schema.get("function", schema)["name"]


class ToolRegistry:
    def __init__(self, session):
        self.session = session
        self.specs = list(session.tools)
        names = {tool["name"] for tool in self.specs}
        if names.intersection({SEARCH, "search_tools", "load_tools"}) or len(names) != len(self.specs):
            raise RunError("智能体工具名称冲突")
        self.catalog = {t["name"]: t for t in self.specs if not t["active"]}
        self.load_endpoints = getattr(session, "discovery_endpoints", None) if "openapi_http" in self.catalog else None
        if self.catalog:
            discovery = DISCOVERY.copy()
            modules = sorted({spec["module"] for spec in self.catalog.values() if spec.get("module")})
            if modules:
                sources = [f"{name}（{_SOURCE_LABELS[name]}）" if name in _SOURCE_LABELS else name for name in modules]
                discovery["description"] += "可检索模块：" + "、".join(sources) + "。"
            if self.load_endpoints:
                discovery["description"] += (
                    "按用途、参数或路径也可检索授权接口。endpoints 由 openapi_http 调用，request_schema 描述 body。"
                    "schema_truncated 表示定义过大，请查完整目录。跨轮恢复的 HTTP 工具仅可查询，写入前请重新搜索。"
                )
            self.specs.append(discovery)
        self.resident = {t["name"] for t in self.specs if t["active"]}
        self.recent = {}
        self.query_only = getattr(session, "query_only_tools", {})
        self.restricted = set()
        self.seen = set()
        self.endpoint_index = None
        # 只信任宿主恢复的工具回执。新任务、模型历史和当前已撤权的工具均不继承。
        readonly = getattr(session, "is_read_only_tool", None)
        for item in getattr(session, "evidence", ()):
            name = item.get("tool")
            if name in self.catalog and (name in self.query_only or (readonly and readonly(name))):
                self._touch(name)
        self.restored = set(self.recent)
        if self.restored:
            self.restricted = self.query_only.keys() & self.restored
            self.specs = [{**tool, "active": True} if tool["name"] in self.restored else tool for tool in self.specs]

    @cached_property
    def index(self):
        return ToolIndex(self.catalog)

    @property
    def active(self):
        return self.resident | self.recent.keys()

    def _touch(self, name):
        self.recent.pop(name, None)
        self.recent[name] = None

    async def _search(self, args):
        if not isinstance(args, dict) or args.keys() - DISCOVERY["parameters"]["properties"].keys():
            return {"content": "请使用 query、limit 和 offset 搜索工具。", "error": True}
        query = args.get("query", "")
        limit, offset = args.get("limit", DEFAULT_SEARCH_LIMIT), args.get("offset", 0)
        if not isinstance(query, str) or type(limit) is not int or limit <= 0 or type(offset) is not int or offset < 0:
            return {"content": "query 应为文本，limit 应为正整数，offset 应为非负整数。", "error": True}
        query = query.strip()
        exact_tool = any(name.casefold() == query.casefold() for name in self.catalog)
        endpoints = []
        if self.load_endpoints and query and not exact_tool:
            if self.endpoint_index is None:
                self.endpoint_index = EndpointIndex(self.catalog, await self.load_endpoints())
            matches = self.endpoint_index.search(query)
            page, endpoints = self.endpoint_index.page(matches[offset : offset + limit])
        else:
            matches = self.index.search(query)
            page = matches[offset : offset + limit]
        if page:
            # 最相关的定义最后移除。未命中及越界翻页不改变可用工具。
            for name in reversed(page):
                self._touch(name)
            self.restored.difference_update(page)
            self.restricted = (self.query_only.keys() & self.recent.keys()) - set(page)
        result = {"total": len(matches), "tools": list(dict.fromkeys(page))}
        if endpoints:
            result["endpoints"] = endpoints
        if offset + len(page) < len(matches):
            result["next_offset"] = offset + len(page)
        if self.restricted:
            result["query_only"] = sorted(self.restricted)
        return {"content": json.dumps(result, ensure_ascii=False, separators=(",", ":")), "active": sorted(self.active)}

    def fit(self, schemas, tokens, budget):
        """按当前协议的真实定义计费。Pi 可能仍携带上一轮已移出的工具。"""
        active = self.active
        schemas[:] = [schema for schema in schemas if _tool_name(schema) in active]
        cost = tokens(schemas) if schemas else 0
        keep = int(bool(self.recent.keys() - self.restored))
        if cost <= budget or len(self.recent) <= keep:
            return cost
        # 整组编码可能合并相邻定义的边界。二分查找可容纳的最长近期序列，保留首选命中。
        recent = list(self.recent)

        def retained(drop):
            removed = set(recent[:drop])
            return [schema for schema in schemas if _tool_name(schema) not in removed]

        low, high = 1, len(recent) - keep
        while low < high:
            mid = (low + high) // 2
            if tokens(retained(mid)) > budget:
                low = mid + 1
            else:
                high = mid
        schemas[:] = retained(low)
        for name in recent[:low]:
            del self.recent[name]
            self.restricted.discard(name)
        return tokens(schemas) if schemas else 0

    async def call(self, name, args, call_id):
        if not call_id or call_id in self.seen or name not in self.active or self.session.terminal is not None:
            if self.session.terminal is None:
                self.session.terminal_failed = True
            return {"content": "工具未授权、调用重复或本轮已结束", "stop": True, "error": True}
        self.seen.add(call_id)
        if name == SEARCH:
            return await self._search(args)
        if name in self.restricted and not self.query_only[name](args):
            return {"content": f"{name} 当前仅可查询。写入前请用 tool_search 搜索该工具名。", "error": True}
        if name in self.catalog:
            self._touch(name)
        result = await self.session.call(name, args, call_id)
        if isinstance(result, str):
            result = {"content": result}
        if result.pop("saved", False):
            for reader in ("grep", "read_file"):
                if reader in self.catalog:
                    self._touch(reader)
            result["active"] = sorted(self.active)
        return result
