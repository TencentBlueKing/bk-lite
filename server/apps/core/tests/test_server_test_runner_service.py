"""完整门禁保留应用和内嵌工具测试，并隔离顶层模块命名空间。"""

import os
import xml.etree.ElementTree as ET

import pytest

from apps.core.testing_runner import run_suites

pytestmark = pytest.mark.integration


@pytest.fixture
def isolated_suites(tmp_path, monkeypatch):
    # 子进程生成独立报告，临时样例不应计入外层应用的覆盖率。
    for name in tuple(os.environ):
        if name.startswith("COV_CORE_") or name == "COVERAGE_FILE":
            monkeypatch.delenv(name)
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.setenv("PYTEST_PLUGINS", "pytest_metadata.plugin,pytest_html.plugin,pytest_cov.plugin")
    monkeypatch.delenv("DJANGO_SETTINGS_MODULE", raising=False)
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    tools = tmp_path / "apps/opspilot/support-files/skill_packages/ppt-master/scripts"
    (tools / "tests").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "apps/__init__.py").write_text("VALUE = 42\n")
    (tmp_path / "config.py").write_text("ORIGIN = 'server'\n")
    (tools / "config.py").write_text("ORIGIN = 'ppt'\n")
    (tmp_path / "conftest.py").write_text(
        "import config\nimport pytest\n@pytest.fixture(autouse=True)\ndef application_only():\n    assert config.ORIGIN == 'server'\n"
    )
    (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = --ignore=apps/opspilot/support-files/skill_packages/ppt-master/scripts/tests\n")
    (tmp_path / "tests/test_application.py").write_text(
        "import apps\nimport config\ndef test_origin():\n    assert config.ORIGIN == 'server' and apps.VALUE == 42\n"
    )
    (tools / "tests/test_embedded.py").write_text("import config\ndef test_origin():\n    assert config.ORIGIN == 'ppt'\n")
    return tmp_path, tools


def test_both_suites_use_their_own_config_modules(isolated_suites):
    root, _ = isolated_suites
    assert run_suites(root) == 0
    assert (root / "report.html").is_file()
    assert (root / "coverage_html/index.html").is_file()
    for suite in ("server", "ppt-skill"):
        report = ET.parse(root / "test-results" / f"{suite}.xml").getroot().find("testsuite")
        assert report.get("tests") == "1"
        assert report.get("skipped") == "0"


@pytest.mark.parametrize("suite", ["application", "embedded"])
def test_failure_in_either_suite_fails_the_gate(isolated_suites, suite):
    root, tools = isolated_suites
    test = root / "tests/test_application.py" if suite == "application" else tools / "tests/test_embedded.py"
    test.write_text("def test_failure():\n    assert False, 'gate must fail'\n")
    assert run_suites(root) != 0
    for name, file in (("application", "server.xml"), ("embedded", "ppt-skill.xml")):
        result = ET.parse(root / "test-results" / file).getroot().find("testsuite")
        assert result.get("tests") == "1"
        assert result.get("failures") == ("1" if name == suite else "0")
        assert result.get("errors") == result.get("skipped") == "0"
