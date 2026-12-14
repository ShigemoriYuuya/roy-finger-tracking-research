<!-- PINKY_WIP -->
# Alpha 0.2 仕様（C#・WPF 移植用）

2026-12-14。対象は Roy（`Roy_Left` / `Roy_Right`、`frame_controller`）の R1（WithoutController）の左右の薬指・小指。実時間の補正は C++ ドライバー（`alpha/driver.hpp`）が行う。画面と校正は Python（Tk）で、将来は既存の WPF 設定アプリに移す。移植後は `alpha/vectors/` で同じ入力から同じ結果が出ることを確かめる。

## 1. 構成

| 層 | ファイル | 役割 | 移植先 |
|---|---|---|---|
| 実時間の補正 | `alpha/driver.hpp`（`build_alpha.py` が Baseline に組み込む） | 400 ms 失効、世代確認、各関節 ±10°、R1 のみ、Aux 維持 | C++ のまま |
| 通信 | `alpha_ipc.py` | 共有メモリの読み書き（§2） | C#（`MemoryMappedFile`） |
| 出力条件・保存 | `alpha_session.py`, `alpha_settings.py` | 指ごとの出力条件（§4）、設定ファイル（§3） | C# |
| 標準基準・校正 | `alpha_calib.py`（`assist_calib.py`・`assist_core.py`・`analyze.py` の関数を使用） | 標準基準の読込、sent 基準の任意の校正（§5） | C# |
| 画面 | `alpha_gui.py` | `Session.tick()` の結果を描くだけ。計算はしない | WPF |
| 開発時のみ | `alpha_standard_build.py` | 実測から標準基準を作る（§6）。配布物には入れない | 移植不要 |

Python 側は標準ライブラリだけ（`json`, `ctypes`, `tkinter`, `threading`, `statistics`, `math`）。NumPy などは使わない。

## 2. 共有メモリ `Local\RoyPinkyAlpha01`（試験用は `Local\RoyPinkyAlphaTest01`）

本体の `Local\RoyFingerSmootherConfigV1` とは別。ドライバーが作成し、`magic` を `0xA101` にする。画面は 1 つだけ（名前付きミューテックス `Local\RoyPinkyAlpha01GUI`）。全体 2800 バイト、リトルエンディアン、x64。

| オフセット | 型 | 内容 |
|---|---|---|
| 0 | u64 | magic（0xA101、ドライバー停止時 0） |
| 8 | i64 | command.seq（画面だけが書く。奇数＝書込中） |
| 16 | u64 | command.time（画面の GetTickCount64、ms） |
| 24 | u64 | command.revision（0＝全指オフ） |
| 32 | Finger[2][2] | [手 0 左 / 1 右][指 0 薬指 / 1 小指]、各 272 バイト |
| 1120 | 手 0 の frame スロット | seq（i64）＋ Frame 832 バイト |
| 1960 | 手 1 の frame スロット | 同上 |

Finger（272 バイト）: `gen, dead, level, open`（u64 ×4）、続いて関節 3 個（薬指 17・18・19、小指 22・23・24）× `o[4], u[3], C, sigma, target`（double ×10）。`gen` がその手の現在の入力世代と違う、全部がゼロ、値の範囲外、のどれかならその指は素通し。`open` は開き側の個別指定がなければ D と同じ値。

Frame（832 バイト）: `time, gen, serial, revision`（u64 ×4）、`delta[2]`（double、薬指・小指のその関節で最大の実回転角 °）、`pose[2][14][7]`（float、[0 補正前 raw / 1 平滑化後・補正前 sent][骨 0,1,16〜25,29,30][x,y,z,qw,qx,qy,qz]）。

手順: 画面は seq を奇数にして本文を書き、偶数に戻す（20〜25 ms ごと）。ドライバーは seq が偶数で前後一致した時だけ読む。`time` が 400 ms より古い命令は使わない。Frame はドライバーが同じ方式で書き、画面は seq 一致・serial 増加・400 ms 以内だけ採用する。ドライバーは R1 で入力が 400 ms 途切れるか、命令の心拍が 400 ms 途切れると世代 `gen` を進める。

## 3. 設定ファイル `alpha_settings.json`

場所: 配布版は `%LOCALAPPDATA%\RoyPinkyAlpha\alpha_settings.json`、開発時は `pinky-lab/out/alpha_state/`。本体の `config.json` とその保存先は使わない。UTF-8 JSON、64 KiB まで。保存は同じフォルダーの一時ファイルに書き、読み返して一致を確認してから置き換える。

```json
{
 "schema": "roy-pinky-alpha-0.2",
 "_comment": "PINKY_WIP Alpha 0.2 test version settings",
 "cleanExit": true,
 "fingers": {
  "right|pinky": {"selected": true, "deadZone": 25, "level": 50, "openOverride": null, "base": "standard"},
  "right|ring":  {"selected": false, "deadZone": 25, "level": 50, "openOverride": null, "base": "personal"},
  "left|pinky":  {"...": "同じ形"}, "left|ring": {"...": "同じ形"}
 },
 "personal": {
  "right|ring": {"method": "alpha02-sent-v1", "standard": "roy-frame_controller-R1-standard-v1",
                 "model": "Roy_Right", "type": "frame_controller", "hand": "right", "finger": "ring", "range": "1",
                 "o": {"17": [w, x, y, z], "18": [], "19": []}, "u": {"17": [x, y, z]}, "C": {"17": 61.2}, "sigma": {"17": 0.8}}
 }
}
```

- `deadZone`・`level` は 0〜100 の整数、`openOverride` は null か 0〜100。初期値は D25・L50・null・標準・未選択。
- 起動時に `cleanExit` を false にして保存する。正常終了で true。読込時に false なら全指の `selected` を false にする。
- 個人設定は model・type・hand・finger・range・method・standard の版がすべて一致し、各関節の値が §5.4 の範囲にある時だけ使う。合わなければ標準を使う（ファイルは消さない）。
- 壊れたファイルは `.bad` に退避して初期値で起動する。Alpha 0.1 の `ring_pinky_assist.prototype.json` が同じフォルダーにあれば D・L・開き側だけを引き継ぎ、チェックは引き継がない。
- 例と期待結果: `alpha/vectors/settings_v1.json`。
- 画面は 1 つだけ（0.2A）。設定を読む前に名前付きミューテックス `Local\RoyPinkyAlpha02Screen` を取り、最終保存の後に手放す。取れなければ何も読まず書かずに終了する（終了コード 3、通常は案内を表示）。共有メモリの `<名前>GUI` ミューテックスとは別物で、ドライバー未接続でも効く。
- 「自分の設定に更新」は遅延なしでその場で保存し、保存できたら「<指>の自分の設定を保存しました」と表示する。標準に戻しても個人設定は消さない。
- 終了時は OFF を送ってから保存する。保存に失敗したら知らせて終了コード 4（補正は OFF のまま）。
- 試験用 `--test-root <フォルダー>`: 設定はそのフォルダー、共有メモリは試験用の名前だけ、ミューテックスはフォルダーごとの別名、案内表示なし。

## 4. 指ごとの出力条件（画面側）

`出力する ⇔ チェックあり ∧ 基準あり ∧ その手の有効な現在入力 ∧ その手を計測中でない ∧ 保存可能`

- 基準: `base` が personal で互換な個人設定があればそれ、なければ標準。標準がない指は対象外と表示し、補正しない。
- 有効な現在入力: その手の最新 Frame が 350 ms 以内、`gen` が 0 でない、骨 0・1 と指の骨が有限で単位四元数。
- 送る値: `gen`＝その手の最新 Frame の gen、`dead`・`level`・`open`、基準の `o, u, C, sigma`、`target = C + min(0.20 C, 10°)`（0.1 の暫定方式。ゲームの正解値ではない）。
- 全体 OFF・Esc: まず revision 0 の命令を送り、全指のチェックを外し、その後で保存する。
- 外れる時: ドライバーとの接続断（読めない、または 2 秒受信なし）→ 全指のチェックを外す。手の入力が 350 ms 途切れる、または世代が変わる → その手のチェックを外す。画面の送信が 400 ms 止まる → 全指のチェックを外す。古い ON は再送しない。チェックし直せば再開する。
- 表示（数値はドライバー応答だけ）: 「オフ」「入力待ち」「計測中・一時停止」「応答待ち」（応答の revision と gen が今の命令と一致するまで）、「補正中 x.x°」（delta ≥ 0.05°）、「補正オン・変化なし」。

## 5. 任意の校正（約 10 秒、sent 基準）

`alpha_calib.SentCalibrator`。準備 1.5 秒、計測 10 秒。その手の薬指・小指を同時に測り、指ごとに判定する。入力は sent の姿勢（raw は診断だけ）。軸は標準基準の `o_std, u`。

1. 角度: `θ(q) = 2·atan2(sign·⟨d_vec, u⟩, |d_w|)`（°）、`d = o⁻¹ ⊗ q`（d_w < 0 なら d を反転）。`K.split` と driver の `apply` は同じ式。
2. 往復の検出（`assist_calib.detect`）: 指の代表値 s(t) は薬指 18・19、小指 23・24 の θ の平均。s の 10・90 百分位 p10・p90、幅 R＝p90−p10 が 5° 未満なら「開閉不足」。開き帯 s ≤ p10+0.2R、握り帯 s ≥ p90−0.2R に 100 ms 以上とどまる区間を端点とし、開→握→開を 1 往復とする。100 ms を超える欠落、世代の変化、骨の異常で区切る。
3. 端点: 各端点区間の後半だけ（平滑化の遅れを除く）。往復 k の振幅 a_k＝中央値(握り端の s)−中央値(開き端の s)。a の中央値 m に対して |a_k−m| > 0.2m、または開き端が中央値から 0.2m より離れた往復を外す。残りが 3 往復未満なら「繰り返し不良」。
4. 関節ごと: `o_j` = 各開き端（残った往復の開き端と最後の開き端）の代表四元数（`analyze.center`: 最初の四元数に符号をそろえ、成分ごとの中央値を正規化）を、さらに同じ方法でまとめたもの。`u_j` は標準のまま。θ を `o_j, u_j` で計り直し、`C_j` = 中央値(握り端の代表値) − 中央値(開き端の代表値)、`sigma_j` = max(0.25, 1.4826 × max(開き端の MAD, 握り端の MAD))。握り端が標準の開き基準から開き端より遠くなければ「上下反転」、C < 5° で「関節の開閉幅不足」、C/sigma < 8 で「ノイズに対して開閉が小さい」、最後の開き端の戻りが 0.2m を超えれば「開放の再現不良」。いずれかなら更新しない。driver が受け付ける範囲（5 ≤ C < 150、0 < sigma ≤ 180、target ≤ 180、単位四元数）も確認する。
5. 診断: 関節ごとの raw と sent の端点差の最大値 `raw_gap`（判定には使わない）。
6. 結果の扱い: 計測中はその手の出力を止める。終了後は最新のチェックに従う。結果は指ごとに「自分の設定に更新」「前回の設定を維持」「標準を使用」から選ぶ。選ぶまでは今の基準のまま。D・L は変えない。表示は付け根の関節（薬指 17、小指 22）の「握り幅 C 旧 → 新」と「握り側の遊び 0.16·D/100·C 旧 → 新」。

入出力例: `alpha/vectors/calibration_v1.json`（合成。通常、sent の端点ずれ＋外れ往復、動きなし、上下反転の 4 例）。各例は `axis`、`frames[{t, sent{j:[w,x,y,z]}, raw{...}}]`、`expected{ok, why, cycles, used, release, raw_gap, o, C, sigma, target}`。他の骨は単位姿勢、フレームは 1 つずつ時刻順に与え、計測は t=0 に開始する。許容差 1e-9。

## 6. 標準基準 `alpha/standard_v1.json`

版 `roy-frame_controller-R1-standard-v1`。左右・指ごとに関節 3 つの `o`（開き基準）・`u`（屈曲軸）・`C`（標準可動幅）・`sigma`。開発時に各手の記録 1 テイクから作った（`alpha_standard_build.py`）。`u` は開いた保持→握った保持の回転軸、`C` は握った保持と開いた保持の θ の中央値の差、`sigma` は保持内のばらつき。右から左への転用、合成軸、固定角度はない。同じ手の別テイクで、開いた保持が 0 付近、握った保持が正（向き）、握った後の開いた保持が 0 に戻る（解除）こと、D25・L50 で開いた保持の追加屈曲が 0°、握った保持で非ゼロになることを確認した。ファイルに記録本体・個人の設定・識別子は含まない。Roy 以外の機種、R0 は対応をうたわない。

## 7. ドライバーの補正（参考、C++ のまま）

各関節 θ（§5.1）について、`a = 0.0004·open·C`、`b = 0.0016·D·C`、`n = 2·sigma`、`T = target`。

- `0 < θ < 3a` なら `x = max(0, 1.5(θ−a))`、`C−3b < θ < C` なら `x = C − max(0, 1.5(C−θ−b))`、それ以外 `x = θ`。
- `T − C > n` の時 `add = fade((x−n)/n) · min(max(0, T−x), max(0, x)·clamp(T/C−1, 0, 1)) · fade((x/C−0.2)/0.4)`、さらに `add ≤ 2.5·max(0, x − min(0.4C, 0.2T))`。`fade` は 0〜1 に切ったスムーズステップ。
- 変化量 `clamp((x−θ) + 0.01·L·add, −10°, +10°)`。結果は `q ⊗ twist(u, 変化量)` で元の揺れを保つ。実回転が 10° を超える、値が不正なら素通し。
- 入出力例: `alpha/vectors/bend_v1.json`（C++ の `alpha_test.exe bend` の出力、136 例）。

## 8. 検証

```powershell
python -B alpha_vectors.py check
python -B -m unittest test_alpha_session test_alpha_gui test_alpha_e2e test_alpha_vectors
```

C# 移植後は `calibration_v1.json` の各例を同じ順で与え、`expected` と 1e-9 以内で一致すること、`settings_v1.json` の各例で出力対象の指が一致することを確かめる。
