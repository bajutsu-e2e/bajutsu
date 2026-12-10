[English](BE-0572-webcam-evidence.md) · **日本語**

# BE-0572 — 外付けWebカメラの映像を、ステップと同期した証跡として記録する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0572](BE-0572-webcam-evidence-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0572") |
| 実装 PR | [#2920](https://github.com/bajutsu-e2e/bajutsu/pull/2920) |
| トピック | Verification & coverage |
| 関連 | [BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning-ja.md), [BE-0164](../BE-0164-config-aware-environment-installer/BE-0164-config-aware-environment-installer-ja.md), [BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync-ja.md), [BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording-ja.md), [BE-0412](../BE-0412-video-start-confirmation-signal/BE-0412-video-start-confirmation-signal-ja.md), [BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution-ja.md), [BE-0442](../BE-0442-report-video-expand/BE-0442-report-video-expand-ja.md), [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md), [BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result-ja.md) |
<!-- /BE-METADATA -->

## はじめに

この項目は、区間証跡の新しい種類として `webcam` を追加します。Mac 上で実行した run は、接続された1台のWebカメラをシナリオ全体にわたって録画します。映像は画面の `video` の隣に保存されます。

`report.html` は、この映像を画面録画の隣の専用パネルに表示します。再生操作は1組で、2つのプレイヤーを同時に動かします。ステップをクリックすると、両方のプレイヤーがそのステップへシークします。

Webカメラが映すのは、アプリの画面には出ない現実の世界、つまりアプリが働きかける先です。`http` ステップでロボットアームを動かすシナリオは、アームが動いたことを映像で残せます。カメラが提供するのは証跡であり、合否ではありません。合否は、[`concepts`](../../docs/concepts.md) が定めるとおり、決定論的なアサーションだけで決まります。

## 動機

物理的な機器を制御するシナリオは、リクエストを送る前半と、機器が動く後半からなります。Bajutsu が現在記録するのは前半です。`video` 種別がアプリの画面を撮り、マニフェストが各ステップを記録します。後半を記録する手段はありません。run が緑になっても、レビュー担当者はアームが動いたかどうかを判断できません。画面録画からわかるのは、リクエストが返ったことだけです。

回避策は3つありますが、どれも要件に合いません。

- **手で立てかけたスマートフォン**：映像とステップの対応がない。レビュー担当者は、ステップが走った瞬間を探して映像を送り続ける。
- **`hooks` の `ffmpeg` コマンド**：[BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md) は、`hooks` の各コマンドが終わるまで待つ。`beforeScenario` のコマンドは切り離した録画プロセスを起動でき、`afterScenario` のコマンドはそれを止められる。それでも、映像はレポートが示す run の成果物にならない。最初のフレームがいつ届いたかも、Bajutsu は把握できない。
- **別の録画ツール**：映像が run ディレクトリの外に残る。時計もステップのタイムスタンプとは無関係である。

3つに共通する欠点は、映像の中での各ステップの位置が失われることです。[BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync-ja.md) と [BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording-ja.md) は、画面録画についてこの問題を解決しました。各ステップを、録画の確認済みの開始時刻に、絶対的な実時間で結び付けています。この項目は、同じ結び付けを2本目の録画に適用します。

**出荷後に確かめる成果**は次のとおりです。`http` ステップでロボットアームを動かし、`webcam` を要求するシナリオを考えます。その `report.html` を開くと、画面録画の隣にWebカメラのパネルがあります。アームへ指令を出すステップをクリックすると、両方のプレイヤーがそのステップへシークします。Webカメラのパネルでは、シーク位置から1秒以内にアームが動き始めます。シナリオに `hooks` コマンドや録画スクリプトは要りません。

## 詳細設計

設計は6つの単位からなります。単位1から4が録画とレポートのパネルを作ります。単位5と6は、不適切な環境から run を守り、ドキュメントを最新に保ちます。

### 1. 設定

カメラは1台のマシンにつながる物理的な機器で、名前はマシンごとに異なります。設定は、装置のマシンだけが走らせるターゲットの `targets.<name>.evidence` に置きます。チーム全体で共有する `defaults.evidence` には置きません。ターゲットは1つのアプリであり、`platform`、`subject`、`runsOn`、`driver` を宣言します。そこで、装置のターゲットはテンプレート経由でそのブロックを受け取り、カメラだけを加えます。

```yaml
templates:
  shop-web:
    platform: web
    subject: { url: "http://127.0.0.1:8787/index.html" }
    runsOn: { browser: { kind: [chromium] } }
    driver: { headless: true }
targets:
  shop:
    extends: shop-web
  shop-rig:
    extends: shop-web
    evidence:
      capture: [screenshot.after, elements, actionLog, video, webcam]
      webcam:
        device: "FaceTime HD Camera"
        size: 1280x720
        fps: 30
```

別のターゲットで走るシナリオは、`webcam` を要求しません。カメラのないマシン（同僚のノート PC や CI のランナー）でも、そのシナリオは走ります。カメラが要るのは、装置のターゲットに対する run だけです。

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
- **停止**：シンクが `SIGINT` を送り、ファイルが閉じるのを待つ。プロセスを強制終了すると、インデックス（moov アトム）のない mp4 になり、再生できなくなる。
- **エンコード**：mp4 コンテナの H.264。画面録画を再生できるブラウザなら、レポートの `<video>` 要素でも再生できる。

### 3. 時刻の基準

結果に `webcam_anchor_s` を加えます。Webカメラの最初のフレームの絶対的な実時間です。`video_anchor_s` と対になります。録画が終わったクリップの長さが起点を決める方法は [BE-0412](../BE-0412-video-start-confirmation-signal/BE-0412-video-start-confirmation-signal-ja.md) が定め、確認済みの最初のフレームを代わりに使う方法は [BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync-ja.md) が定めています。

`Interval.stop()` は現在、`video` 種別に限って、この起点を測ります。この項目は測定を `webcam` に広げます。広げなければ、Webカメラは確認済みの最初のフレームに頼り、長さから測る起点を得られません。

2本の録画は始まる時刻が違うので、基準値はそれぞれが持ちます。レポートが開始時刻の一致を仮定することはありません。

### 4. レポートのパネル

[BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution-ja.md) は、シナリオ全体にわたる複数の録画を、すでに歩調を合わせて動かしています。レポートは各録画に、先頭の録画に対する小さなオフセットを持たせます。`report.js` の `syncSiblings()` は、再生、一時停止、シークでプレイヤーを揃えます。この項目はその仕組みを再利用し、2本目の同期経路を作りません。

- **グループへの参加**：結果の録画を列挙する関数が、Webカメラのクリップを加える。オフセットは、ほかの録画と同じく、`webcam_anchor_s` から求める。Webカメラはステップ行を持たない。行をクリックすると、その行を持つ録画がシークする。続いて `syncSiblings()` が、オフセットを通じてWebカメラを同じ瞬間へ運ぶ。行の割り当てで、Webカメラのプレイヤーを主ターゲットのプレイヤーとして数えてはならない。
- **パネル**：Webカメラは、画面録画の隣の別のパネルに描く。ステップ行の `data-t` は、そのターゲットの画面録画上の位置のままとする。クリックはその録画をシークし、グループがそれに従う。
- **再生**：既存の再生、一時停止、スクラブの操作がグループを動かす。ずれの扱いも `syncSiblings()` の既存の規則に従う。
- **録画がない場合**：Webカメラの録画がないシナリオは、パネルを描かない。起点が、クリップ自身の長さからも確認済みの最初のフレームからも得られない場合は、位置合わせが概算であることを示す注記を付けてパネルを描く。

[BE-0442](../BE-0442-report-video-expand/BE-0442-report-video-expand-ja.md) は、ステップ一覧の隣で録画を拡大します。その拡大表示では、2つのプレイヤーを並べて見せます。

### 5. 事前検査とエラー処理

環境に不備があれば、run を始める前に止めます。求めた映像がない run では、その映像が答えるはずの問いに答えられないからです。

- macOS 以外で `webcam` を要求すると、プラットフォーム名を挙げたエラーで run が止まる。
- `ffmpeg` がなければ、そのツール名を挙げたエラーで run が止まる。
- macOS のカメラ許可がなければ、許可の名前を挙げたエラーで run が止まる。
- 設定が `webcam` を要求していれば、`bajutsu doctor` が同じ3つの条件を検査する。[BE-0164](../BE-0164-config-aware-environment-installer/BE-0164-config-aware-environment-installer-ja.md) は `ffmpeg` を導入できる。

シナリオの途中で録画が壊れたときは、結果に「取得をスキップした」記録を理由つきで残します。画面録画が失われたときと同じで、合格した run にも残ります。

開始が確認できなかった場合は、[BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result-ja.md) が赤い結果について定める注記も付きます。判定を決めるのはアサーションだけです。証跡は判定を説明するもので、決めるものではありません。

### 6. ドキュメントとプライバシー

[`docs/guides/evidence.md`](../../docs/guides/evidence.md) に新しい種別と対応プラットフォームを書き足します。`evidence.webcam` のキー、型、デフォルト値の行は、設定モデルから [`docs/reference/generated/config.md`](../../docs/reference/generated/config.md) に入ります。このページは `make docs-reference` が再生成します。[`docs/reference/config.md`](../../docs/reference/config.md) に足すのは、表では述べられないことだけです。装置のターゲットに `webcam` を置くことも述べます。デバイス名が1台のマシンに固有だからです。

Webカメラは、機器に加えて、人や部屋を映すことがあります。証跡のガイドがスクリーンショットと動画について述べているとおり、マスキングは映像のピクセルには及びません。ガイドに `webcam` についての同じ文を加えます。[BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning-ja.md) の警告にも、新しい種別を加えます。

### 対象外

- Linux と Windows の取得：この項目が実装する入力は `avfoundation` に限る。別の入力は単位2の関数に分岐を1つ足せば済み、レポートは変わらない。
- 複数台のカメラ
- 音声
- 映像の解析：`triage` でモデルが映像を読む案は将来ありうるが、別の項目の話である。

## 検討した代替案

**`ffmpeg` を走らせる `hooks` コマンド。** 新しいコードは要りません。それでも2つの理由で足りません。録画した映像は run の成果物の外に残るため、レポートに映せません。最初のフレームの確認もないため、映像をステップに合わせられません。

**iOS、web、Android のドライバーと並ぶカメラドライバー。** ドライバーはデバイスに働きかけ、その要素ツリーを読みます。Webカメラはどちらもしません。観測するだけで、観測は証跡の種別がすでに表現しています。

**Python の OpenCV による取得。** フレーム単位の制御ができます。一方で、コアのインストールに重いネイティブ依存が加わります。`ffmpeg` は単体の外部バイナリで、環境インストーラーが必要に応じて導入できます。

**シナリオ内のカメラステップ。** ステップ単位の録画は、そのステップより前の様子を逃します。シナリオが名指ししないはずの、マシン固有の機器も持ち込みます。

**録画が途中で止まったときに run を終わらせる案。** 証跡のツールが判定を変えることになります。スキップした取得の開示は、記録を残し、判定には触れません。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 1. 設定：`evidence.webcam` のキーと取得トークン `webcam`
- [x] 2. 録画：最初のフレームを確認する `ffmpeg` の `avfoundation` 区間
- [x] 3. 時刻の基準：結果とマニフェストの `webcam_anchor_s`
- [x] 4. レポートのパネル：Webカメラのパネルを、既存の同期再生グループに加える
- [x] 5. 事前検査とエラー処理：プラットフォーム、ツール、許可、`doctor`
- [x] 6. ドキュメントとプライバシー：証跡のガイド、設定リファレンス、[BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning-ja.md) の警告

ログ：

- [#2920](https://github.com/bajutsu-e2e/bajutsu/pull/2920) — 単位 1〜6：`webcam` 区間を端から端まで実装した。設定は、1台のマシンが実行する target の`evidence.webcam`（`device`、`size`、`fps`）に置く。録画は`ffmpeg`の`avfoundation`入力で`webcam.mp4`に書く。開始は最初のフレームで確認し、停止は SIGINT で行う。結果には`webcam_anchor_s`と`webcam_anchor_approximate`を足し、マニフェストのスキーマ版は 30 になった。レポートは、既存の再生グループの中の専用パネルに映像を出す。展開表示では、画面録画の隣に並ぶ。次のいずれかの場合、`run`はフックの前に止まる。ホストが macOS でない。`ffmpeg`がない。カメラ名が何にも一致しないか、複数に一致する。フレームが届かない。`bajutsu doctor`とインストーラの計画も、同じ範囲を扱う。Mac 内蔵カメラで、web デモを1ワーカーで実行したところ、全シナリオにクリップができ、時刻の基準は測定で決まった。ステップを1回クリックすると、2つのプレイヤーが一緒にシークした。`webcam`を要求した run は、1台のカメラが一度に1つのシナリオしか録画できないため、ワーカーを1つに絞る。

## 参考

- [BE-0346](../BE-0346-video-timing-sync/BE-0346-video-timing-sync-ja.md)：ステップを録画の確認済みの開始時刻に結び付ける。
- [BE-0348](../BE-0348-absolute-timestamp-recording/BE-0348-absolute-timestamp-recording-ja.md)：その基準を絶対的な実時間で記録する。
- [BE-0412](../BE-0412-video-start-confirmation-signal/BE-0412-video-start-confirmation-signal-ja.md)：録画が終わったクリップの長さから、録画の起点を決める。
- [BE-0428](../BE-0428-multi-target-scenario-execution/BE-0428-multi-target-scenario-execution-ja.md)：シナリオ全体にわたる録画のグループと、その同期。Webカメラはこれに加わる。
- [BE-0442](../BE-0442-report-video-expand/BE-0442-report-video-expand-ja.md)：ステップパネルと同期する、動画の拡大表示。
- [BE-0491](../BE-0491-target-command-hooks/BE-0491-target-command-hooks-ja.md)：この項目が録画に使わない `hooks` のコマンド。
- [BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result-ja.md)：止まった録画の開始は、赤い結果への注記になり、判定にはならない。
- [BE-0151](../BE-0151-screenshot-secret-capture-warning/BE-0151-screenshot-secret-capture-warning-ja.md)：新しい種別を加える、画面上の秘密情報への警告。
- [BE-0164](../BE-0164-config-aware-environment-installer/BE-0164-config-aware-environment-installer-ja.md)：`ffmpeg` を導入できるインストーラー。
- [`docs/guides/evidence.md`](../../docs/guides/evidence.md)：現在出荷されている証跡の種別。
