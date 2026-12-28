# -- coding: utf-8 --
# @File: middleware.py
# @Time: 2025/11/12 15:10
# @Author: windyzhao
from apps.cmdb.collection.collect_tasks.registry import RegisteredCollect as MiddlewareCollect

__all__ = ["MiddlewareCollect"]
