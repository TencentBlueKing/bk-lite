"""Verify fusion-collector image derives /opt/fusion-collectors/VERSION safely from misc/VERSION."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


FUSION_COLLECTOR_DIR = Path(__file__).resolve().parents[1]
DOCKERFILE = FUSION_COLLECTOR_DIR / "agent" / "Dockerfile"
MISC_VERSION = FUSION_COLLECTOR_DIR / "misc" / "VERSION"
EXPECTED_DERIVE_SNIPPET = (
    'set -eu && . /opt/fusion-collectors/misc/VERSION && '
    'test -n "${LINUX_SIDECAR_VERSION}" && '
    'printf \'%s\\n\' "${LINUX_SIDECAR_VERSION}" > /opt/fusion-collectors/VERSION'
)


def _extract_derive_layer(dockerfile_text: str) -> str:
    joined = dockerfile_text.replace("\\\n", " ")
    for line in joined.splitlines():
        if "/opt/fusion-collectors/VERSION" in line and line.lstrip().startswith("RUN "):
            return re.sub(r"\s+", " ", line.lstrip()[4:].strip())
    raise AssertionError("Dockerfile 缺少从 misc/VERSION 派生 /opt/fusion-collectors/VERSION 的 RUN 层")


class FusionCollectorVersionFileTest(unittest.TestCase):
    def test_misc_version_uses_lf_and_defines_linux_sidecar_version(self):
        raw = MISC_VERSION.read_bytes()
        self.assertNotIn(b"\r", raw, "misc/VERSION 必须保持 LF 行尾")
        text = raw.decode("utf-8")
        self.assertRegex(text, r'(?m)^LINUX_SIDECAR_VERSION="[^"]+"$')

    def test_dockerfile_derives_version_after_adding_misc_with_nonempty_check(self):
        content = DOCKERFILE.read_text(encoding="utf-8")
        self.assertLess(
            content.index("ADD ./misc misc"),
            content.index("/opt/fusion-collectors/VERSION"),
        )
        layer = _extract_derive_layer(content)
        self.assertEqual(layer, EXPECTED_DERIVE_SNIPPET)

    def test_derive_command_outputs_plain_version_and_rejects_empty_value(self):
        content = DOCKERFILE.read_text(encoding="utf-8")
        layer = _extract_derive_layer(content)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src = tmp_path / "misc_VERSION"
            dst = tmp_path / "VERSION"
            cmd = (
                layer.replace("/opt/fusion-collectors/misc/VERSION", str(src))
                .replace("/opt/fusion-collectors/VERSION", str(dst))
            )

            # 正向：真实仓库 misc/VERSION 应导出纯版本号 + 单个换行符
            src.write_bytes(MISC_VERSION.read_bytes())
            res_ok = subprocess.run(["/bin/sh", "-c", cmd], capture_output=True, text=True, timeout=5)
            self.assertEqual(res_ok.returncode, 0, res_ok.stderr)
            self.assertRegex(dst.read_text(encoding="utf-8"), r"^[0-9]+\.[0-9]+\.[0-9]+\n$")

            # 反向：空版本号必须返回非零，禁止生成空 VERSION
            dst.unlink()
            src.write_text('LINUX_SIDECAR_VERSION=""\n', encoding="utf-8")
            res_empty = subprocess.run(["/bin/sh", "-c", cmd], capture_output=True, text=True, timeout=5)
            self.assertNotEqual(res_empty.returncode, 0)
            self.assertFalse(dst.exists())

            # 反向：缺少变量定义必须返回非零（set -u）
            src.write_text('WINDOWS_SIDECAR_VERSION="1.0.1"\n', encoding="utf-8")
            res_missing = subprocess.run(["/bin/sh", "-c", cmd], capture_output=True, text=True, timeout=5)
            self.assertNotEqual(res_missing.returncode, 0)
            self.assertFalse(dst.exists())


if __name__ == "__main__":
    unittest.main()
