# Research notebook / 研究記録

[Project](../README.md) · [日本語](../README.ja.md) · [Current specification](../pinky-lab/alpha/SPEC_ALPHA_0_2.md)

These Japanese reports document successive experiments. They preserve negative results and corrections. References to local evidence numbers, development revisions and recordings are historical. We publish the [analysis scripts](evidence) and [synthetic vectors](../pinky-lab/alpha/vectors) separately. Most historical measurements came from one tester. Raw recordings are unavailable, so the published fixtures cannot independently reproduce all measured statistics.

## Reading order

| Question | Evidence and revisions |
|---|---|
| What can be observed without changing output? | [01 Probe design](OPUS_5_5_01_PHASE0_READY.md) · [01A Fixes](OPUS_5_5_01A_PHASE0_FIXES.md) |
| Do controlled changes to the little finger reach gesture detection? | [02 First observations](OPUS_5_5_02_PHASE0_RESULTS.md) · [02B Replication](OPUS_5_5_02B_REPLICATION.md) |
| Can auxiliary bones be reconstructed from a fingertip? | [02A Hypotheses](OPUS_5_5_02A_OFFLINE.md) · [02A1 Corrections](OPUS_5_5_02A1_PRECHECK.md) · [02C Jump analysis](OPUS_5_5_02C_OFFLINE.md) |
| How reliable is the grip reference? | [02D Independent grip](OPUS_5_5_02D_PRECHECK.md) · [02E Causal estimates](OPUS_5_5_02E_OFFLINE.md) · [02F Prototype and corrections](OPUS_5_5_02F_OFFLINE_PROTOTYPE.md) |
| Can a stronger grip still release cleanly? | [02G Calibration UI](OPUS_5_5_02G_CALIBRATION_UI.md) · [02H Grip and release](OPUS_5_5_02H_GRIP_RELEASE.md) · [02I Capture](OPUS_5_5_02I_RELEASE_AND_CAPTURE.md) |
| Which measurements support a preview? | [02J Calibration](OPUS_5_5_02J_CALIBRATION_OBSERVATION.md) · [02K Readiness](OPUS_5_5_02K_PREVIEW_READINESS.md) · [02K1 Follow-up](OPUS_5_5_02K1_DEVICE_FOLLOWUP.md) |
| How should reference poses be validated? | [02L Offline preview](OPUS_5_5_02L_OFFLINE_PREVIEW.md) · [02L1 Reference reader](OPUS_5_5_02L1_REFERENCE_READY.md) |

## 訂正と解釈

- 初期の開閉再生試験では、同じ実際の姿勢で小指だけを変えると、ゲーム内で RockNRoll と FingerPoint が切り替わった。これは経路の確認であり、日常的な握りでの成功率は別に調べる必要がある。
- 02A の近傍探索は 02A1 で訂正した。位置と回転がともに基準内だったのは R0 で 6/8、R1 で 2/8。完全一致と近似姿勢を区別する。90° を超えた 82 件のうち直後の 3 サンプルがそろったのは 73 件。
- 02E の集計は 02F 第 8 節の訂正も参照する。急変後の情報を使う分類はリアルタイム推定の性能として扱えない。補正前の平滑化済み Aux を維持する現方式にも指先との整合が未検証という制約がある。
- 02J の端点は 02K1 の訂正を優先する。関節ごとの安定性と、VRChat 上で握りが成立するかを分けて評価する。

## Alpha observations

In Alpha 0.1, enabling only the right little finger at D25 L50 produced a maximum reported change of 7.064° in 446 right-hand samples. The other monitored fingers stayed unchanged. After global OFF, all observed deltas were zero in 46 left-hand and 50 right-hand samples.

Alpha 0.2 introduced a standard reference for each finger and optional personal calibration based on the smoothed signal. All four fingers produced estimates on the original tester. The left ring base joint measured 52° against an 85° standard. One device session ended with an empty personal profile. A stale second window could reproduce that outcome offline, but the original cause is unknown.

Alpha 0.2A added a single-window lock and immediate saving. Synthetic tests retained the personal entry after returning to the standard reference. This snapshot includes the research build and regression fixtures.

## Current limitations

- No demonstration yet of improved gesture success in users who have trouble closing their hands.
- The included standard is based on one person's movements. The target bend and ±10° cap are provisional.
- A temporary settings read error can be followed by a write of defaults. Keep personal data backed up. Never point test tools at a real settings directory.
- The latest candidate still needs a hardware check covering calibration, persistence, release behavior and restoration. The older Phase 0 probe can replay poses into other VR applications. Use the offline tests for development.

## 次の研究課題

個人の開閉幅が標準より小さい場合、同じ強さでも握りの成功率は上がるか。浅い握りや開放時の誤認識は増えないか。補正後の指先と Aux のずれを独立に評価できるか。比較条件と結果の書き方は [参加方法](../CONTRIBUTING.md) を参照してください。
