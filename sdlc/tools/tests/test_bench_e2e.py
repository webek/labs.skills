"""The end-to-end harness benchmark (benchmark/e2e.py): its selftest, which calls no model and no harness."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
E2E = ROOT / "benchmark" / "e2e.py"


class E2ESelftest(unittest.TestCase):
    def test_selftest_passes(self) -> None:
        spec = importlib.util.spec_from_file_location("e2e_under_test", E2E)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = module.main(["selftest"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertNotIn("FAIL", out.getvalue())


if __name__ == "__main__":
    unittest.main()
