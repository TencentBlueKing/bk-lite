"""工具主动索要用户输入的私有元数据。工具正文仍作为业务结果交付。"""

from langchain_core.messages import ToolMessage


def user_input_artifact(question: str, options: list[str]) -> dict:
    return {"user_input_request": {"question": question, "options": options}}


def register_input_replay(tool, accepts_request):
    """声明本地工具可以用原参数处理哪些选择卡。判定函数不进入模型 schema 或 tracing 元数据。"""
    tool._accepts_input_replay = accepts_request


def tool_input_request(message: ToolMessage) -> dict | None:
    artifact = message.artifact
    if message.status == "error" or not isinstance(artifact, dict):
        return None
    request = artifact.get("user_input_request")
    if message.name in {"job_mgmt_run_custom", "openapi_http"} and "job_confirmation" in artifact:
        request = artifact["job_confirmation"]
        if not isinstance(request, dict) or not request.get("id"):
            return None
    if not isinstance(request, dict) or not isinstance(request.get("question"), str) or not request["question"].strip():
        return None
    options = request.get("options")
    if not isinstance(options, list) or not all(isinstance(option, str) and option.strip() for option in options):
        return None
    return request
