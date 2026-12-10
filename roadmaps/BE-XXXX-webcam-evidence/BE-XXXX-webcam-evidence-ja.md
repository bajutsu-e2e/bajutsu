[English](BE-XXXX-webcam-evidence.md) · **日本語**

# BE-XXXX — 外付けWebカメラの映像を、ステップと同期した証跡として記録する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-XXXX](BE-XXXX-webcam-evidence-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **承認済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| トピック | Verification & coverage |
| 関連 | [BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning-ja.md), [BE-0164](../BE-0164-config-aware-environment-installer/BE-0164-config-aware-environment-installer-ja.md), [BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync-ja.md), [BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording-ja.md), [BE-0442](../BE-0442-report-video-expand/BE-0442-report-video-expand-ja.md), [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md), [BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result-ja.md) |
<!-- /BE-METADATA -->

## はじめに

この項目は、区間証跡の新しい種類として `webcam` を追加します。Mac 上で実行した run は、接続された1台のWebカメラをシナリオ全体にわたって録画します。映像は画面の `video` の隣に保存されます。

`report.html` は、この映像を画面録画の隣の専用パネルに表示します。再生操作は1組で、2つのプレイヤーを同時に動かします。ステップをクリックすると、両方のプレイヤーがそのステップへシークします。

Webカメラが映すのは、アプリの画面には出ない現実の世界、つまりアプリが働きかける先です。`http` ステップでロボットアームを動かすシナリオは、アームが動いたことを映像で残せます。カメラが提供するのは証跡であり、合否ではありません。合否は、[`concepts`](../../docs/concepts.md) が定めるとおり、決定論的なアサーションだけで決まります。

## 動機

物理的な機器を制御するシナリオには、2つの半分があります。リクエストが送られ、機器が動きます。Bajutsu が今日記録するのは前半です。`video` 種別がアプリの画面を撮り、マニフェストが各ステップを記録します。後半を記録する手段はありません。run が緑になっても、レビュー担当者はアームが動いたかどうかを判断できません。画面録画からわかるのは、リクエストが返ったことだけです。

回避策は3つありますが、どれも要件に合いません。

- **手で立てかけたスマートフォン**：映像とステップの対応がない。レビュー担当者は、ステップが走った瞬間を探して映像を送り続ける。
- **`hooks` の `ffmpeg` コマンド**：[BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) は、`hooks` の各コマンドが終わるまで待つ。ここで録画を始めるにはプロセスを切り離す必要があり、シナリオの終了時に止める手段がない。最初のフレームがいつ届いたかも、Bajutsu は把握できない。
- **別の録画ツール**：映像が run ディレクトリの外に残る。時計もステップのタイムスタンプとは無関係である。

3つに共通する欠点は、映像の中での各ステップの位置が失われることです。[BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync-ja.md) と [BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording-ja.md) は、画面録画についてこの問題を解決しました。各ステップを、録画の確認済みの開始時刻に、絶対的な実時間で結び付けています。この項目は、同じ結び付けを2本目の録画に適用します。

**出荷後に確かめる成果**は次のとおりです。`http` ステップでロボットアームを動かし、`webcam` を要求するシナリオを考えます。その `report.html` を開くと、画面録画の隣にWebカメラのパネルがあります。アームへ指令を出すステップをクリックすると、両方のプレイヤーがそのステップへシークします。Webカメラのパネルでは、シーク位置から1秒以内にアームが動き始めます。シナリオに `hooks` コマンドや録画スクリプトは要りません。

## 詳細設計

設計は6つの単位からなります。単位1から4が録画とレポートのパネルを作ります。単位5と6は、不適切な環境から run を守り、ドキュメントを最新に保ちます。

### 1. 設定

カメラは、テスト対象のアプリではなく、Bajutsu を実行するマシンに属します。設定は、ほかの取得設定の隣にある `evidence` の下に置きます。ターゲットごとの上書きもできます。

```yaml
evidence:
  capture: [screenshot.after, elements, actionLog, video, webcam]
  webcam:
    device: "FaceTime HD Camera"
    size: 1280x720
    fps: 30
```

| キー | 意味 |
|---|---|
| `device` | AVFoundation が一覧に出すカメラ名。`webcam` を要求するときは必須。 |
| `size` | 幅と高さ（ピクセル）。デフォルト値は `1280x720`。 |
| `fps` | 1秒あたりのフレーム数。デフォルト値は `30`。 |

シナリオまたは取得ルールは、`video` と同じように、トークン `webcam` でこの種別を要求します。オーケストレーターは、シナリオ全体にわたる区間種別に `webcam` を加えます。ステップ、ルール、設定のどれから要求されても、シナリオにつき1本の録画が始まります。

`device` の名前に一致するカメラが0台または複数台のときは、run を始める前に止めます。曖昧な一致では、先頭のカメラを選ばずに失敗させます。セレクターにも同じ決定論の規則が働きます。

### 2. 録画

`bajutsu/common/evidence/intervals/` に新しい関数を足します。この関数は `ffmpeg` を起動し、`avfoundation` の入力を読んで `webcam.mp4` を書きます。戻り値は、`start_video` と同じ `Interval` オブジェクトです。以降は、画面録画と同じ経路でシンクがクリップを扱います。

- **開始**：`ffmpeg` が報告する最初のフレームを待つ。その時点が確認済みの開始時刻になる。限られた待ち時間を過ぎても報告がなければ、未確認として扱う。
- **停止**：シンクが `SIGINT` を送り、ファイルが閉じるのを待つ。プロセスを強制終了すると、索引のない mp4 になり、再生できなくなる。
- **エンコード**：mp4 コンテナの H.264。画面録画を再生できるブラウザなら、レポートの `<video>` 要素でも再生できる。

### 3. 時刻の基準

結果に `webcam_anchor_s` を加えます。Webカメラの最初のフレームの絶対的な実時間です。`video_anchor_s` と対になり、BE-0346 の定めに従って確認済みの開始時刻で補正します。レポートは、ステップの `started_at` からこの基準値を引いて、Webカメラをシークする秒数を求めます。

2本の録画は始まる時刻が違うので、基準値はそれぞれが持ちます。レポートが開始時刻の一致を仮定することはありません。

### 4. レポートのパネル

レポートは、Webカメラを画面録画の隣の別のパネルに表示します。ステップ一覧の各行は、すでにオフセットを `data-t` 属性に持っています。[BE-0442](../BE-0442-report-video-expand/BE-0442-report-video-expand-ja.md) は、クリックで動画をシークできるようにしました。この項目は、その両方を拡張します。

- **シーク**：ステップ行をクリックすると、各プレイヤーがシークする。画面録画は `video_anchor_s` を、Webカメラは `webcam_anchor_s` を使う。
- **再生**：再生、一時停止、スクラブの操作が両方のプレイヤーを動かす。Webカメラのプレイヤーは画面録画の時計に従う。1フレームを超えるずれは、次のシークで解消する。
- **録画がない場合**：Webカメラの録画がないシナリオは、パネルを描かない。開始が未確認の場合は、位置合わせが概算であることを示す注記を付けてパネルを描く。

BE-0442 の拡大表示では、2つのプレイヤーを並べて見せます。

### 5. 事前検査とエラー処理

不適切な環境は、run を始める前に止めます。求めた映像がない run では、その映像が答えるはずの問いに答えられないからです。

- macOS 以外で `webcam` を要求すると、プラットフォーム名を挙げたエラーで run が止まる。
- `ffmpeg` がなければ、そのツール名を挙げたエラーで run が止まる。
- macOS のカメラ許可がなければ、許可の名前を挙げたエラーで run が止まる。
- 設定が `webcam` を要求していれば、`bajutsu doctor` が同じ3つの条件を検査する。[BE-0164](../BE-0164-config-aware-environment-installer/BE-0164-config-aware-environment-installer-ja.md) は `ffmpeg` を導入できる。

シナリオの開始後に録画が壊れたときは、[BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result-ja.md) に従います。壊れたことは結果への注記になります。判定を決めるのはアサーションだけです。証跡は判定を説明するもので、決めるものではないからです。

### 6. ドキュメントとプライバシー

[`docs/guides/evidence.md`](../../docs/guides/evidence.md) に新しい種別と対応プラットフォームを書き足します。`docs/reference/config.md` には `evidence.webcam` のキーを書き足します。生成されるページは `make docs-reference` で再生成します。

Webカメラは、機器に加えて、人や部屋を映すことがあります。マスキングはピクセルに届きません。証跡のガイドは、スクリーンショットと動画についても同じ制約を述べています。ガイドに `webcam` についての同じ文を加えます。[BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning-ja.md) の警告にも、新しい種別を加えます。

### 対象外

- Linux と Windows の取得：この項目が実装する入力は `avfoundation` に限る。別の入力は単位2の関数に分岐を1つ足せば済み、レポートは変わらない。
- 複数台のカメラ
- 音声
- 映像の解析：`triage` でモデルが映像を読む案は将来ありうるが、別の項目の話である。

## 検討した代替案

**`ffmpeg` を走らせる `hooks` コマンド。** 新しいコードは要りません。それでも2つの理由で足りません。`hooks` のコマンドは終了まで走り、あとで録画を止める手段がありません。最初のフレームの確認もないため、映像をステップに合わせられません。

**iOS、web、Android のドライバーと並ぶカメラドライバー。** ドライバーはデバイスに働きかけ、その要素ツリーを読みます。Webカメラはどちらもしません。観測するだけで、観測は証跡の種別がすでに表現しています。

**Python の OpenCV による取得。** フレーム単位の制御ができます。一方で、コアのインストールに重いネイティブ依存が加わります。`ffmpeg` は単体の外部バイナリで、環境インストーラーが必要に応じて導入できます。

**シナリオ内のカメラステップ。**

録画を始めるステップは、カメラが温まるまでの待機を必要とします。固定の待機は決定論の規則に反します。録画はシナリオ全体にわたり、ステップを待たせません。

**録画が途中で止まったときに run を終わらせる案。** 証跡のツールが判定を変えることになります。BE-0520 の規則は、注記を残し、判定には触れません。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [ ] 1. 設定：`evidence.webcam` のキーと取得トークン `webcam`
- [ ] 2. 録画：最初のフレームを確認する `ffmpeg` の `avfoundation` 区間
- [ ] 3. 時刻の基準：結果とマニフェストの `webcam_anchor_s`
- [ ] 4. レポートのパネル：同期再生とシークを備えたWebカメラの専用パネル
- [ ] 5. 事前検査とエラー処理：プラットフォーム、ツール、許可、`doctor`
- [ ] 6. ドキュメントとプライバシー：証跡のガイド、設定リファレンス、BE-0151 の警告

## 参考

- [BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync-ja.md)：ステップを録画の確認済みの開始時刻に結び付ける。
- [BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording-ja.md)：その基準を絶対的な実時間で記録する。
- [BE-0442](../BE-0442-report-video-expand/BE-0442-report-video-expand-ja.md)：ステップパネルと同期する、動画の拡大表示。
- [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md)：この項目が録画に使わない `hooks` のコマンド。
- [BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result-ja.md)：止まった録画は注記になり、判定にはならない。
- [BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning-ja.md)：新しい種別を加える、画面上の秘密情報への警告。
- [BE-0164](../BE-0164-config-aware-environment-installer/BE-0164-config-aware-environment-installer-ja.md)：`ffmpeg` を導入できるインストーラー。
- [`docs/guides/evidence.md`](../../docs/guides/evidence.md)：現在出荷されている証跡の種別。
