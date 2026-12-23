"""把显式声明的客户端操作绑定为 LangChain 多实例工具。"""

from functools import wraps
from inspect import Parameter, signature

from langchain_core.tools import tool


def client_tools(run, connect, target, require_confirm):
    """保留工具各自的参数顺序。LangChain 读取签名生成 schema，按类型注入 RunnableConfig。"""
    routing = [Parameter(name, Parameter.POSITIONAL_OR_KEYWORD, annotation=annotation, default=None) for name, annotation in target]

    def register(*, error_type=None, confirm=None):
        def decorate(operation):
            original = signature(operation)
            business = list(original.parameters.values())[1:]  # 第一个参数由连接层提供。
            public = original.replace(parameters=[*business, *routing])
            options = {"error_type": error_type} if error_type else {}

            @wraps(operation)
            def invoke(*args, **kwargs):
                bound = public.bind(*args, **kwargs)
                bound.apply_defaults()
                values = bound.arguments
                if confirm:
                    failure = require_confirm(values["confirm"], confirm)
                    if failure:
                        return failure

                config = values.pop("config")
                instance_name = values.pop("instance_name")
                instance_id = values.pop("instance_id")
                return run(config, instance_name, instance_id, connect, lambda client: operation(client, **values), **options)

            invoke.__signature__ = public
            invoke.__annotations__ = {**operation.__annotations__, **dict(target)}
            return tool()(invoke)

        return decorate

    return register
