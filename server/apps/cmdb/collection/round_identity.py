def same_collection_round(admission, marker) -> bool:
    """接纳结果和完成标记的 round_key 相同，才是同一轮。空身份不算配对。"""
    left = str((admission or {}).get("round_key") or "")
    right = str((marker or {}).get("round_key") or "")
    return bool(left) and left == right
