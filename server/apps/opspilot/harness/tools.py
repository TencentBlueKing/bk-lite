import json
import re

from .types import RunError

SEARCH = "search_tools"
LOAD = "load_tools"
MAX_LOADED_TOOLS = 8
DISCOVERY = [
    {
        "name": SEARCH,
        "active": True,
        "description": "搜索已授权业务工具，返回名称和用途。空查询列出工具，使用 offset 翻页。",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}, "offset": {"type": "integer", "minimum": 0}}},
    },
    {
        "name": LOAD,
        "active": True,
        "description": "按名称启用本次任务所需的业务工具，下一轮即可直接调用。每次替换之前按需启用的工具。",
        "parameters": {
            "type": "object",
            "properties": {"names": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": MAX_LOADED_TOOLS}},
            "required": ["names"],
        },
    },
]


class ToolRegistry:
    def __init__(self, session):
        self.session = session
        self.specs = list(session.tools)
        self.catalog = {t["name"]: t for t in self.specs if not t["active"]}
        if any(t["name"] in (SEARCH, LOAD) for t in self.specs) or len({t["name"] for t in self.specs}) != len(self.specs):
            raise RunError("智能体工具名称冲突")
        self.retainable = set()
        if self.catalog:
            if not getattr(session, "evidence", ()):
                self.retainable = set(getattr(session, "retainable_tools", ())) & self.catalog.keys()
            search, load = DISCOVERY
            if self.retainable:
                load = {**load, "description": "按名称启用本次任务的工具，替换上批选择。名额允许时保留已加载的无参数基础查询，实际列表以回执为准。"}
            self.specs.extend([search, load])
        self.resident = {t["name"] for t in self.specs if t["active"]}
        self.active = set(self.resident)
        self.seen = set()
        self.unavailable = set()

    def _search(self, args):
        words = re.findall(r"\w+", args.get("query", "").casefold())
        hits = []
        for name, spec in self.catalog.items():
            desc = spec["description"]
            if not words or any(word in (name + " " + desc).casefold() for word in words):
                hits.append({"name": name, "description": desc[:160]})
        offset = max(0, args.get("offset", 0))
        return {"content": json.dumps({"total": len(hits), "tools": hits[offset : offset + 20]}, ensure_ascii=False)}

    async def call(self, name, args, call_id):
        if not call_id or call_id in self.seen or name not in self.active or self.session.terminal is not None:
            return {"content": "工具未授权、调用重复或本轮已结束", "stop": True, "error": True}
        self.seen.add(call_id)
        if name == SEARCH:
            return self._search(args)
        if name == LOAD:
            if len(args["names"]) > MAX_LOADED_TOOLS:
                return {"content": f"单次最多启用 {MAX_LOADED_TOOLS} 个工具。", "error": True}
            names = set(args["names"])
            if not names or not names <= self.catalog.keys():
                missing = frozenset(names - self.catalog.keys())
                if missing in self.unavailable:
                    return {"content": "所选工具不可用，已停止重复加载。", "error": True, "stop": True}
                self.unavailable.add(missing)
                return {"content": "请先搜索可用工具并核对名称", "error": True}
            remaining = MAX_LOADED_TOOLS - len(names)
            retained = sorted((self.active & self.retainable) - names)[:remaining]
            names.update(retained)
            self.active = self.resident | names
            return {"content": "已启用 " + ", ".join(sorted(names)), "active": sorted(self.active)}
        result = await self.session.call(name, args, call_id)
        if isinstance(result, str):
            result = {"content": result}
        return result
