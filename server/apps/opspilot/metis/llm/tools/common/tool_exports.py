def export_tools(namespace, *tools, wrap=None, include_constructor=True):
    """用同一份有序白名单发布包属性和 __all__，供运行时发现及工具目录使用。"""
    if wrap:
        for tool in tools:
            wrap(tool)
    exports = {tool.name if hasattr(tool, "name") else tool.__name__: tool for tool in tools}
    namespace.update(exports)
    return ["CONSTRUCTOR_PARAMS", *exports] if include_constructor else list(exports)
