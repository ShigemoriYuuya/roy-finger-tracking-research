> **研究記録（抜粋）** 当時の試験条件と数値です。後続の訂正は [研究索引](README.md) を参照してください。元のログや画面写真は非公開です。

# Opus 5.5 実装報告 第1報

<!-- PINKY_WIP: 開発専用の報告書。公開対象に含めない -->


## 結論

- **対象フェーズ:** Phase 0（実機判定の準備）。指示書 §3 の初回作業 1～4 を実施した。
- **完了範囲:** 引き継ぎ時点 `124de63` の再現（既存の作業ツリーと、同じコミットのクリーンなローカル複製の 2 通り）。`build.py`、`channel.hpp`、`driver.hpp`、`probe.cpp`、`analyze.py` の点検。再現した不具合 4 件を計測系の中で修正し、テストを追加して再試験した。実機試験の手順・記録表・復旧方法も確認した。
- **未完了:** Roy・SteamVR・VRChat を使う実機試験は 0 件。Phase 0 の Go / No-Go は未判定。
- **次に進める範囲:** 作者の実機試験（下記「作者による次の実機操作」）だけ。実機の結果が出るまで、常用版の補正エンジン、プリセット、WPF、IPC、Linux の実装には着手しない。
- **保留理由:** Phase 0 の判定条件（Summary・VRChat・Aux）はどれも実機でしか確かめられない。

### 実機不要の作業と実機待ちの作業

| 区分 | 項目 | 状態 |
|---|---|---|
| 実機不要 | ビルド、ネイティブ試験、ABI 照合、Python 試験の再現 | 完了（2 通りとも exit 0） |
| 実機不要 | 計測系の点検と、再現した不具合の修正・回帰試験 | 完了（4 件を修正。未確認の懸念は「問題・修正・再試験」に記載） |
| 実機不要 | 実機手順・記録表・復旧の確認、生成物の SHA-256 記録 | 完了 |
| 実機待ち | `observe` で、アクションの有効性、両 Summary、アプリ側ボーンを確認。VRChat の起動中に Background アプリとして入力が届くかも確認 | 未実施 |
| 実機待ち | 登録の入れ替え後、`record` で Range の到達、手首の安定、Aux 29/30 の FK、SNR、漏れを確認 | 未実施 |
| 実機待ち | `trial` の ABBA で、raw / sent / app の差、Animation / Device の差、VRChat の Gesture を確認 | 未実施 |
| 実機待ち | GripLimit、手の大きさ別の振幅、補助採取 | 未実施 |

## 対象と再現条件

| 項目 | 内容 |
|---|---|
| 日時 | 2026-12-12 |
| 開始コミット | `124de63`（設計と試作がそろった `fcf3b93` の後に、指示書を追加したコミットが 1 件あるだけ。`git diff fcf3b93 124de63 -- pinky-lab` は空） |
| コード修正のコミット | `49b04c2`。この報告書と証拠は、その直後の報告用コミットで追加する |
| Baseline | `d495e73199cc7afacee9c4f7ac849078e06f28b9`（`build.py` の固定値と一致） |
| 実行環境 | Windows 11 Pro 10.0.26300、Python 3.12.7、VS 2022 Build Tools（MSVC 19.44.35230、MSBuild 17.14.60、同梱の CMake）、Windows SDK 10.0.26100.0、.NET SDK 8.0.422 |
| 実機 | なし。SteamVR の起動・終了、`vrpathreg`、Roy の接続はいずれも行っていない |

### 実行したコマンドと終了コード

| # | 場所 | コマンド | 終了コード・結果 |
|---|---|---|---|
| 2 | 同じコミットのクリーンなローカル複製（依存物のキャッシュなし） | `python .\build.py`、`python -m unittest -v` | build 0、unittest 0。`openvr_driver.h`、`json.hpp`、OpenVR SDK、MinHook をネットワークから再取得し、SHA-256 の照合も通過。生成ソース 3 点、`layout.txt`、`openvr.h` は 1 とバイト一致。DLL のハッシュは一致しない（MSVC が埋め込むタイムスタンプ等のため） |
| 3 | 修正前と修正後のファイル | `repro_channel.cpp`、`repro_analysis.py` | 修正前は 4 件すべて再現。修正後は 4 件とも期待どおりの動作 |
| 4 | 開発リポジトリ、修正後 | 指示書 §3-1 のビルドと試験 | build 0、unittest 0。ネイティブ試験 PASS（拒否の累計を追加）、ABI 37 項目一致、Python 18/18 |

既知の警告: MinHook の CMake 互換設定（`cmake_minimum_required` < 3.10）の非推奨警告。クリーンな複製では、出力先が一時ディレクトリ配下のため MSB8029 も出た（環境に固有で、開発リポジトリでは出ない）。PowerShell 5.1 は native コマンドの stderr を `NativeCommandError` と表示するが、失敗ではない。

### 変更ファイルと該当関数

| ファイル | 関数・箇所 | 変更理由 |
|---|---|---|
| `pinky-lab/probe/channel.hpp` | `active()` | 計測ツールのスタンプが、ドライバーが時刻を読んだ直後のティックになると `age` が負に回り込み、そのフレームを再生も記録もしなかった。64 ms 未満の未来の時刻を有効とする。期限 250 ms は変えていない |
| 同上 | `Frame`、`Trial::sample()` | 再生モード中に拒否したフレームを `refused` に累計する。メールボックスが満杯で届かなかったフレームの分も含む。`Frame` は 2,016 → 2,024 B、`Link` は 8,104 → 8,136 B。試験専用のマップで、常用版の V2 案（DESIGN §5）とは無関係 |
| `pinky-lab/probe/probe.cpp` | `run()` | `trial` で `refused` が 0 でなければ中止する。JSONL の `driverN` に `refused` を出力する |
| `pinky-lab/probe/channel_test.cpp` | `example()`、新規の `refusal()` | 未来の時刻、極端な未来・古い時刻、周回、満杯中の拒否、セッション更新時のリセット |
| `pinky-lab/analyze.py` | 新規の `load()`、`analyze()`、`p95()`、`inspect_raw()`、`compare()` | 途中で切れたログ・空ファイルは例外終了せず INCOMPLETE にする。遅い開閉区間がなければ off-axis を unavailable にする。Aux 候補には 300 フレーム以上・無効率 1% 以下を条件にする。骨 1 の移動を警告する。拒否のあるテイクと、`refused` 欄のないログは判定しない。observe では Summary の取得数・エラーとアプリ側ボーンの取得数を表示する |
| `pinky-lab/test_analysis.py` | 5 件を追加 | 上記の回帰試験 |

差分の確認:

```powershell
git diff fcf3b93..HEAD --stat
```

未コミットの差分: なし（作者の未追跡ファイル `reports/2026-12-12_request_to_astra.md` は触れずに残している）。

## 要件と試験証拠


| 要件・設計節 | 実装箇所 | 試験名・条件 | 期待値 | 実測値・母数 | 合格／失敗／未実施 | 証拠の相対パス |
|---|---|---|---|---|---|---|
| 指示書 §3-1 の再現 | `build.py` 一式 | 開発リポジトリで実行 | exit 0、全試験成功 | build 0 / unittest 0、Python 13/13 | 合格 | `reports/evidence/OPUS_5_5_01/1_repro_at_124de63.log` |
| 依存物の再取得と固定 | `build.py` の `dependencies()`、CMake の SHA 照合 | キャッシュなしのクリーンな複製 | exit 0、生成ソースが一致 | exit 0、生成物 5 点がバイト一致 | 合格 | `.../2_clean_clone_at_124de63.log` |
| 250 ms の期限（PHASE0 §0、§3） | `active()` | `channel_test` の 1249 / 1250 ms、周回、未来 1 / 63 / 64 ms | 249 ms と未来 63 ms までは有効、250 ms と未来 64 ms は無効 | 一致 | 合格 | `.../4_repro_after_fix.log` |
| 介入失敗を成功と誤集計しない（指示書 §3-2） | `Trial::sample()`、`probe.cpp`、`compare()` | 満杯中に手首を 2 mm 動かす。拒否のあるテイクの解析 | 次に届くフレームで `refused=1`。解析は判定しない | `refused=1`、`replay refused on 2 driver frame(s)` | 合格 | `.../3_defects_before_after.txt`、`test_refused_replay_voids_take` |
| 手首の差 1 mm / 2° | `sameWrist()` | 既存の `example()`（2 mm で不適用） | 不適用 | 不適用 | 合格（既存の試験） | `.../4_repro_after_fix.log` |
| 異常な骨（ゼロ q、NaN、Inf） | `valid()` | 既存の `example()` | 不適用・本体出力を維持 | 一致 | 合格（既存の試験） | 同上 |
| 2 Range の並行転送 | `Mailbox` | 2 系統 × 10,000 件 | 連番・全骨が一致 | 一致 | 合格（既存の試験） | 同上 |
| 中断したログを判定に使わない（PHASE0 §5） | `load()` | 末尾の欠け・途中の破損・空ファイル | INCOMPLETE、例外なし | 3 件とも INCOMPLETE | 合格（修正前は `JSONDecodeError`） | `.../3_defects_before_after.txt`、`test_partial_files_are_incomplete` |
| 欠損を 0 と表示しない | `inspect_raw()` | 24 s 以降のフレームなし | `unavailable` | `off-axis-p95=unavailable` | 合格（修正前は `IndexError`） | 同上、`test_missing_slow_segment_is_unevaluated` |
| Aux の採用条件（DESIGN §4.3、PHASE0 §4） | `inspect_raw()` | 299 件／無効率 5%／0.25% | 不足と 5% は候補にしない。0.25% は候補 | 一致 | 合格 | `test_aux_gate_needs_frames_and_low_invalid_rate` |
| 手首の移動の事前検知 | `inspect_raw()` | 4 s 以降に骨 1 を 2 mm 移動 | `WRIST MOVES` | 一致。静止時は表示なし | 合格 | `test_wrist_motion_is_flagged` |
| 常用版の通信案の ABI | `contract/` | C++ / C# の照合 | 37 項目一致 | 37 項目一致 | 合格（既存の試験） | `.../4_repro_after_fix.log` |
| 数式の参照例（DESIGN §4） | `test_math.py` | 6 件 | 成功 | 6/6 | 合格（既存の試験） | 同上 |
| V1 共有メモリと `config.json` を変更しない | `build.py` の `InitSettings` の置換 | 静的点検 | V1 を作らず、設定を書かない | 試験版の Windows 経路に `InitSharedMemory` の呼び出し元はない。書き込み関数 `WriteDefaultConfigIfMissing` は Linux 側の分岐だけにある | 合格（静的点検。実行時は未確認） | `pinky-lab/out/source/driver/src/driver_finger_smoother.cpp`（生成物） |
| 生成物の特定 | なし | SHA-256 | 記録 | 4 ファイル | 記録済み | `.../5_artifact_sha256.txt` |
| Summary・VRChat・Aux の実機判定 | なし | PHASE0 §1～4 | 判定表どおり | なし | 未実施・作者の実機待ち | なし |

## 実機判定

| 手・Range | テイク ID | 有効ペア数 | raw / sent / app 差 | Animation / Device 差 | Gesture 成立数 | Aux 29 / 30 の位置・角度 p95 | 判定・理由 |
|---|---|---|---|---|---|---|---|
| 左 With | なし | なし | なし | なし | なし | なし | 未実施・作者の実機待ち |
| 左 Without | なし | なし | なし | なし | なし | なし | 未実施・作者の実機待ち |
| 右 With | なし | なし | なし | なし | なし | なし | 未実施・作者の実機待ち |
| 右 Without | なし | なし | なし | なし | なし | なし | 未実施・作者の実機待ち |

## 問題・修正・再試験

### 再現して修正したもの

1. **リースの未来の時刻（計測の取りこぼし）。** 再現: `active(stamp(42,1001),1000)` が 0 を返す。原因: 同じ `GetTickCount64` を使っていても、ドライバーが時刻を読んでからリースを読むまでの間に、計測ツールが次のティックで書き込むと、uint32 の差が負に回り込む。そのフレームは `sample()` の先頭で戻るため、再生されず、記録にも残らない。修正: 差を int32 として扱い、-64 ms < age < 250 ms を有効とする。修正後は 42 を返す。残る影響: 期限切れの判定は 250 ms のまま。64 ms は GetTickCount の粒度（約 15.6 ms）の 4 倍で、クロックは両プロセスで共通。
2. **拒否したフレームが記録に残らない。** 再現: 再生中にメールボックスが満杯のまま手首を 2 mm 動かしたフレームが拒否されても、届くフレームはどれも `applied=4`。原因: ドライバーは毎フレーム再生するが、計測ツールへ届けるのは空いているときの 1 フレームだけで、拒否の痕跡を持たない。ゲームには物理姿勢の 1 フレームが見えるのに、ログ上は全フレーム成功となる。修正: セッション単位の累計 `refused` を追加し、計測ツールと解析は 1 件でもあれば中止・判定対象外とする。修正後は `refused=1`。残る影響: 判定がこれまでより厳しくなる。散発的な拒否でもテイクが中止になる（設計レビュー依頼 3）。
3. **途中で切れたログで解析が例外終了する。** 再現: 最終行の欠けで `JSONDecodeError`。`trial` の中止時は行の途中で例外を投げ、`Ctrl+C` ではバッファーが失われるため、どちらも実際に起こる。修正: `load()` が INCOMPLETE を返す。途中の行が壊れていても、残りの行は判定に使わない。
4. **遅い開閉区間がないと解析が例外終了する。** 再現: 24 s 以降のフレームがない `record` で `IndexError`。修正: unavailable と表示し、0° としては扱わない。`p95()` は空のとき明示的に `ValueError` を投げる。

あわせて、点検で必要と判断した表示を追加した。Aux の `candidate` 表示には、1 テイク内で 300 フレーム以上・無効率 1% 以下という条件を付けた（修正前は件数を問わず表示していた）。骨 1 の移動警告も追加した。2 テイク間の一致は今回も人が照合する。

### 点検したが不具合ではなかったもの（根拠）

- **手の推測、同側の複数機器:** 採取するのは、骨格パスが `/skeleton/hand/left|right` と明示され、既存の左右判定と一致し、container が有効（=フック前に作られた推測ハンドルではない）で、同じ手の他のハンドルがない場合だけ。
- **別 Range、ハンドルの再利用:** `Trial` は `(handle, Range)` のストリーム状態の中にある。`CreateSkeletonComponent` が同じハンドルのストリーム状態を消すので、保存した姿勢も消え、再生は拒否される（修正後は `refused` にも残る）。
- **停止したクライアントからの古い命令:** リースは 10 ms 程度ごとに更新され、250 ms で失効する。正常終了と例外の場合はデストラクターで 0 にする。`Ctrl+C` は既定のハンドラーが ExitProcess を呼ぶためデストラクターが走らないが、250 ms で失効する。命令には手・Range・セッションが入っており、骨の値は IPC から受け取らない。
- **フック中の処理:** 追加したのは、`GetTickCount64`、Interlocked 操作、`g_HandleInfo` の線形走査（数件）、メールボックスが空いているときの 992 B × 2 の memcpy。ファイル操作・待機・ヒープ確保はない。`map::operator[]` と既存のロックは Baseline のまま。
- **終了時:** `lab::stop()` が呼ばれるのは、Cleanup でフック呼び出しが排出された後だけ。タイムアウトの経路ではマップを解放しない。
- **出力形式と解析:** `[x,y,z,w,qx,qy,qz]`、無効は null、Range 0 = With / 1 = Without、mask の bit も一致。窓の割り当て（`n%4 in (0,3)` が A）と、ペアの並べ替えは `schedule()` と一致する。

### 未確認（実機でしか確かめられないもの）

- `roy` / `knuckles` のバインド候補が有効か。Roy の実際の `controller_type` は未確認。
- **VRChat の起動中に `VRApplication_Background` の計測ツールがスケルトンアクションを受け取れるか。** 受け取れなければ、`trial` は `Action inactive` で中止になる（設計レビュー依頼 2）。
- Roy の骨 1（手首）が開閉で動くか。動く場合、`sameWrist` で再生がすべて拒否される（設計レビュー依頼 1）。
- 再接続でハンドルが作り直されるか。作り直された場合、古いハンドルが残るため、その手は採取されなくなる（安全側）。PHASE0 §3 に「SteamVR を再起動してから続ける」と追記した。
- 2³² ms（約 49.7 日）ごとの時刻の周回で、古いリースが最大 250 ms だけ再び有効に見える可能性。保存済みの姿勢はセッションの変化と 500 ms の途絶でリセットされるので、再生は起こらない（Observe / Save の採取だけ）。実害はないと判断した。
