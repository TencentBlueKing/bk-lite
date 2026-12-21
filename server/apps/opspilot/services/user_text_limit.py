"""用户原文的字符上限。附件解析文本和页面上下文不经过这里。"""

USER_TEXT_CHAR_LIMIT = 4000
REFUSAL_SENTENCE = "文本超过 4000 个字符。请改为上传 txt，或通过日志中心查询后再聚类。"


def refusal_for_user_text(text: str) -> str | None:
    """空文本和不超过 4000 个字符的原文可以发送。更长则返回拒绝句。"""
    if not text or len(text) <= USER_TEXT_CHAR_LIMIT:
        return None
    return REFUSAL_SENTENCE
