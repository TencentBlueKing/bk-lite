"""源主机快照和传输配对。上传文件不带这些字段。"""

import ntpath
import posixpath
import re
from collections import Counter

from apps.job_mgmt.utils.i18n import job_message

MAX_SOURCE_BYTES = 500 * 1024**2
MAX_SOURCE_FILES = 50
MAX_JOB_BYTES = 2 * 1024**3


class SourceFileError(ValueError):
    pass


def validate_source_path(path, os_type):
    path = str(path or "").strip()
    windows = os_type == "windows"
    parent = (ntpath if windows else posixpath).dirname(path)
    if ".." in path or "**" in path or any(c in parent for c in "*?") or any(ord(c) < 32 for c in path):
        raise SourceFileError(job_message(None, "error.source_pattern", "路径不支持 ..、目录通配符或递归通配符 **"))
    if not (re.match(r"^[A-Za-z]:[\\/]", path) if windows else path.startswith("/")):
        raise SourceFileError(job_message(None, "error.source_file_path_absolute", "源文件路径必须是绝对路径"))
    return path


def _directory(target):
    name = re.sub(r'[<>:"/\\|?*{\x00-\x1f]', "_", str(target.ip or target.name or ""))[:200].strip(" .")
    if not name:
        return str(target.id)
    return "_" + name if re.fullmatch(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..*)?", name, re.I) else name


def _same_host(source, destination):
    source_id = str(source.id)
    destination_ids = {str(destination.get("target_id") or ""), str(destination.get("node_id") or "")}
    destination_ids.discard("")
    if source_id in destination_ids:
        return True
    region = destination.get("cloud_region_id")
    return bool(source.ip and source.ip == destination.get("ip") and (region is None or str(region) == str(source.cloud_region_id)))


def target_key(target):
    return str(target.get("node_id") or target.get("target_id") or "")


def plan_sources(sources, path, destinations, group):
    multi = len(sources) > 1
    group = multi if group is None else group
    names = [_directory(s) for s in sources]
    counts = Counter(n.casefold() for n in names)
    used = {n.casefold() for n in names if counts[n.casefold()] == 1}
    markers = []
    valid_pairs = 0
    for source, name in zip(sources, names):
        path = validate_source_path(path, source.os_type)
        if counts[name.casefold()] > 1:
            name = f"{name}_{source.id}"
            while name.casefold() in used:
                name += "_"
            used.add(name.casefold())
        skipped = [target_key(t) for t in destinations if _same_host(source, t)]
        if skipped and not multi:
            raise SourceFileError(job_message(None, "error.source_target_also_destination", "单源分发时，源目标不能同时作为接收目标，请移除重复主机"))
        valid_pairs += len(destinations) - len(skipped)
        markers.append(
            {
                "source_kind": "target",
                "source_target_id": source.id,
                "source_target_name": source.name,
                "source_target_ip": source.ip,
                "source_region_id": source.cloud_region_id,
                "source_file_path": path,
                "name": ntpath.basename(path),
                "file_key": "",
                "group_by_source": group,
                "source_dir": name if group else "",
                "skip_targets": skipped,
            }
        )
    if not valid_pairs:
        raise SourceFileError(job_message(None, "error.source_no_pairs", "源目标与接收目标完全重合，没有可传输的主机组合"))
    return markers


def write_path(root, item):
    directory = item.get("source_dir")
    return posixpath.join(root.replace("\\", "/"), directory) if directory else root


def split_target_files(files, target):
    """一个跳过项代表一对主机（不是每个命中文件一个）。"""
    key = target_key(target)
    writes, skipped = [], {}
    for item in files:
        if key in item.get("skip_targets", []):
            skipped[item["source_target_id"]] = {
                "source_target_id": item["source_target_id"],
                "skipped": True,
                "success": True,
                "reason": "源与目标为同一主机，已跳过",
                "file_name": item.get("source_target_name"),
                "error": "",
            }
        elif item.get("file_key") or item.get("source_kind") != "target":
            writes.append(item)
    return writes, list(skipped.values())
