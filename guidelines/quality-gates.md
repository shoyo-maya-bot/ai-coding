# 品質ゲート

## 決定論ゲート（機械判定。CI とローカルで同じものを同じ順に回す）

`scripts/verify-gates.sh`（Windows は `scripts\verify-gates.ps1`）で全部、`./template/gradlew -p template qualityGate` で Java の分だけ実行できます。
CI（`.github/workflows/ci.yml`）も同じスクリプトを呼ぶので、手元と CI で実行する中身と順番は同じです（Linux と Windows の両方で回します）。

| 順 | ゲート | 実行するもの |
|---|---|---|
| 1 | D1〜D5・D9 | `template/gradlew -p template --continue qualityGate` |
| 2 | D12 | `template/gradlew -p template --init-script ../scripts/pitest.gradle pitest` のあと `scripts/check_mutation.py` |
| 3 | ツールのテスト | `pytest tools/spec-trace/tests tools/test-scaffold/tests tests` |
| 4 | lint | `ruff check` と `ruff format --check`（tools・scripts・tests） |
| 5 | D6〜D8・D10 | `spec-trace check traceability/specs --enforce-drift --require <状態> --test-results template/build/test-results/test` |
| 6 | D11 | `scripts/verify_authority.py` |
| 7 | docs | `scripts/check_docs.py` |
| 8 | template のずれ | `scripts/check_template_drift.py`（写し元を取得するのでネットワークが要る） |

`<状態>` は、既定（PR と同じ）が `implemented`、`--final`（Windows は `-Final`。main と同じ）が `proven` です。

| ID | ゲート | 合格基準 | 実体 |
|---|---|---|---|
| D1 | コンパイル | エラー 0（Java 17 向け） | `compileJava` |
| D2 | コーディング規約 | Checkstyle の違反 0 | `checkstyleMain` / `checkstyleTest` |
| D3 | 単体テスト | 全件成功 | `test` |
| D4 | 分岐網羅 | Service・Job の分岐網羅率が閾値以上（下限 80%。目標 100% に向けて引き上げる。下限より下げる指定は失敗し、D11 も検出） | `jacocoTestCoverageVerification`（上げるとき `-PbranchCoverageMinimum=1.0`） |
| D5 | バグパターン | SpotBugs の指摘 0（除外は理由付きでレビュー） | `spotbugsMain` |
| D6 | 実装の実在 | implemented 以上の要件の実装箇所が実在 | `spec-trace check`（`trace.implements_*`） |
| D7 | テストの実在と検証 | proven の要件のテストが実在し、アサーション 1 件以上。さらに、そのテストが実行されて成功している（JUnit の結果 XML と照合） | `spec-trace check --test-results`（`trace.proof_*`） |
| D8 | 設計書ドリフト | 承認時の設計書ハッシュと一致。完了時（`--final` = `--require proven`）はハッシュの記録（pin）も必須 | `spec-trace check --enforce-drift`（`trace.spec_drift`・`trace.source_unpinned`） |
| D9 | SQL の安全性 | Mapper XML と Mapper インターフェースの `@Select`・`@Insert`・`@Update`・`@Delete` に `${}` が無い（`@SelectProvider` など Java で組み立てる SQL はレビューで確かめる） | `verifyMapperSql` |
| D10 | 結合シナリオ | 対応表のシナリオが実在し、`@ignore` でなく、`Then` / `match` がある（**実行はしない**。下の注） | `spec-trace check`（シナリオ） |
| D11 | ルールの裏付け | 全ゲートに根拠ルールがあり、機械で確かめるルールにゲートがある。`build.gradle` でゲートが弱められていない（`qualityGate` の `dependsOn` からの除外・`ignoreFailures`・`failOnViolation`・`maxWarnings`・ゲートのタスクの `enabled` をリテラルの `false`・`true`・`0`・`true` 以外にする（`= true` のほか `!false`・`true || x`・変数・`Integer.MAX_VALUE` などの式も。`.set(…)`・`(…)` の書き方も）・ゲートのタスクの `onlyIf { … }`、`test` タスクでのテストの除外・絞り込み（karate 以外の `excludeTags` など）、D4 の下限の引き下げ・対象（`coverageTargets`）の縮小・除外）、D4 の閾値を外から下げていない、verify-gates・ワークフローでゲートを `-x` で外していない、spec-trace（D6〜D8・D10）を弱めていない（`--min-asserts` を 1 未満・変数にする、verify-gates の `spec_trace check` から `--enforce-drift`・`--require`・`--test-results` を外す）。D2・D5 の設定ファイル（`checkstyle.xml`・SpotBugs の `exclude.xml`）が基準（`traceability/gate-config-baseline.yaml`）より弱くない（モジュールの削除・設定の変更・抑止のフィルタ・`severity` の `ignore` / `info`・除外の追加・`build.gradle` での設定ファイルの差し替え）。D12 の初期化スクリプト（`scripts/pitest.gradle`）が基準（`traceability/gate-config-baseline.yaml`）と同じ（対象・書き換えの種類・時間切れなどを変えていない）、verify-gates・ワークフロー・`gradle.properties`・環境変数で `pitTargets`・`pitHistory` を渡していない | `scripts/verify_authority.py` |
| D12 | 反証（ミューテーションテスト） | PIT がコードを書き換えてもテストが落ちなかったもの（見逃し）と、どのテストも通らなかったもの（未実行）が、すべて仕分けの一覧（`traceability/mutation-triage.yaml`）に理由付きで載っている（下の「反証（ミューテーションテスト）」） | `scripts/check_mutation.py`（PIT は `scripts/pitest.gradle`） |

D2・D5 の設定を強める変更（Checkstyle のモジュールを足す・SpotBugs の除外を減らす）は基準を直さずに通ります。
Checkstyle の設定値を変える・SpotBugs の除外を足すときは、理由を書いてレビューで承認を得てから、
`python scripts/verify_authority.py --write-baseline` で基準を同じ PR で更新します（基準の差分がレビューの対象になります）。

D10 の Karate シナリオは、起動中のアプリと DB が要るので、この CI では実行しません（`spec-trace` は `trace.proof_result_unchecked` の警告で知らせます）。
そのため、シナリオ**だけ**で裏付けている要件は `--test-results` で未証明（`trace.proof_unverified`）になります。単体テストも proofs に書いてください
（Karate の JUnit XML を `--test-results` に渡せば、シナリオの結果も照合します）。
実際に API を呼んで通ることは、dev-environment の CI（e2e ジョブ）と、RP3 のレビューで手元の `karateTest` の結果を見て確かめます。

CI でマージ前に必須とするのは D1〜D12 全部です。要件の状態は、PR では `--require implemented`（途中段階でも全要件が実装済み）、
main への push では `--require proven`（全要件がテスト済み）を求めます。完了時（PR 前）は手元でも `--final`（`--require proven`）で確かめます。

### 反証（ミューテーションテスト）

D3・D4 は「テストが通った」「分岐を通った」までしか見ません。結果を確かめていないテストでも通ります。
D12 では PIT（[pitest.org](https://pitest.org/)）が本体のコードを 1 か所ずつ書き換え（`<` を `<=` に、条件を反転、戻り値を空に など）、
そのたびにテストを流して、テストが落ちるか（書き換えを見つけられるか）を確かめます。

| PIT の結果 | この仕組みでの判定 |
|---|---|
| `KILLED`・`TIMED_OUT`・`MEMORY_ERROR` | 検出（テストが書き換えを見つけた） |
| `SURVIVED` | 見逃し（書き換えてもテストが全部通った） |
| `NO_COVERAGE` | 未実行（書き換えた行を通るテストが無い） |
| `RUN_ERROR`・`NOT_STARTED`・`STARTED`・そのほか | 判定不能（テストを流せなかった・終わっていない）。1 件でもあれば失敗（PIT は `RUN_ERROR` を「検出」に数えるが、テストが見つけたわけではない） |
| `NON_VIABLE` | 対象外（書き換えたクラスを JVM が読み込めない。テストの強さと関係ないので数えるだけ） |

- 合格の基準は「見逃し・未実行が、すべて仕分けの一覧に載っている」「判定不能が 0 件」「検出が 1 件以上」。割合（スコア）の閾値は置かない
  （割合は、見逃しを黙って残したまま上げられる。1 件ずつ理由を書かせる）
- 一覧（[traceability/mutation-triage.yaml](../traceability/mutation-triage.yaml)）の `category` と担当:

  | category | 意味 | 担当 |
  |---|---|---|
  | `test-gap` | 境界値などのテストが無い | tester がテストを足す |
  | `weak-test` | 通ってはいるが結果を確かめていない | tester がアサーションを強くする |
  | `unused-code` | 消しても結果が変わらないコード | coder が消す |
  | `equivalent` | どんなテストでも見分けられない（等価な書き換え） | 直さない。理由を書く |
  | `out-of-scope` | 単体テストの対象外（`main`・DB の結果を詰めるだけのクラスなど） | 直さない。理由を書く |

- `test-gap`・`weak-test`・`unused-code` は直すまでの課題として載せる。直したら一覧から消す（消し忘れは `check_mutation.py` が警告する）。
  このリポジトリの `template/` は写し元（dev-environment）と揃えるので、テストを足すのは写し元で行い、取り込んだら消す
- 一覧に足す・`equivalent` / `out-of-scope` にするのは、レビューで理由を確かめる（見逃しを通すために理由をこじつけない。
  [workflow.md](workflow.md#禁止事項ゲートのこじ開け) の禁止事項と同じ扱い）
- 前回と今回の対応付けに行番号は使わない（修正でずれる）。クラス・メソッド・書き換えの種類・説明が同じものを同じ見逃しとみなす
- ログの呼び出し（slf4j など）は PIT の既定で書き換えの対象外。`template/build.gradle` は写し元と揃えるので変えず、PIT は初期化スクリプト
  （`scripts/pitest.gradle`）で付ける。JUnit 6 では、プラグインが足す `junit-platform-launcher`（1.x）と合わないので `addJUnitPlatformLauncher = false` にしている
- verify-gates・CI は毎回全部のクラスを流す（このリポジトリで 30〜40 秒ほど）
- 手元で早く確かめるときは、次の 2 つが使える。どちらも手元だけで、verify-gates・CI では使わない（D11 が検出する）
  - `-PpitTargets=…`: 変えたクラスだけに絞る。`python scripts/check_mutation.py --changed-since origin/main` が
    `origin/main` から分かれたあとに変えたクラス（コミット前・`git add` 前を含む）を `,` 区切りで出す
  - `-PpitHistory`: 前回の結果（`template/build/pit-history/`）を使い回し、変わっていないと判断したクラスは流し直さない。
    PIT の試験的な機能で、ほかのクラスの変更の影響を見落として古い結果を使うことがあるので、最後は全部流して確かめる
  - 例: `template/gradlew -p template --init-script ../scripts/pitest.gradle pitest -PpitHistory -PpitTargets=$(python scripts/check_mutation.py --changed-since origin/main)`
    （絞ったときの結果は一部のクラスだけなので、`check_mutation.py` は一覧のほかのクラスを「もう出ていない」と警告する）
- `scripts/pitest.gradle` を変える（対象・書き換えの種類・時間切れなど）ときは、レビューで承認してから
  `python scripts/verify_authority.py --write-baseline` で基準を同じ PR で更新する（D11 が基準との違いを検出する）

### 設計書の承認ハッシュ（pin）の変更には承認のラベル（spec-pin）

`source_sha256`（pin）は、人が設計書を承認したときの記録です（[workflow.md](workflow.md) の「人だけが行うこと」）。
pin を書き換えれば D8（`trace.spec_drift`）は通ってしまうので、PR で `traceability/specs` の pin が変わった・増えた・消えたとき（pin の無い対応表を新しく足したときも）は、
PR に **`spec-pin-approved` ラベル** が付いていないと CI の [spec-pin](../.github/workflows/spec-pin.yml)（`scripts/check_spec_pin.py`）が失敗します。

- ラベルは、設計書を承認した人（RP1 のレビュアー）が差分を確かめてから付ける。エージェントは付けない
- pin の無い対応表は、途中段階（PR の `--require implemented`）では `trace.source_unpinned` の警告ですが、完了時（`--final`）と main では error です
- ラベルは PR のイベントから読む（API を呼ばないので権限は `contents: read` だけ）。ラベルを付け外しすると spec-pin が走り直す
- 必須のチェックにするか（ブランチの保護・ルールセット）は、リポジトリの管理者が決める（このリポジトリの設定は変えていない）
- 手元で試す: `python scripts/check_spec_pin.py --base origin/main --labels ""`（変わっていれば終了コード 1）

### 設計書を別リポジトリに置くとき（D8）

D8 は設計書の実物が無いと判定できません。CI では設計書リポジトリも checkout し、ローカルと同じ「隣同士」の配置にします。
例: [samples/ci/design-docs-drift.yml](../samples/ci/design-docs-drift.yml)

- このリポジトリを `app/`、設計書リポジトリを `design-docs/` に checkout し、`app/` で `spec-trace check --root . --enforce-drift` を実行する
- 対応表の `source` は `../design-docs/...`（`--root` からの相対）。[context-sources.yaml](../context-sources.yaml) の `roots` と揃える
- 設計書リポジトリが private なら、読み取り専用のトークンを `secrets.DESIGN_DOCS_TOKEN` に登録して `actions/checkout` の `token` に渡す
- `ref` は承認時のタグやコミット SHA にすると、設計書側の未承認の変更で CI が揺れない（main を追うと、設計書の更新が即 D8 で検知される）

### template の写し元とのずれ

`template/` は dev-environment の `sample-app` を写したものです。写し元の commit とわざと違えている箇所（理由付き）を
[template/UPSTREAM.yaml](../template/UPSTREAM.yaml) に書き、verify-gates の `template drift` ゲート（`python scripts/check_template_drift.py`。
CI の gates・windows ジョブでも実行）がそれ以外の差分を検出します。写し元は `repo` から git で取得するので、ネットワークが要ります
（GitHub に出られない環境では `repo` を社内の複製の URL か手元の絶対パスにする）。週 1 回の `template-drift` ワークフローは、
`--ref main` で写し元の最新との差を見て Issue で知らせるもので、PR の合否には使いません。依存ライブラリの版は `build.gradle` の `keep_in_sync` で写し元に揃え続けます。
写し元を新しくするときは `--ref main` で差分を見てから取り込み、`sha` を更新します。

## 非決定論ゲート（AI レビュー。reviewer エージェントが判定表を出す）

機械では判定しきれない観点です。**補助** であり、最終判断は人（RP4）が行います。

| ID | 観点 | 判定のしかた |
|---|---|---|
| N1 | 設計書の処理手順が全て実装にあるか | 設計書の STEP ごとに、対応するメソッドを挙げる。無いものは指摘 |
| N2 | メッセージ ID の網羅 | 設計書のメッセージ表と `messages.properties`・コード上の使用箇所を突き合わせる |
| N3 | CRUD の網羅 | 設計書のテーブル操作と Mapper XML の SQL を突き合わせる |
| N4 | トランザクション境界 | 設計書のコミット単位と `@Transactional` の位置が合っているか |
| N5 | 命名・用語 | 設計書の用語とクラス・メソッド名が対応しているか |
| N6 | テストの妥当性 | テストの期待値が設計書由来か（実装をなぞっていないか）、異常系・境界値があるか |

判定表の形式: `| ID | 対象 | 判定（OK / NG / 要確認） | 根拠（設計書の箇所とコードの箇所） |`
