import base64
import shutil
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from apps.job_mgmt.models import JobExecution, Target
from apps.job_mgmt.serializers.execution import FileDistributionSerializer
from apps.job_mgmt.services import source_pull as pull
from apps.job_mgmt.services.file_distribution_runner import FileDistributionRunner
from apps.job_mgmt.services.source_distribution_plan import SourceFileError, plan_sources, validate_source_path
from apps.job_mgmt.services.source_target_file import manifest_command, parse_manifest
from apps.job_mgmt.tasks import advance_source_pull


def source(pk, ip, region=1):
    return SimpleNamespace(id=pk, ip=ip, name=f"host-{pk}", cloud_region_id=region, os_type="linux")


def test_same_ip_different_regions_and_self_copy():
    rows = plan_sources([source(12, "10.0.0.5"), source(13, "10.0.0.5", 2)], "/reports/*.txt", [{"target_id": 12}], None)
    assert [r["source_dir"] for r in rows] == ["10.0.0.5_12", "10.0.0.5_13"]
    assert [r["skip_targets"] for r in rows] == [["12"], []]


@pytest.mark.parametrize("path", ["/reports/../a", "/reports/**/*.log", "/reports/*/a", "foo.txt"])
def test_invalid_paths(path):
    with pytest.raises(SourceFileError):
        validate_source_path(path, "linux")


def test_single_and_all_self_copy_rejected():
    with pytest.raises(SourceFileError, match="单源"):
        plan_sources([source(1, "10.0.0.1")], "/a", [{"target_id": 1}, {"target_id": 2}], None)
    with pytest.raises(SourceFileError, match="没有可传输"):
        plan_sources([source(1, "10.0.0.1"), source(2, "10.0.0.1")], "/a", [{"node_id": "n", "ip": "10.0.0.1"}], True)


def test_single_level_glob_real_directory_and_count_limit(tmp_path):
    child = tmp_path / "sub"
    child.mkdir()
    (child / "1.log").touch()
    (tmp_path / "1.log").write_text("123")
    (tmp_path / "2.txt").touch()
    path = str(tmp_path / "?.log")

    def run(pattern):
        return subprocess.check_output(["sh", "-c", manifest_command(pattern, False)], text=True)

    assert parse_manifest(run(path), path, False) == [{"name": "1.log", "size": 3, "path": str(tmp_path / "1.log")}]
    with pytest.raises(SourceFileError, match="源路径是目录"):
        parse_manifest(run(str(child)), str(child), False)
    for i in range(50):
        (tmp_path / f"f{i}.log").touch()
    path = str(tmp_path / "*.log")
    with pytest.raises(SourceFileError, match="50"):
        parse_manifest(run(path), path, False)


def test_file_and_job_caps():
    for size in (500 * 1024**2, 500 * 1024**2 + 1):
        line = "FILES:" + base64.b64encode(f"{size} f.txt\0".encode()).decode()
        if size == 500 * 1024**2:
            assert parse_manifest(line, r"C:\r\*.txt", True)[0]["size"] == size
        else:
            with pytest.raises(SourceFileError, match="500MB"):
                parse_manifest(line, r"C:\r\*.txt", True)
    state = {"bytes": pull.MAX_JOB_BYTES - 1}
    pull._budget(state, [{"size": 1}])
    with pytest.raises(SourceFileError, match="2GB"):
        pull._budget(state, [{"size": 2}])


def test_real_powershell_protocol(tmp_path):
    from apps.job_mgmt.services.source_target_file import chunk_command, decode_chunk

    pwsh = shutil.which("pwsh")
    if not pwsh:
        pytest.skip("PowerShell runtime not installed")

    def run(command):
        return subprocess.check_output([pwsh, "-NoProfile", "-NonInteractive", "-Command", command], text=True)

    sample = tmp_path / "区域一.csv"
    sample.write_bytes(b"abc\0xyz")
    pattern = str(tmp_path / "*.csv")
    assert parse_manifest(run(manifest_command(pattern, True)), pattern, True)[0]["size"] == 7
    assert decode_chunk(run(chunk_command(str(sample), 2, 4, True)), 4) == b"c\0xy"
    assert run(manifest_command(str(tmp_path), True)).strip() == "DIRECTORY"


def test_legacy_and_upload_contract():
    common = {"name": "job", "target_source": "manual", "target_list": [{"target_id": 3}], "target_path": "/out"}
    upload = FileDistributionSerializer(data={**common, "file_ids": [99]})
    assert upload.is_valid(), upload.errors
    assert upload.validated_data["file_ids"] == [99] and "group_by_source" not in upload.validated_data
    legacy = FileDistributionSerializer(data={**common, "file_source": "target", "source_target_id": 12, "source_file_path": "/f"})
    assert legacy.is_valid(), legacy.errors
    assert legacy.validated_data["source_target_ids"] == [12] and legacy.validated_data["group_by_source"] is False


@pytest.mark.django_db
@pytest.mark.parametrize("mode", ["one-many", "many-one", "partial", "none", "windows"])
def test_pull_and_distribute(mode, tmp_path, monkeypatch):
    """真实 runner / SQLite，模拟远程主机与对象存储。队列每次只投递一条消息。"""
    windows = mode == "windows"
    single = mode in ("one-many", "windows", "none")
    sources = [
        Target.objects.create(name=f"s{i}", ip="10.0.0.5", team=[1], cloud_region_id=i, os_type="windows" if windows else "linux")
        for i in range(1 if single else 2)
    ]
    dests = [{"node_id": k, "name": k, "ip": "10.0.1.1"} for k in (["a", "b"] if mode == "one-many" else ["a"])]
    src = tmp_path / "report.csv"
    src.write_bytes(b"abc")
    pattern = r"C:\in\*.csv" if windows else str(tmp_path / "*.csv")
    files = plan_sources(sources, pattern, dests, None)
    execution = JobExecution.objects.create(
        job_type="file", status="pending", target_source="node_mgmt", target_list=dests, files=files, target_path="/out", team=[1], timeout=120
    )
    runner = FileDistributionRunner(execution.id)
    queue, objects, writes = [], {}, []
    monkeypatch.setattr(advance_source_pull, "apply_async", lambda **kwargs: queue.append(kwargs["args"]))
    monkeypatch.setattr(runner, "_handle_distribution_path_blocked", lambda *args: False)

    def output(r, execution, target, command):
        if mode == "none" or (mode == "partial" and target.id == sources[0].id):
            raise SourceFileError("missing report")
        return subprocess.check_output(["sh", "-c", command], text=True)

    monkeypatch.setattr(pull, "linux_output", output)

    async def put(stream, key):
        objects[key] = stream.read()

    monkeypatch.setattr(pull, "upload_file_to_s3", put)

    async def assemble(keys, stream):
        for key in keys:
            stream.write(objects[key])

    async def delete(keys, max_concurrency):
        for key in keys:
            objects.pop(key)
        return dict.fromkeys(keys)

    monkeypatch.setattr(pull, "_assemble", assemble)
    monkeypatch.setattr(pull, "delete_s3_files", delete)
    rpc = Mock()
    monkeypatch.setattr("apps.job_mgmt.services.source_target_file.AnsibleExecutor", lambda _: rpc)
    monkeypatch.setattr(runner, "_get_ansible_node", lambda _: "node")
    monkeypatch.setattr(runner, "_build_host_credentials", lambda *a, **k: [{}])
    rpc.adhoc.return_value = {"accepted": True, "task_id": "task"}

    def response(data):
        return {"status": "success", "result": {"result": [{"status": "success", "stdout": data}]}}

    rpc.task_query.side_effect = [
        {"status": "running"},
        response("FILES:" + base64.b64encode(b"3 report.csv\0").decode()),
        response("YWJj"),
    ]

    def write(key, name, directory, timeout, overwrite, node):
        writes.append((node, directory, name, objects[key]))
        return {"success": True}

    monkeypatch.setattr(runner, "download_to_local_target", write)
    monkeypatch.setattr(runner, "prepare_node_directory", Mock())
    monkeypatch.setattr(
        runner,
        "run_distribution_for_targets",
        lambda ex, ts, fs, p, ow, _: [runner.distribute_file_to_target(t, ex.target_source, fs, p, ex.timeout, ow, ex.id, ex) for t in ts],
    )
    runner.run()
    for _ in range(12):
        if not queue:
            break
        assert len(queue) == 1
        _, token, state = queue.pop()
        calls = rpc.adhoc.call_count + rpc.task_query.call_count
        pull.advance(runner, token, state)
        pull.advance(runner, token, state)  # 重复投递不得重复读取、写入。
        assert rpc.adhoc.call_count + rpc.task_query.call_count - calls <= 1
    execution.refresh_from_db()
    assert not queue
    assert execution.status == ("failed" if mode in ("partial", "none") else "success")
    expected_sources = [] if mode == "none" else sources[1:] if mode == "partial" else sources
    assert writes == [(d["node_id"], "/out" if single else f"/out/10.0.0.5_{s.id}", "report.csv", b"abc") for d in dests for s in expected_sources]
    assert [f["pull_error"] for f in execution.files if f.get("pull_error")] == (["missing report"] if mode in ("partial", "none") else [])
    if windows:
        assert rpc.adhoc.call_count == 2 and rpc.task_query.call_count == 3
        assert all("source-tmp" not in key for key in objects)
    if not single:
        assert runner.prepare_node_directory.call_count == len(writes)


def test_grouping_override_and_skip_result():
    sources = [source(11, "10.0.0.1"), source(12, "10.0.0.2")]
    target = {"target_id": 11, "name": "s1"}
    files = [{**f, "file_key": "k"} for f in plan_sources(sources, "/x.csv", [target], False)]
    runner = FileDistributionRunner(42)
    runner.download_to_manual_target = Mock(return_value={"success": True})
    result = runner.distribute_file_to_target(target, "manual", files, "/out", 60)
    runner.download_to_manual_target.assert_called_once_with(files[1], 11, "/out", 60, True)
    assert result["status"] == "success"
    assert result["file_results"][0]["skipped"] and result["file_results"][0]["source_target_id"] == 11


@pytest.mark.django_db
def test_authorized_and_canonical_snapshot(monkeypatch):
    from apps.job_mgmt.services.execution_service import ExecutionAuthorizationError
    from apps.job_mgmt.services.execution_service import ExecutionService as Service

    src = Target.objects.create(name="s", ip="10.0.0.1", team=[1], ssh_user="qa", ssh_password="qa-placeholder")
    dest = Target.objects.create(name="d", ip="10.0.0.2", team=[1], ssh_user="qa", ssh_password="qa-placeholder")
    other = Target.objects.create(name="private", ip="10.0.0.3", team=[9])
    monkeypatch.setattr(Service, "_dispatch_or_raise", Mock())
    monkeypatch.setattr(Service, "check_dangerous_path", Mock())
    data = {
        "name": "read",
        "file_source": "target",
        "source_target_ids": [src.id],
        "source_file_path": "/f",
        "target_source": "manual",
        "target_list": [{"target_id": dest.id, "ip": src.ip}],
        "target_path": "/out",
    }

    def create(**changes):
        return Service.create_file_distribution(data={**data, **changes}, team=[1], authorized_team_ids={1}, username="u")

    execution = create()
    assert execution.target_list[0]["ip"] == dest.ip and execution.files[0]["source_target_id"] == src.id
    assert '"group_by_source": false' in execution.params
    with pytest.raises(ExecutionAuthorizationError):
        create(source_target_ids=[src.id, other.id])
    with pytest.raises(ExecutionAuthorizationError):
        create(target_list=[{"target_id": other.id}])
    assert JobExecution.objects.count() == 1


@pytest.mark.django_db
def test_windows_write_skips_once_and_uses_per_file_path(monkeypatch):
    from apps.job_mgmt.models import WindowsAnsibleFileDispatch
    from apps.job_mgmt.services.windows_ansible_file_distribution import WindowsAnsibleFileDistributionService as Service

    sources = [Target.objects.create(name=f"s{i}", ip=f"10.0.0.{i}", team=[1], cloud_region_id=1) for i in [1, 2]]
    target = sources[0]
    target.os_type = "windows"
    target.save()
    info = {"target_id": target.id, "ip": target.ip}
    markers = plan_sources([source(s.id, s.ip) for s in sources], "/f", [info], True)
    files = [{**m, "file_key": "k"} for m in markers]
    execution = JobExecution.objects.create(job_type="file", status="running", files=files, target_list=[info], team=[1])
    monkeypatch.setattr(FileDistributionRunner.__bases__[0], "_get_ansible_node", staticmethod(lambda _: "node"))
    monkeypatch.setattr(Service, "_enqueue", Mock())
    monkeypatch.setattr(Service, "_credentials", Mock(return_value=[{}]))
    rpc = Mock()
    monkeypatch.setattr("apps.job_mgmt.services.windows_ansible_file_distribution.AnsibleExecutor", lambda _: rpc)
    Service.ensure_scheduled(execution, [(info, target)], files, "C:/out", True, sync_expected=False)
    dispatch = WindowsAnsibleFileDispatch.objects.get(execution=execution)
    assert len(dispatch.file_results) == 1 and dispatch.file_results[0]["skipped"]
    Service.advance(dispatch.id)
    assert rpc.playbook.call_args.kwargs["file_distribution"]["target_path"] == "C:/out/10.0.0.2"
