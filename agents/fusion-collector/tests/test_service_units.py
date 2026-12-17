"""Verify Linux systemd service templates keep collector-sidecar logs out of syslog/messages."""
import configparser
from pathlib import Path
import unittest


LINUX_MISC_DIR = Path(__file__).resolve().parents[1] / "misc" / "linux"


class SidecarServiceUnitTest(unittest.TestCase):
    def _load_unit(self, filename: str) -> configparser.ConfigParser:
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read(LINUX_MISC_DIR / filename, encoding="utf-8")
        return parser

    def test_service_units_disable_journal_stdout_and_stderr(self):
        for filename in ("bk-sidecar.service", "sidecar.service"):
            with self.subTest(unit=filename):
                unit = self._load_unit(filename)
                self.assertEqual(unit.get("Service", "StandardOutput"), "null")
                self.assertEqual(unit.get("Service", "StandardError"), "null")

    def test_legacy_and_current_service_units_stay_in_sync(self):
        current = (LINUX_MISC_DIR / "bk-sidecar.service").read_text(encoding="utf-8")
        legacy = (LINUX_MISC_DIR / "sidecar.service").read_text(encoding="utf-8")
        self.assertEqual(current, legacy)


if __name__ == "__main__":
    unittest.main()
