"""把显式声明的客户端操作绑定为 LangChain 多实例工具。"""

from functools import partial, wraps
from inspect import Parameter, signature

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool


def _instance_tool(operation, target, injected, dispatch, *, result_type=None):
    """隐藏连接层传入的前几个参数。LangChain 读取签名生成 schema，按类型注入 RunnableConfig。"""
    original = signature(operation)
    business = list(original.parameters.values())[injected:]
    routing = [Parameter(name, Parameter.POSITIONAL_OR_KEYWORD, annotation=annotation, default=None) for name, annotation in target]
    public = original.replace(parameters=[*business, *routing])

    if result_type is not None:
        public = public.replace(return_annotation=result_type)

    @wraps(operation)
    def invoke(*args, **kwargs):
        bound = public.bind(*args, **kwargs)
        bound.apply_defaults()
        values = bound.arguments
        config = values.pop("config")
        instance_name = values.pop("instance_name")
        instance_id = values.pop("instance_id")
        return dispatch(config, instance_name, instance_id, values)

    invoke.__signature__ = public
    invoke.__annotations__ = {**operation.__annotations__, **dict(target)}
    if result_type is not None:
        invoke.__annotations__["return"] = result_type
    return tool()(invoke)


def database_tools(run):
    """MySQL 和 Oracle 的驱动向每个操作传入连接与当前实例。"""
    target = (("instance_name", str), ("instance_id", str), ("config", RunnableConfig))

    def decorate(operation):
        def dispatch(config, instance_name, instance_id, values):
            return run(config, instance_name, instance_id, partial(operation, **values))

        return _instance_tool(operation, target, 2, dispatch, result_type=str)

    return decorate


def client_tools(run, connect, target, require_confirm):
    def register(*, error_type=None, confirm=None):
        options = {"error_type": error_type} if error_type else {}

        def decorate(operation):
            def dispatch(config, instance_name, instance_id, values):
                if confirm:
                    failure = require_confirm(values["confirm"], confirm)
                    if failure:
                        return failure
                return run(config, instance_name, instance_id, connect, partial(operation, **values), **options)

            return _instance_tool(operation, target, 1, dispatch)

        return decorate

    return register
