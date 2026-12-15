# Roy Finger Tracking Research

[English](README.md) · [研究記録と訂正](reports/README.md) · [現行仕様](pinky-lab/alpha/SPEC_ALPHA_0_2.md) · [研究への参加](CONTRIBUTING.md)

手が小さく、普段の力で握っても仮想の薬指や小指が開いたままになる。この問題を Steam Frame の Roy コントローラーで調べています。目標は、無理に握り込まずにグーや指さしができて、物を離すときには自然に手が開くことです。

**研究用ソース公開版 · Windows x64 · Alpha 0.2A**
日常利用向けの [Roy Controller Finger Smoother](https://github.com/ShigemoriYuuya/roy-controller-finger-smoother) とは別に開発し、検証できた機能の統合を目指しています。この研究リポジトリではソースのみを配布しています。

**実機で試したい方へ**　研究の一部を [Finger Smoother の Roy Assist プレビュー版](https://github.com/ShigemoriYuuya/roy-controller-finger-smoother/releases/tag/preview-1.1.0-1) に統合しました。普通に握ったときの小指や薬指の反応、開きやすさについて、[感想をお聞かせください](https://github.com/ShigemoriYuuya/roy-controller-finger-smoother/issues/new?title=%5BRoy%20Assist%5D%20)。変化がなかったという報告も歓迎です。

## AI による開発について

作者が仕様の決定、実機の操作、使い心地の評価を担当し、**プログラミングは全面的に AI に依存しています。** [Claude](https://github.com/claude) は主に実装・解析・試験・報告を、[OpenAI Codex](https://github.com/codex) は設計・レビュー・試作実装・統合・公開準備を担当しました。独立した検証、誤りの指摘、改善案を歓迎します。

## 仕組みと現在の結果

平滑化後の骨から曲げを取り出し、左右の薬指と小指を個別に補正します。デッドゾーンと補正の強さを別々に設定できます。標準の基準で始められ、約 10 秒の開閉で自分の手に合わせることもできます。対象は R1 の関節 17～19 と 22～24。変化は 1 関節 ±10° までです。

初回の実機試験では右小指の変化が最大 7.064°、ほかの 3 指の補正差分は 0° でした。作者はもともとジェスチャーに困っておらず、体感差を判別できませんでした。握りが届きにくい人にどの程度有効かは今後の検証課題です。

## ヘッドセットなしで試す

Python 3.12 と Tk を用意し、PowerShell で次を実行します。

```powershell
cd pinky-lab
python -B -m unittest test_alpha_session test_alpha_gui test_alpha_vectors
python -B alpha_vectors.py check
```

C++ を含めるには Git と Visual Studio 2022 の x64 C++ ツール、Windows SDK、CMake が必要です。初回は依存ファイルを取得します。以下の試験は専用の通信領域を使い、ドライバー登録や SteamVR の起動は行いません。

```powershell
python -B build_alpha.py
python -B -m unittest test_alpha_session test_alpha_gui test_alpha_e2e test_alpha_vectors
python -B alpha_vectors.py check
```

**実機利用上の注意**　Alpha は通常版の平滑化を含む置き換えドライバーです。二重登録しないでください。全体 OFF でも平滑化は継続します。通常版に戻すには SteamVR を停止して登録を復旧します。最新候補の実機試験は未完了です。[既知の問題](reports/README.md#current-limitations)も確認してください。

## 研究を読む

- [基礎設計](pinky-lab/DESIGN.md) と [校正設計](pinky-lab/CALIBRATION.md) は初期の仮説や比較案を含みます。現行処理は [Alpha 仕様](pinky-lab/alpha/SPEC_ALPHA_0_2.md) を参照してください。
- [研究記録](reports/README.md) には不採用の方式、訂正、未解決問題も掲載しています。[検証データ](pinky-lab/alpha/vectors) は合成入力です。
- [旧試作](legacy) は比較用です。現行ビルドでは使いません。
- コードは MIT、独自研究文書は CC BY 4.0、指定の合成データは CC0 1.0 です。[適用範囲](LICENSING.md) と [第三者表示](THIRD_PARTY_NOTICES.md) を参照してください。
