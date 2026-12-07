"""D12 反証（ミューテーションテスト）の判定.

PIT の結果（mutations.xml）を読み、テストが見逃した書き換え（SURVIVED）と、どのテストも通らなかった書き換え
（NO_COVERAGE）が、すべて仕分けの一覧（traceability/mutation-triage.yaml）に載っているかを確かめます。
載っていないものが 1 件でもあれば失敗します（見逃しを黙って残さないため）。

PIT 自身は RUN_ERROR・NON_VIABLE も「検出」に数えますが、テストが誤りを見つけたわけではないので、ここでは
検出に数えません。RUN_ERROR（テストを流せなかった）・NOT_STARTED・STARTED（終わっていない）と未知のステータスは
「判定不能」として失敗にします（テストの実行環境が壊れて全件が判定不能でも、黙って通さないため）。
NON_VIABLE（書き換えたクラスを JVM が読み込めない）は、テストの強さと関係ないので「対象外」として数えるだけです。
検出が 1 件も無いときも失敗にします。

前回と今回の比較で行番号は使いません（修正でずれるため）。クラス・メソッド・書き換えの種類・説明が同じものを
「同じ見逃し」とみなし、同じものが 2 つあるときは個数で対応付けます。

使い方:
  python scripts/check_mutation.py                          # 判定（verify-gates の mutation ゲート）
  python scripts/check_mutation.py --changed-since origin/main   # 変わったクラスを -PpitTargets 用に出す
"""

from __future__ import annotations

import argparse
import subprocess  # nosec B404 — git を引数のリストで呼ぶだけ（シェルを通さない）
import sys
import xml.etree.ElementTree as ET  # nosec B405  # 手元の PIT が書いた mutations.xml だけを読む
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
REPORT = Path("template/build/reports/pitest/mutations.xml")
TRIAGE = Path("traceability/mutation-triage.yaml")
MAIN_SRC = "template/src/main/java/"

# PIT のステータス → この仕組みでの判定
VERDICT = {
    "KILLED": "検出",
    "TIMED_OUT": "検出",
    "MEMORY_ERROR": "検出",
    "SURVIVED": "見逃し",
    "NO_COVERAGE": "未実行",
    "RUN_ERROR": "判定不能",
    "NOT_STARTED": "判定不能",
    "STARTED": "判定不能",
    "NON_VIABLE": "対象外",
}
OPEN = ("見逃し", "未実行")
UNKNOWN = "判定不能"  # VERDICT に無いステータスもここ

# 仕分け → 直す担当（guidelines/quality-gates.md の「反証」）
CATEGORIES = {
    "test-gap": "tester",  # どのテストも通らない・境界値などのテストが無い → テストを足す
    "weak-test": "tester",  # 通ってはいるが結果を確かめていない → アサーションを強くする
    "unused-code": "coder",  # 消しても結果が変わらないコード → 実装を消す
    "equivalent": "none",  # どんなテストでも見分けられない（等価） → 理由を書いて直さない
    "out-of-scope": "none",  # 単体テストの対象外（main・DB でしか使わないもの） → 理由を書いて直さない
}


@dataclass(frozen=True)
class Key:
    cls: str
    method: str
    mutator: str
    description: str

    def label(self) -> str:
        return f"{self.cls.rsplit('.', 1)[-1]}#{self.method} {self.mutator}「{self.description}」"


@dataclass
class Mutation:
    verdict: str
    key: Key
    line: str


def load_report(path: Path) -> list[Mutation]:
    rows = []
    root = ET.parse(path).getroot()  # nosec B314  # 手元の PIT が書いた結果だけ。外部 DTD は読みに行かない
    for m in root.iter("mutation"):
        key = Key(
            m.findtext("mutatedClass", ""),
            m.findtext("mutatedMethod", ""),
            m.findtext("mutator", "").rsplit(".", 1)[-1],
            m.findtext("description", ""),
        )
        rows.append(Mutation(VERDICT.get(m.get("status", ""), UNKNOWN), key, m.findtext("lineNumber", "")))
    return rows


def load_triage(path: Path) -> tuple[Counter, list[str]]:
    """仕分けの一覧を読み、キーごとの件数と、書き方の誤りを返す."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        return Counter(), [f"{path.as_posix()} を YAML として読めません: {e}"]
    if not isinstance(data, dict) or not isinstance(data.get("entries") or [], list):
        return Counter(), [f"{path.as_posix()} は「entries:」の下に一覧を書きます"]
    entries = data.get("entries") or []
    keys: Counter = Counter()
    errors: list[str] = []
    seen_ids: set[str] = set()
    for i, e in enumerate(entries, 1):
        if not isinstance(e, dict):
            errors.append(f"{path.as_posix()} の {i} 件目: id・class などのキーを持つ項目にします")
            continue
        where = f"{path.as_posix()} の {i} 件目（{e.get('id', 'id なし')}）"
        missing = [k for k in ("id", "class", "method", "mutator", "description", "category", "reason") if not e.get(k)]
        if missing:
            errors.append(f"{where}: {', '.join(missing)} がありません")
            continue
        if e["id"] in seen_ids:
            errors.append(f"{where}: id が重複しています")
        seen_ids.add(e["id"])
        if e["category"] not in CATEGORIES:
            errors.append(f"{where}: category は {' / '.join(CATEGORIES)} のどれかにします（{e['category']}）")
            continue
        count = e.get("count", 1)
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            errors.append(f"{where}: count は 1 以上の整数にします")
            continue
        keys[Key(*(str(e[k]) for k in ("class", "method", "mutator", "description")))] += count
    return keys, errors


def check(report: Path, triage: Path) -> tuple[list[str], list[str], str]:
    """誤り・警告・結果の表（Markdown）を返す."""
    if not report.is_file():
        return [f"PIT の結果がありません: {report.as_posix()}（pitest タスクが失敗したか、実行されていません）"], [], ""
    rows = load_report(report)
    if not rows:
        return (
            [f"PIT の結果に書き換えが 1 件もありません: {report.as_posix()}（対象のクラスを絞りすぎていないか）"],
            [],
            "",
        )
    listed, errors = load_triage(triage) if triage.is_file() else (Counter(), [f"仕分けの一覧がありません: {triage}"])
    found = Counter(r.key for r in rows if r.verdict in OPEN)
    unlisted = found - listed
    stale = listed - found
    lines: dict[Key, list[str]] = {}
    for r in rows:
        if r.verdict in OPEN:
            lines.setdefault(r.key, []).append(r.line)

    for key, n in sorted(unlisted.items(), key=lambda kv: kv[0].label()):
        errors.append(
            f"仕分けの一覧に無い見逃し（{n} 件）: {key.label()}（{'・'.join(lines.get(key, ['?']))} 行目）"
            f" → テストを足すか、{triage.as_posix()} に仕分けて理由を書く"
        )
    warnings = [
        f"もう出ていない見逃し（{n} 件）: {key.label()} → 直ったなら {triage.as_posix()} から消す"
        for key, n in sorted(stale.items(), key=lambda kv: kv[0].label())
    ]

    counts = Counter(r.verdict for r in rows)
    if counts.get(UNKNOWN):
        errors.append(
            f"判定不能が {counts[UNKNOWN]} 件あります（テストを流せなかった・終わっていない）。"
            "PIT のログで原因を確かめる（テストの実行環境の問題なら直す）"
        )
    if not counts.get("検出"):
        errors.append("テストが見つけた書き換えが 1 件もありません（テストが動いていない恐れ）")
    table = ["| 判定 | 件数 |", "|---|---|"]
    table += [f"| {v} | {counts.get(v, 0)} |" for v in ("検出", "見逃し", "未実行", "判定不能", "対象外")]
    table.append(f"| （うち仕分け済みの見逃し・未実行） | {sum((found & listed).values())} |")
    return errors, warnings, "\n".join(table)


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout  # nosec B603 B607


def changed_classes(ref: str, root: Path) -> list[str]:
    """ref から分かれたあとに変えた本体の Java ファイルを、PIT の targetClasses の形にする.

    コミット前・git add 前の変更も含める。

    ref との分かれ目（merge-base）と作業ツリーを比べるので、ref 側だけで進んだ変更は含めない。
    内部クラス（Foo$Bar）も対象にするため、末尾に * を付ける（Foo* は FooBar にも当たるが、多く流すだけで減らさない）。
    """
    base = _git(root, "merge-base", ref, "HEAD").strip()
    changed = _git(root, "diff", "--name-only", "--diff-filter=AMR", base, "--", MAIN_SRC).splitlines()
    changed += _git(root, "ls-files", "--others", "--exclude-standard", "--", MAIN_SRC).splitlines()
    names = set()
    for line in changed:
        if line.startswith(MAIN_SRC) and line.endswith(".java"):
            name = line[len(MAIN_SRC) : -len(".java")].replace("/", ".")
            if name.rsplit(".", 1)[-1] not in ("package-info", "module-info"):
                names.add(name + "*")
    return sorted(names)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--report", type=Path, default=None, help=f"既定: {REPORT}")
    ap.add_argument("--triage", type=Path, default=None, help=f"既定: {TRIAGE}")
    ap.add_argument("--changed-since", metavar="REF", help="判定はせず、REF から変わったクラスを , 区切りで出す")
    args = ap.parse_args(argv)

    if args.changed_since:
        names = changed_classes(args.changed_since, args.root)
        if not names:
            print(f"{args.changed_since} から変えた本体のクラスはありません", file=sys.stderr)
        print(",".join(names))
        return 0

    report = args.report or args.root / REPORT
    triage = args.triage or args.root / TRIAGE
    errors, warnings, table = check(report, triage)
    if table:
        print(table)
    for w in warnings:
        print(f"警告: {w}")
    for e in errors:
        print(f"エラー: {e}", file=sys.stderr)
    if errors:
        print("D12: 見逃し・未実行は、テストを足すか仕分けの一覧に理由を書いてください（チェックを甘くして通さない）。")
        return 1
    print("D12: 見逃し・未実行はすべて仕分け済みです。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
