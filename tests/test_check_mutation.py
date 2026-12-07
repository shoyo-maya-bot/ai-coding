"""scripts/check_mutation.py（D12）のテスト."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_mutation  # noqa: E402

CLS = "com.example.app.order.OrderImportService"


def mutation(status: str, method: str = "parse", desc: str = "changed conditional boundary", line: int = 10) -> str:
    return (
        f'<mutation detected="{str(status == "KILLED").lower()}" status="{status}">'
        f"<sourceFile>OrderImportService.java</sourceFile><mutatedClass>{CLS}</mutatedClass>"
        f"<mutatedMethod>{method}</mutatedMethod><lineNumber>{line}</lineNumber>"
        "<mutator>org.pitest.mutationtest.engine.gregor.mutators.ConditionalsBoundaryMutator</mutator>"
        f"<description>{desc}</description></mutation>"
    )


def entry(i: int, method: str = "parse", count: int | str | None = None, category: str = "test-gap") -> str:
    lines = [
        f"  - id: P{i:02d}",
        f"    class: {CLS}",
        f"    method: {method}",
        "    mutator: ConditionalsBoundaryMutator",
        "    description: changed conditional boundary",
        f"    category: {category}",
        "    reason: 境界値のテストが無い",
    ]
    if count is not None:
        lines.append(f"    count: {count}")
    return "\n".join(lines)


class CheckMutationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.report = self.tmp / "mutations.xml"
        self.triage = self.tmp / "triage.yaml"

    def write(self, mutations: list[str], entries: list[str]) -> None:
        self.report.write_text("<mutations>" + "".join(mutations) + "</mutations>", encoding="utf-8")
        self.triage.write_text("entries:\n" + "\n".join(entries) + "\n", encoding="utf-8")

    def run_check(self):
        return check_mutation.check(self.report, self.triage)

    def test_all_killed_passes(self):
        self.write([mutation("KILLED")], [])
        errors, warnings, table = self.run_check()
        self.assertEqual((errors, warnings), ([], []))
        self.assertIn("| 検出 | 1 |", table)

    def test_unlisted_survivor_fails(self):
        self.write([mutation("KILLED"), mutation("SURVIVED", line=42)], [])
        errors, _, _ = self.run_check()
        self.assertEqual(len(errors), 1)
        self.assertIn("仕分けの一覧に無い見逃し", errors[0])
        self.assertIn("42 行目", errors[0])

    def test_no_coverage_also_needs_triage(self):
        self.write([mutation("KILLED"), mutation("NO_COVERAGE")], [])
        errors, _, table = self.run_check()
        self.assertEqual(len(errors), 1)
        self.assertIn("| 未実行 | 1 |", table)

    def test_listed_survivor_passes_regardless_of_line(self):
        # 行番号は修正でずれるので照合に使わない
        self.write([mutation("KILLED"), mutation("SURVIVED", line=99)], [entry(1)])
        errors, warnings, table = self.run_check()
        self.assertEqual((errors, warnings), ([], []))
        self.assertIn("| （うち仕分け済みの見逃し・未実行） | 1 |", table)

    def test_count_matches_multiset(self):
        two = [mutation("KILLED"), mutation("SURVIVED", line=1), mutation("SURVIVED", line=2)]
        self.write(two, [entry(1)])
        errors, _, _ = self.run_check()
        self.assertTrue(any("（1 件）" in e and "1・2 行目" in e for e in errors), errors)
        self.write(two, [entry(1, count=2)])
        self.assertEqual(self.run_check()[0], [])

    def test_stale_entry_warns(self):
        self.write([mutation("KILLED")], [entry(1)])
        errors, warnings, _ = self.run_check()
        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("もう出ていない見逃し", warnings[0])

    def test_run_error_and_unfinished_fail(self):
        # テストの実行環境が壊れて全件が RUN_ERROR になっても、黙って通さない
        for status in ("RUN_ERROR", "NOT_STARTED", "STARTED", "SOMETHING_NEW"):
            with self.subTest(status=status):
                self.write([mutation("KILLED"), mutation(status)], [])
                errors, _, table = self.run_check()
                self.assertTrue(any("判定不能が 1 件" in e for e in errors), errors)
                self.assertIn("| 検出 | 1 |", table)

    def test_non_viable_is_counted_but_does_not_fail(self):
        self.write([mutation("KILLED"), mutation("NON_VIABLE")], [])
        errors, _, table = self.run_check()
        self.assertEqual(errors, [])
        self.assertIn("| 対象外 | 1 |", table)

    def test_nothing_detected_fails(self):
        self.write([mutation("NON_VIABLE")], [])
        errors, _, _ = self.run_check()
        self.assertTrue(any("1 件もありません" in e for e in errors), errors)

    def test_line_numbers_come_from_open_mutations_only(self):
        self.write([mutation("SURVIVED", line=5), mutation("KILLED", line=9)], [])
        errors, _, _ = self.run_check()
        self.assertTrue(any("5 行目" in e for e in errors), errors)

    def test_missing_report_fails(self):
        self.triage.write_text("entries: []\n", encoding="utf-8")
        errors, _, _ = self.run_check()
        self.assertIn("PIT の結果がありません", errors[0])

    def test_empty_report_fails(self):
        self.write([], [])
        errors, _, _ = self.run_check()
        self.assertIn("1 件もありません", errors[0])

    def test_invalid_entries(self):
        self.write([mutation("KILLED")], [entry(1, category="ok"), entry(1, method="other"), entry(2, count=0)])
        errors, _, _ = self.run_check()
        self.assertTrue(any("category は" in e for e in errors), errors)
        self.assertTrue(any("count は 1 以上" in e for e in errors), errors)
        self.write([mutation("KILLED")], [entry(1), entry(1, method="other")])
        self.assertTrue(any("id が重複" in e for e in self.run_check()[0]))

    def test_malformed_yaml_structure(self):
        self.write([mutation("KILLED")], [])
        for text in ("- a\n- b\n", "entries:\n  a: 1\n", "entries:\n  - just-a-string\n", "entries: [\n"):
            with self.subTest(text=text):
                self.triage.write_text(text, encoding="utf-8")
                self.assertTrue(self.run_check()[0])

    def test_bool_count_is_rejected(self):
        self.write([mutation("KILLED")], [entry(1, count="true")])
        self.assertTrue(any("count は 1 以上" in e for e in self.run_check()[0]))

    def test_missing_field(self):
        self.write(
            [mutation("KILLED"), mutation("SURVIVED")], [entry(1).replace("    reason: 境界値のテストが無い", "")]
        )
        errors, _, _ = self.run_check()
        self.assertTrue(any("reason がありません" in e for e in errors), errors)
        self.assertTrue(any("仕分けの一覧に無い見逃し" in e for e in errors), errors)

    def test_main_exit_codes(self):
        self.write([mutation("KILLED"), mutation("SURVIVED")], [])
        self.assertEqual(check_mutation.main(["--report", str(self.report), "--triage", str(self.triage)]), 1)
        self.write([mutation("KILLED"), mutation("SURVIVED")], [entry(1)])
        self.assertEqual(check_mutation.main(["--report", str(self.report), "--triage", str(self.triage)]), 0)


class ChangedClassesTest(unittest.TestCase):
    def test_changed_since_merge_base_including_untracked(self):
        tmp = Path(tempfile.mkdtemp())

        def git(*args):
            subprocess.run(["git", *args], cwd=tmp, check=True, capture_output=True)

        git("init", "-q")
        git("config", "user.email", "t@example.com")
        git("config", "user.name", "t")
        src = tmp / check_mutation.MAIN_SRC / "com/example/app/order"
        src.mkdir(parents=True)
        (src / "A.java").write_text("class A {}", encoding="utf-8")
        (src / "B.java").write_text("class B {}", encoding="utf-8")
        git("add", ".")
        git("commit", "-qm", "base")
        git("branch", "-M", "main")
        git("checkout", "-qb", "work")
        (src / "A.java").write_text("class A { int x; }", encoding="utf-8")  # コミットした変更
        git("commit", "-qam", "a")
        git("checkout", "-q", "main")
        (src / "E.java").write_text("class E {}", encoding="utf-8")  # main だけで進んだ変更（含めない）
        git("add", ".")
        git("commit", "-qm", "e")
        git("checkout", "-q", "work")
        (src / "C.java").write_text("class C {}", encoding="utf-8")  # git add 済み
        git("add", str(src / "C.java"))
        (src / "D.java").write_text("class D {}", encoding="utf-8")  # git add 前
        (src / "package-info.java").write_text("package com.example.app.order;", encoding="utf-8")
        (src / "README.md").write_text("x", encoding="utf-8")
        (src / "B.java").unlink()  # 消したクラスは流せない
        self.assertEqual(
            check_mutation.changed_classes("main", tmp),
            ["com.example.app.order.A*", "com.example.app.order.C*", "com.example.app.order.D*"],
        )


class RepositoryTriageTest(unittest.TestCase):
    def test_repository_triage_is_well_formed(self):
        _, errors = check_mutation.load_triage(ROOT / check_mutation.TRIAGE)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
