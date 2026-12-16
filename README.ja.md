# Roy Finger Tracking Research

[English](README.md) · [研究記録と訂正](reports/README.md) · [現行仕様](pinky-lab/alpha/SPEC_ALPHA_0_2.md)

## Roy Assist（小指・薬指の補正）の開発を終了します

2026年12月16日

[Valve の SteamOS 0.5.12 Beta for Steam Frame 更新情報](https://store.steampowered.com/news/app/4165890/view/687524885344290655)によると、コントローラーのファームウェアで、静電容量センサーの信号を処理するフィルターが改善されました。指の可動域をより広く使えるようになり、開ききる直前や閉じきる直前で指の姿勢が止まってしまうケースが減りました。

もともと私の環境では純正のトラッキングに大きな不満はありませんでしたが、今回の更新後は、指の動きを驚くほど正確に拾ってくれると感じました。手の大きさや握り方による違いはあると思いますが、私自身は小指の追加補正を続ける必要を感じなくなりました。ここで Roy Assist の開発とテスター募集を終了します。

**今後は [Roy Controller Finger Smoother](https://github.com/ShigemoriYuuya/roy-controller-finger-smoother) に絞り、指の細かな揺れを抑える機能や使い勝手を引き続き改善します。** 現行の安定版は [v1.0.3](https://github.com/ShigemoriYuuya/roy-controller-finger-smoother/releases/tag/v1.0.3) です。

研究や試作に関心を寄せてくださった皆さん、ありがとうございました。これまでのコードと研究記録は、今後の参考にできるよう残します。

### プレビュー版をお使いの方へ

新規導入はお勧めしません。すでに切り替えた方は、**展開先を削除する前に** [通常版に戻す手順](https://github.com/ShigemoriYuuya/roy-controller-finger-smoother/blob/preview-1.1.0-1/release/START.md#通常版に戻す) に従ってください。試験版の自動起動を解除し、Roy Assist・VRChat・SteamVR を終了して、切り替えに使った元のフォルダーで下記を実行します。

~~~powershell
.\Switch.ps1 Restore
~~~

復旧の確認後、通常版の自動起動を以前の設定に戻してください。復旧に必要な local-recovery は元の環境専用です。ZIP を再ダウンロードしても再作成されません。

---

## 以下は開発当時の記録です。参加募集は終了しました。

手が小さく、普段の力で握っても仮想の薬指や小指が開いたままになる。この問題を Steam Frame の Roy コントローラーで調べています。目標は、無理に握り込まずにグーや指さしができて、物を離すときには自然に手が開くことです。

**研究用ソース公開版 · Windows x64 · Alpha 0.2A**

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
