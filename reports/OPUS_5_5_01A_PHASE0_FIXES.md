> **研究記録（抜粋）** 当時の試験条件と数値です。後続の訂正は [研究索引](README.md) を参照してください。元のログや画面写真は非公開です。

# Opus 5.5 実装報告 第1報 追補（R1～R5 の対応）

<!-- PINKY_WIP: 開発専用の報告書。公開対象に含めない -->

2026-12-12 ｜ Phase 0 準備・計測系の再提出 ｜ 対象は 設計レビュー の R1～R5 と設計回答

## 結論

- **対象フェーズ:** Phase 0（実機判定の準備）。レビューの R1～R5 と、第1報の相談 1～5 への設計回答に対応した。
- **完了範囲:** R1～R5 はいずれも、修正前のコード（`ae208b4`）で再現してから修正した。回帰試験を追加し、修正前後で判定が変わることを確認した。設計回答は手順書 PHASE0.md に反映した。試験版一式は、開発リポジトリでのフルビルドと、クリーンな複製でのビルドの両方で、ビルドと全試験が通過した。
- **未完了:** 実機試験は 0 件で、4 組の判定はすべて未実施。常用版の実装には進んでいない。
- **次に進める範囲:** レビューで承認済みの、通常環境での `observe`（登録変更なし）。登録の入れ替え、`record`、`trial` は、本追補の再レビュー後に行う。
- **判断を依頼する点:** R3 の閾値 `MIN_ORDER = 0.5`（暫定）と、R1 の計測ツール側の停止判定 200 ms。詳細は「設計レビュー依頼」。

## 対象と再現条件

| 項目 | 内容 |
|---|---|
| 比較元 | `ae208b4`（レビューの追加。コードは `c58451f` と同じ） |
| 修正のコミット | `42d6dc7`（R1～R5 と PHASE0.md） |
| 実行環境 | 第1報と同じ（Windows 11 Pro 10.0.26300、Python 3.12.7、MSVC 19.44.35230、MSBuild 17.14.60、Windows SDK 10.0.26100.0、.NET SDK 8.0.422） |
| 実機 | なし |

差分の確認:

```powershell
git diff ae208b4..42d6dc7 --stat
git diff ae208b4..42d6dc7 -- pinky-lab/probe pinky-lab/analyze.py
```

未コミットの差分: なし（作者の未追跡ファイル `reports/2026-12-12_request_to_astra.md` には触れていない）。

### 実行したコマンドと終了コード

| # | 場所 | コマンド | 結果 |
|---|---|---|---|
| 1 | scratch。修正前（`ae208b4` のファイル）と修正後 | `repro_r1_r2.cpp`（実ヘッダーを使用）、`repro_r3_r5.py` | 修正前は R1～R5 をすべて再現。修正後はすべて判定が変わった（下表） |
| 2 | 開発リポジトリ。`out/build`、`out/source` などを削除してから | 指示書 §3-1 の手順（`build.py` → `unittest -v`） | build 0、unittest 0。ネイティブ試験 PASS、ABI 37 項目一致、Python 25/25（skip 0） |
| 3 | `42d6dc7` のクリーンなローカル複製（依存物を再取得） | 同上 | build 0、unittest 0。生成ソース 3 点、`layout.txt`、`format_sample.jsonl` が 2 とバイト一致 |
| 4 | scratch。偽の計測ツール（`.cmd`） | `run_probe.ps1` の 4 ケース | 想定どおり（R4 の項） |

コンパイラーの警告: 試験版のコード（`/W4`）は 0 件。既知の MinHook の CMake 非推奨警告と、クリーンな複製でだけ出る MSB8029 は、第1報と同じ。

## 指摘ごとの対応

### R1　通信失効による再生の中断が集計に残らない

**原因:** `active()` が無効を返すと、`sample()` は状態を何も残さずに戻っていた。500 ms 未満で同じセッションが再開すると、保存姿勢をそのまま使って再生を続けていた。

**修正**（`channel.hpp` の `Trial::sample()`、`probe.cpp` の `run()`）:
- ドライバー側:
  - セッションが始まった後に、有効なリースのないフレームが来たら `lapsed` を立てる。この間は従来どおり素通しで、テレメトリも書かない。
  - 同じセッションの命令が戻ったとき、`lapsed` があるか、前回の処理から 250 ms 以上空いていれば（片側 Range のストリームだけが止まった場合も含む）、`lapses` を加算して保存姿勢を消す。以後このセッションでは採取も再生もしない。
  - 再生モードのフレームは `refused` に加算し、理由 `why=8`（lapsed）を残す。
  - 新しいセッション ID では状態をすべて初期化し、A・B の採取から始め直す。従来の「500 ms で暗黙にリセット」は廃止した。
- 計測ツール側: 命令を更新する直前に、前回の更新から 200 ms 以上たっていれば、更新せずに中止する。ドライバーから `lapses` が 1 以上のフレームが届いた場合も中止する。`record` も同じ扱い。
- 解析側: `lapses` 欄がないか、値が 1 以上なら、そのテイクを判定しない。

**試験:** `channel_test` の `lapseCase()` / `rangeStall()` / `lapse()`。開始時刻 1000 ms と 0xffffff80 ms（32 bit 時刻の周回をまたぐ）× 中断 249 / 250 / 300 / 500 / 750 ms × 同一 ID・新 ID。片側 Range だけの途切れは 240 / 250 / 300 ms。期待値:

| 条件 | 期待値 | 結果 |
|---|---|---|
| 249 ms・同一 ID | 再生が続く。lapses 0 | PASS |
| 250 ms 以上・同一 ID | 失効中は素通しでテレメトリなし（素通しのフレーム数 = 中断 − 249）。再開後は `applied 0`、`lapses 1`、`refused 1`、`why 8`。同じ ID で採取し直しても再生しない | PASS |
| 新 ID（中断の長さを問わない） | `why 2`（未採取）で拒否。A・B を採り直せば再生する | PASS |
| 片側 Range だけ 250 ms 以上途切れる | 途切れた側だけ `lapses 1`。もう片方は再生を続ける | PASS |

解析側の試験は `test_lapsed_session_voids_take`。B の Animation が 0.9 の場合も 0.1 の場合も、「合格」にも「無反応」にも分類しない。

**修正前後**（`1_r1_r5_before_after.txt`。レビューと同じ手順。開き 0.010、握り 0.020、物理姿勢 0.030）:

| 時刻 | 修正前 | 修正後 |
|---|---|---|
| 1270 / 1310（失効） | 0.030 を送出、通知なし | 同じ（素通し、通知なし） |
| 1320（同じセッションで再開） | **0.010 を再生、refused 0** | 0.030 を送出、`refused 1`、`lapses 1`、`why 8` |

**既存の試験の期待値を変えた箇所:** `example()` には、失効直後の同一セッションで再生が戻ることを期待する 1 行と、500 ms の空白で開きだけが消えることを期待する 1 行があった。どちらも R1 の不具合をそのまま期待していたため、新しい仕様に合わせて書き換えた。

### R2　変更後の試験用共有メモリを旧クライアントが開ける

**修正**（`channel.hpp` の `createServer()` / `openClient()`、`driver.hpp` の `start()`、`probe.cpp` の `Session::connect()`）:
- 名前を `Local\RoyPinkyLabProbeV2` に、書き手の排他を `Local\RoyPinkyLabProbeWriterV2` に変更した。
- 先頭に `magic`（"LBP2"）・`version`・`bytes` のヘッダーを置いた。ドライバーは `version` と `bytes` を書いた後、最後に `magic` を Interlocked で公開する。
- 計測ツールは、マップがない、`sizeof(Link)` のビューを作れない、ヘッダーが一致しない、のいずれかなら、命令を 1 語も書かずに中止する。
- 2 つ目のドライバーはチャネルを得られない（従来どおり）。
- `observe` はマップを必要としない（変更なし）。
- `Frame` は 2,040 B、`Mailbox` は 2,048 B、`Link` は 8,216 B（`static_assert` で固定）。

**試験:** `channel_test` の `compat()`。他のプロセスと衝突しないよう、試験専用の名前（PID 入り）を使った。

| 確認 | 結果 |
|---|---|
| 新旧の定数名が異なる（`mapping`、`owner`） | PASS |
| 旧ドライバー相当（8,104 B・ヘッダーなし・旧クライアントの命令語あり）に、新クライアントが新しい名前でも旧い名前でも接続できず、旧い命令語も変わらない | PASS（理由は `Incompatible lab driver channel`） |
| V2 のサイズでもヘッダーが未公開なら拒否する | PASS |
| 新ドライバーの起動中に、旧クライアントが自分の名前（V1）で開けない。2 つ目の新ドライバーは作成できない | PASS |
| 新版同士で、左 With・左 Without・右 With・右 Without の 4 組が、別のビュー経由でそれぞれの枠に届く（ハンドル・要求・全 31 骨の値が一致） | PASS |

ビルドした DLL とプローブには、文字列として `RoyPinkyLabProbeV2` だけが含まれ、`V1` は含まれないことも確認した。

**修正前後:** 修正前は名前が `Local\RoyPinkyLabProbeV1`（`sizeof(Link)` = 8,136）。修正後は `Local\RoyPinkyLabProbeV2`（8,216）で、旧チャネルは `rejected`、新チャネルは `connected`、V1 の名前は新チャネルを開けない。なお、OS としては、名前を知っていれば大きなマップに小さなビューを張れること自体は変わらない（証拠の `old-size view of new map opens=1` は無名マップでの確認）。V1 のバイナリは V2 の名前を知らないので、到達しない。

### R3　送出と逆の姿勢を読み戻しても比較が成立する

**修正**（`analyze.py` の `compare()` の `order()`、`verdict()`、共通の `center()`）:
- 有効なペアごと・Range ごとに、22～24 の各関節について、A 窓と B 窓の代表姿勢を求める（符号をそろえた成分中央値）。送出（sent）とアプリ（app）それぞれで求める。
- 同じ対応の角距離の和 `same`、逆の対応の和 `cross`、送出 A/B 間の和 `span` から、`order = (cross − same) / (2·span)` を求める。三角不等式から −1～+1 の範囲に入り、完全に追従すれば +1、区別不能なら 0、逆転なら −1 になる。
- ペアの `order` は対象 Range の最小値。`order < 0.5` は有効ペアから除き、それで有効ペアが 9 未満になれば `RETEST: application poses do not follow the sent A/B order` とする。絶対値の一致は求めない。Summary とゲーム判定は引き続き別々に確認する。

**試験**（`test_analysis.py`）:

| 試験 | 条件 | 結果 |
|---|---|---|
| `test_balanced_and_missing_device` | 正常 | `order` は全ペアで 1、candidate |
| `test_order_survives_sign_flip` | app の全骨の q の符号を反転 | candidate |
| `test_reversed_application_order` | app の A/B を逆転。Animation 差が 0.8 の場合と 0 の場合 | `order` は −1。どちらも RETEST（順序）。修正前はそれぞれ `candidate only`、`No animation response` |
| `test_unrelated_joints_only` | app は 17～19・21・25 だけが変化し、22～24 は不変 | app 差 < 10°、`order` は 0。RETEST で、candidate ではない |
| `test_one_range_reversed` | Without だけ逆転 | mask 1 は candidate、mask 2 と 3 は RETEST（順序） |

### R4　正常終了の証明がなく、拒否の理由も消える

**修正:**
- 計測ツール（`probe.cpp`）:
  - 1 行を `ostringstream` で組み立ててから書くので、中止しても行の途中で切れない。
  - 拒否・失効・ハンドル変化を検出したら、該当するドライバーのフレームをその行に書き終えてから中止する。
  - 最終行に終端レコード `{"end":"complete"|"aborted","t","rows","reason","ranges"}` を書く。`ranges` には Range ごとに受信数、`released`、最終の `refused` / `lapses` / `why`、最後の serial、最初の拒否時刻が入る。
  - `trial` は、54 秒以降に対象 Range ごとの未加工のフレーム（`applied 0`）を受け取らなければ、`No release confirmation` で中止する。
  - 中止時の終了コードは 1。
  - ドライバーのフレームには `lapses`、`why`、`refusedMs` も出力する。
- 解析（`analyze.py` の `load()` / `ended_cleanly()`）: 終端レコードがない、終端の後に行がある、`rows` が合わない記録は INCOMPLETE とする。aborted のときは理由と、Range ごとの拒否の内訳（数・理由・最初の時刻・失効・解除）を表示して、判定しない。complete でも、対象 Range の解除確認（終端と行の両方）・拒否 0・失効 0 がそろわなければ判定しない。
- 手順: `run_probe.ps1` を追加した。計測ツールの出力から、今回の `Saving <名前>` を拾い、そのファイルだけを解析する。終了コードが 0 以外なら「診断用のみ」と表示し、計測ツールの終了コードをそのまま返す。PHASE0.md の「最新のファイルを解析する」手順は、すべてこれに置き換えた。
- 形式の照合: `format_test.exe` が、計測ツールと同じ `writeDriver()` / `writeEnd()` / `bones()` で見本を書く（NaN の骨は null）。`test_probe_writer_format` がその見本を解析で読む。ビルドのたびに生成される。

**試験:** `test_end_record_cases`、`test_partial_files_are_incomplete`、`test_probe_writer_format`、`4_run_probe_cases.txt`。

| 区別する状況 | 解析の表示 |
|---|---|
| 正常に完走 | `Summary candidate only` |
| 行の境界で停止（56,510 ms の行で終わり、終端なし。レビューの再現） | `INCOMPLETE: no completion record`（修正前は `candidate only`） |
| 末尾が欠けている | `INCOMPLETE: truncated last line` |
| 最後の窓で拒否 | `ABORTED: Replay refused on range 0: 3 frame(s), wrist-moved, first at 53800 ms.` と、Range ごとの内訳 |
| 解除の確認なし（終端が `released false`、または該当する行がない） | `INCOMPLETE: range 1 has no release confirmation` |
| 行数の不一致、終端の後の行 | INCOMPLETE |

`run_probe.ps1` の 4 ケース（より新しい無関係のファイルを runs に置いた状態）:

| ケース | 結果 |
|---|---|
| A. 終了コード 0 | 指定したファイルだけを解析して candidate。スクリプトの終了コードは 0 |
| B. 終了コード 1、ファイルあり | 「診断用のみ」と表示して ABORTED の理由を表示。終了コード 1 |
| C. 終了コード 1、ファイルなし | 「Nothing analyzed」と表示し、新しい方のファイルを解析しない。終了コード 1 |
| D. 終了コード 0 だがファイルがない | 解析しない。終了コード 1 |

### R5　無効率がちょうど 1% のとき Aux 候補から外れる

**修正**（`inspect_raw()`）: `無効数 × 100 > 全件数 × 1` の整数比較に変えた。件数不足 `insufficient frames (<300 valid)` と無効率超過 `invalid rate above 1%` は、別々に表示する（両方なら併記）。無効数は `n/N (x.xx%)` の形で表示する。

**試験:** `test_invalid_rate_boundary`。

| 条件 | 修正前 | 修正後 |
|---|---|---|
| 600 件中、無効 5 | candidate | candidate |
| 600 件中、無効 6（ちょうど 1%） | **insufficient frames** | candidate（`invalid 6/600 (1.00%)`） |
| 600 件中、無効 7 | insufficient frames | `invalid rate above 1%` |
| 有効 299、無効 0 | なし | `insufficient frames (<300 valid)` |
| 有効 300、無効 0 | なし | candidate |
| 299 件中、無効 4 | なし | 2 つの理由を併記 |

候補が出ても、姿勢の網羅と 2 テイクの一致は、手順書どおり別に確認する。

## 設計回答の反映

| 相談 | 反映先 | 内容 |
|---|---|---|
| 1. 手首 | PHASE0 §2-4、§3 | 登録の入れ替え後は、§3 の `record`（左右各 2 テイク）を、§4 の `trial` より先に行う（節の順序も入れ替えた）。`WRIST MOVES` は「最初のフレームを基準にした p95 の警告で、再生の可否の保証にも否定にも使わない」と明記した。手首の閾値 1 mm / 2° は維持し、骨 1 は置換しない。手首が動く場合は Aux の規則を確かめてから再相談する。解析の表示文言も、可否を示唆しない形に変えた |
| 2. Background | PHASE0 §1 | VRChat の非起動中・起動中 × 左右で `observe` を計 4 テイク行う。入力が非アクティブなら測定保留とし、別のテイクの結合や、入力喪失後の再生継続はしない |
| 3. 拒否 1 件 | PHASE0 §4、解析 | 1 件でも試行は無効。「測定不成立であり方式の No-Go ではない」と明記した。原因・件数・最初の時刻を終端レコードに残すようにした（R4） |
| 4. Ctrl+C | なし | 追加のハンドラーは入れていない。中断は期限による解除と、終端レコードがないことによる INCOMPLETE で扱う |
| 5. GripLimit ログ | なし | 試験版は現状のまま。常用版では削除するか、固定領域への採取と、入力経路外での整形に分ける方針を記録した |

## 実機判定

| 手・Range | テイク ID | 有効ペア数 | raw / sent / app 差 | Animation / Device 差 | Gesture 成立数 | Aux 29 / 30 の位置・角度 p95 | 判定・理由 |
|---|---|---|---|---|---|---|---|
| 左 With | なし | なし | なし | なし | なし | なし | 未実施・作者の実機待ち |
| 左 Without | なし | なし | なし | なし | なし | なし | 未実施・作者の実機待ち |
| 右 With | なし | なし | なし | なし | なし | なし | 未実施・作者の実機待ち |
| 右 Without | なし | なし | なし | なし | なし | なし | 未実施・作者の実機待ち |

## 再ビルドした試験版一式のハッシュ

開発リポジトリで、`out/build`・`out/source`・`out/layout`・`out/contract` を削除してから `build.py` で作り直した一式（`5_artifact_sha256.txt`）。実機ではこれを使う。MSVC が埋め込むタイムスタンプのため、DLL と EXE は再ビルドのたびにハッシュが変わる。

| ファイル | SHA-256 |
|---|---|
| `out/build/roy_finger_smoother/bin/win64/driver_roy_finger_smoother.dll` | `587322104e84d949fd4bb961ae20e26c553aff9bb3363d6072b540996bf86bad` |
| `out/build/roy_finger_smoother/driver.vrdrivermanifest` | `fc3494404f68b7a60991a2f9477e969f8eb2ce63c8d9a4d0b530255838fc8866` |
| `out/build/Release/pinky_probe.exe` | `e607361ef8b6c4f6fb39806f28c32dbd1bb64bd6b7d0bcdf01ca30ff43d2fe53` |
| `out/build/Release/openvr_api.dll` | `e61701f75930b4c47615d17f5901ca62edf1a948f5ea804d4cbbdc94ad2e6e2e`（Valve 配布物、第1報と同じ） |
| `out/build/Release/actions.json` | `f61d8afb29b226380981d4faca29b9c3a2b421171ea531d2623456f913faa2a6` |
| `out/build/Release/binding_roy.json` | `6e5f362f42dcc79f32a381c67d33b846e8d57d9c196e3401f06129601d4a14f4` |
| `out/build/Release/binding_knuckles.json` | `5d8c10669bac18166c01c4362ada597fba8963d53731d48110a929c639f5e20e` |
| `run_probe.ps1` | `a455b78c12af1f0f33c28409bb215d5c1fd1c2ae654c17273e196808f05558fe` |
| `analyze.py` | `2ca7cc0e971c20f031af94d3a9a96ec0227feb7e28a6de91ab7c9622eb6a154d` |

試験用の実行ファイル（`channel_test`、`format_test`、`layout_test`）のハッシュは証拠ファイルに記載した。`run_probe.ps1` と `analyze.py` のハッシュは、作業ツリーのファイルのもの。Git の改行変換により、新しくチェックアウトすると値が変わる場合がある。

## 証拠


| ファイル | 内容 |
|---|---|
| `1_r1_r5_before_after.txt` | R1～R5 の修正前（`ae208b4`）と修正後の出力 |
| `2_full_rebuild_at_42d6dc7.log` | 開発リポジトリでのフルビルドと全試験 |
| `3_clean_clone_at_42d6dc7.log` | クリーンな複製でのビルドと全試験 |
| `4_run_probe_cases.txt`、`fake_probe.cmd.txt` | `run_probe.ps1` の 4 ケース |
| `5_artifact_sha256.txt` | 試験版一式と試験用実行ファイルのハッシュ |
| `repro_r1_r2.cpp`、`repro_r3_r5.py` | 再現用プログラム |

## 問題・残る影響・未確認事項

- **R1:** 計測ツール側の 200 ms は暫定値。ループ 1 周は 10 ms の Sleep と数回の OpenVR 呼び出しで、所要時間は実機ではまだ測っていない。200 ms を超える停止は、それ自体が試行の信頼性を損なうと判断した。また、片側 Range の更新間隔が実機でもともと 250 ms 以上空く場合、その Range の `trial` は常に失効扱いになる（安全側）。§3 の `record` の到達状況で先に確認できる。
- **R2:** 旧版（`c58451f` 以前）のビルド物は、まだ `out/` に残っていない（今回すべて削除して作り直した）。作者の手元に古い試験版をコピーしている場合は使わないこと。
- **R3:** 閾値 0.5 の妥当性は実機の読み戻しでしか確かめられない。SteamVR が姿勢に固定のオフセットを加える場合、`order` は 1 より下がる。例えば A/B 差 40° に対して直交方向に 30° のずれがあると、およそ 0.5 になる。
- **R4:** 形式照合の対象は、ドライバー行・終端レコード・骨の出力関数。行の先頭部分と Summary の出力は OpenVR を必要とするので、見本では同じ形を手で書いた。`analyze.py` は、判定しない記録でも終了コード 0 を返す。`run_probe.ps1` は計測ツールの終了コードで成否を返し、解析の結論は表示内容で判断する。
- **実機:** バインド、Background での入力、手首の挙動、再接続時のハンドルは、第1報と同じく未確認。
