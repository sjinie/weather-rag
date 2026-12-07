import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import eval_rag


class ReportTest(unittest.TestCase):
    def test_report_handles_subset_without_external_queries_and_empty_run(self):
        run = json.loads((eval_rag.EVAL_DIR / "runs" / "after.json").read_text(encoding="utf-8"))
        subsets = {"today": [r for r in run["records"] if r["id"].startswith("today")], "empty": []}
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "runs").mkdir()
            shutil.copy(eval_rag.EVAL_DIR / "questions.json", tmp)
            for label, records in subsets.items():
                (Path(tmp) / "runs" / f"{label}.json").write_text(json.dumps({**run, "records": records}), encoding="utf-8")
            with patch.object(eval_rag, "EVAL_DIR", Path(tmp)), contextlib.redirect_stdout(out):
                eval_rag.report(["today", "empty"])
        self.assertIn("| 처리 시간 · 외부 문서 질문 | - | - |", out.getvalue())
        self.assertIn("today (", out.getvalue())


if __name__ == "__main__":
    unittest.main()
