[English](BE-0563-runner-github-release.md) · **日本語**

# BE-0563 — iOS と Android の Runner を 1 つの GitHub Release で配布する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0563](BE-0563-runner-github-release-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0563") |
| 実装 PR | [#2795](https://github.com/bajutsu-e2e/bajutsu/pull/2795)（単位 1、2）、[#2797](https://github.com/bajutsu-e2e/bajutsu/pull/2797)（単位 3、4、5）、[#2801](https://github.com/bajutsu-e2e/bajutsu/pull/2801)（単位 6）、[#2811](https://github.com/bajutsu-e2e/bajutsu/pull/2811)（iOS の起動期限）、[#2816](https://github.com/bajutsu-e2e/bajutsu/pull/2816)（単位 6、7）、[#2817](https://github.com/bajutsu-e2e/bajutsu/pull/2817)（ダウンロード版の実行）、[#2842](https://github.com/bajutsu-e2e/bajutsu/pull/2842)（タグ形式） |
| トピック | CI / build infrastructure |
<!-- /BE-METADATA -->

## はじめに

iOS と Android のビルド済み Runner を、1 つの GitHub Release にまとめて公開します。Runner は端末上で
動くプログラムです。Bajutsu はこれを経由してアプリを操作します。どちらかの Runner への変更が `main` へ
マージされると、ワークフローが新しい Release を作ります。利用者はアーカイブを展開し、設定で
指定します。

| プラットフォーム | Runner | 設定キー |
|---|---|---|
| iOS Simulator | XCUITest のテストバンドル | `driver.runner.testRunner`（既存） |
| Android | 常駐 UI Automator サーバー（アプリ 2 つ） | `driver.runner.apkDir`（新規） |

## 動機

現在の利用者は、このリポジトリをチェックアウトして Runner を自分でビルドしなければなりません。
iOS のビルドには Xcode と XcodeGen（Xcode のプロジェクトファイルを生成するツール）が必要です。
Android のビルドには Android の Software Development Kit（SDK）と Gradle が必要です。どちらの
Runner もテスト対象のアプリに依存しません。どの利用者も、同じ入力のビルドを繰り返しています。

iOS の Runner は、Bajutsu のパッケージに同梱できます
（[BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner-ja.md)）。しかし、
リポジトリにはリリース用のワークフローと GitHub Release がありません。そのため、Runner を同梱したパッケージは利用者に
届いていません。Android はさらに制約が強く、Bajutsu が Android Package Kit（APK）形式の 2 つのアプリを探すのはチェックアウトのビルド出力先
だけです。

変更後は、Runner の変更をマージすると Releases ページに新しい項目が現れます。利用者は Runner を
ビルドせずに、どちらのプラットフォームでもシナリオを実行できます。

## 詳細設計

作業は、互換性チェック、Android 向けの設定キー、リリース用ワークフローの 3 つです。

### Bajutsu と Runner の互換性チェック

ダウンロードした Runner は、利用者の Bajutsu と異なるコミットから作られている場合があります。
Bajutsu と Runner はローカルの HTTP で通信します。現在は、両者の仕様が合うかを確認していません。

プラットフォームごとにプロトコル番号を設けます。両者の互換性が失われる変更で増やす整数です。

| 側 | 番号の置き場所 |
|---|---|
| Bajutsu | プラットフォームごとの定数 |
| iOS Runner | `GET /health` の応答に追加する `protocol` フィールド |
| Android サーバー | 同じフィールドを返す `GET /health` を新設 |

Bajutsu は Runner の準備完了時に番号を一度読み、完全一致を求めます。番号が違うか返ってこない場合は、
実行を止めます。エラーには両方の番号を示し、Runner の再ビルドか、対応する版の取得を案内します。

このチェックは、ダウンロードした Runner と手元でビルドした Runner の両方に適用します。Android では、
不一致を `uiautomator dump` への切り替えで回避しません。`BAJUTSU_ADB_RESIDENT=0` を指定すれば、
常駐サーバーは引き続き無効にできます。

番号は、高速ゲートで次の 2 点を確認します。

- iOS は Python と Swift の定数が、Android は Python と Kotlin の定数が一致すること
- iOS の仕様ファイル `openapi.yaml` のハッシュが、記録した値と一致すること

2 点目により、仕様を編集した人は番号を増やすかを判断することになります。Android には仕様ファイルが
ないため、番号の増やし忘れはレビューで確認します。

### Android Runner の設定キー

`driver.runner.apkDir` には、APK を置いたディレクトリを指定します。必要なファイルは `server-debug.apk` と `server-debug-androidTest.apk` の 2 つです。
相対パスは `testRunner` と同じく設定ファイルを基準に解決します
（[BE-0242](../BE-0242-config-relative-path-resolution/BE-0242-config-relative-path-resolution-ja.md)）。

| 設定 | 動作 |
|---|---|
| `apkDir` 未指定 | 現状どおり（チェックアウトのビルド出力があれば使う） |
| `apkDir` 指定、2 ファイルあり | 指定された 2 つをインストールする |
| `apkDir` 指定、ファイル不足 | 不足しているファイル名を示すエラーで実行を止める |
| `BAJUTSU_ADB_RESIDENT=0` | `apkDir` にかかわらず常駐サーバーを使わない |

ファイル不足で実行を止めるのは、利用者がその Runner を名指ししたからです。画面を読む低速な標準手段の
`uiautomator dump` へ黙って切り替えると、指定の誤りに気付けません。

### 起動条件

ワークフロー `.github/workflows/runner-release.yml` を追加します。Runner のソースに触れる `main` への
push で起動します。

| プラットフォーム | Runner のソース |
|---|---|
| iOS | `Package.swift`、`Package.resolved` |
| iOS | `BajutsuKit/Runner/project.yml`、`BajutsuKit/Runner/Host/`、`BajutsuKit/Runner/Sources/` |
| iOS | `BajutsuKit/Sources/`（`BajutsuKit/Sources/BajutsuKit/` を除く） |
| Android | `BajutsuAndroidUIAutomatorServer/`（Markdown ファイルを除く） |

テスト対象のアプリに組み込むライブラリは、`BajutsuKit/Sources/BajutsuKit/` と `BajutsuAndroid/` です。
どちらの変更でもリリースしません。

iOS の一覧は、[BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner-ja.md) がハッシュを取る `HASH_SOURCE_PATHS` が基準です。ここに `Package.resolved` を
加え、アプリに組み込むライブラリを除きます。`BajutsuKit/Sources/` に Runner の依存先が増えても、
一覧の修正は不要です。

### 更新された Runner だけのビルド

ワークフローは、前回の Runner の Release からソースかビルドツールが変わった Runner をビルドします。
もう一方のアーカイブは、その Release からコピーします。どの Release にも両方のアーカイブがそろいます。

判定は新しいスクリプト `scripts/runner_release.py` が担います。

1. プラットフォームごとに、Runner のソースのハッシュを計算する。
2. タグが `runner-` で始まる最新の Release から `bajutsu-runner-manifest.json` を読む。
3. 現在のジョブの実行環境から、ビルドツールのバージョンを読む。
4. ハッシュかバージョンが違えばビルドし、両方同じならコピーする。

比較する相手は push に含まれるファイルではなく、前回の Release です。たとえば iOS のビルドが失敗し、
次に Android の変更がマージされたとします。iOS のハッシュは違ったままなので、その実行で iOS も
ビルドし直します。

比較するビルドツールのバージョンは次のとおりです。

| プラットフォーム | 比較するバージョン |
|---|---|
| iOS | Xcode のビルド番号、Simulator SDK のバージョン |
| Android | Java Development Kit（JDK）のメジャーバージョン |

GitHub は、実行環境の Xcode を独自の予定で新しくします。比較しないと、コピーしたアーカイブは古い
Xcode のまま残り続けます。Gradle とそのプラグインはソースで固定しているため、比較しません。
バージョンを読むため、Android だけの変更でも macOS のジョブを起動します。

| 状況 | 結果 |
|---|---|
| 以前の Runner の Release がない | 両方をビルドする |
| ハッシュもバージョンもすべて同じ | Release を作らない |
| 以前のアーカイブがない、またはチェックサムが合わない | そのプラットフォームをビルドする |

`main` で `workflow_dispatch` を手動実行する場合は、ビルドし直すプラットフォームを指定します。
実行環境が新しくなっても、ワークフローは自動で起動しません。すぐに作り直すときに使います。

スクリプトは高速ゲートでテストします。1 つ目のテストは、パスフィルタとスクリプトのソース一覧の一致を
確認します。2 つ目は、iOS の一覧を `HASH_SOURCE_PATHS` から導けることの確認です。`Package.resolved` を
加え、`BajutsuKit/Sources/BajutsuKit/` を除いた結果と比べるため、2 つの定義はずれません。

### アーカイブ

アーカイブの名前は `bajutsu-runner-<プラットフォーム>-<コミット日>-<短縮コミット>.zip` にそろえます。
日付とコミットは、ビルドした時点のものです。コピーしたアーカイブは名前を変えないため、1 つの Release
内で 2 つの日付は一致しない場合があります。

| アセット | 中身 |
|---|---|
| `bajutsu-runner-ios-simulator-<日付>-<コミット>.zip` | `.xctestrun`、テストバンドル、`build-info.json` |
| `bajutsu-runner-android-<日付>-<コミット>.zip` | APK 2 つ |

各アーカイブを展開すると、日付とコミットを含まない `bajutsu-runner-<プラットフォーム>/` ができます。
更新しても、利用者の設定に書いたパスは変わりません。

各アーカイブには、名前の末尾に `.sha256` を付けたチェックサムファイルを添えます。アーカイブは
プラットフォームごとの `make` ターゲットで作るため、開発者が手元で再現できます。iOS のターゲットは
`make runner-bundle` を包み、それが書く `build-info.json` を同梱します。iOS のターゲットは、
シンボリックリンクと実行権限を保てる `ditto` を使います。

APK の署名には、ビルドのたびに異なるデバッグ鍵が使われます。Bajutsu はインストール前に古いサーバーを
削除するため、鍵が変わっても更新できます。

Intel Mac はサポートしないため、iOS の Runner は Apple シリコン（`arm64`）向けだけをビルドします。

### 公開前の検証

Runner をビルドしたジョブは、自分のアーカイブを展開し、そのプラットフォームの設定キー（`testRunner` または `apkDir`）経由でシナリオを実行します。
コピーするアーカイブは、ビルドした実行でこの検証を通っています。

| ジョブ | 実行環境 | シナリオ |
|---|---|---|
| iOS | macOS と Simulator | showcase の smoke シナリオ |
| Android | Linux とエミュレーター | `demos/showcase/scenarios/text_entry_android.yaml` |

Android のシナリオは、`adb shell input text` では送れない文字を入力します。この入力には常駐サーバーが
必要です。壊れた APK が `uiautomator dump` 経由で通ってしまうことはありません。

### 公開

最後のジョブが `gh` コマンドで Release を作ります。各プラットフォームのジョブが成功するか、ビルド不要の場合に
実行します。`contents: write` 権限を持つのは、このジョブだけです。

| 項目 | 内容 |
|---|---|
| タグ | `runner-<コミット日>-<短縮コミット>` |
| latest 指定 | 付けない（将来の Bajutsu 本体のリリースに譲る） |
| アセット | 両方のアーカイブ、チェックサム、`bajutsu-runner-manifest.json` |
| 説明文 | 設定キー、プロトコル番号、各プラットフォームがビルドかコピーかの区別 |
| 同じタグがある場合 | その Release を置き換える。ジョブがビルドするのは、プラットフォームに変更があったときだけだから |

マニフェストには、プラットフォームごとにファイル名、ソースのハッシュ、元コミット、ビルドに使ったバージョン情報、
プロトコル番号を記録します。コピーしたアーカイブは、ビルド時の記録を
引き継ぎます。

実行を 1 つの concurrency グループにまとめるため、各実行は完成した前回の Release を読めます。待機中の
実行は、新しい実行に置き換えられます。新しい実行は後のコミットからビルドするため、先の変更も
含まれます。

どちらかのプラットフォームのジョブが通らないと、Release 全体を作りません。もう一方の修正も、
両方が通るまで配布されません。

### ドキュメント

iOS の導入ページと Android サーバーの README に、ダウンロードして使う方法を日英で追加します。設定リファレンスには
`driver.runner.apkDir` を追加します。別の Mac でブラウザからのダウンロードも試します。macOS の
隔離属性で Runner が動かない場合は、解除コマンドも記載します。

### 対象外

- 利用者自身の Apple Developer チームでの署名が必要な、実機の iPhone と iPad 向けの Runner
- Bajutsu による自動ダウンロード
- 複数の Xcode バージョン向けのビルド
- Intel Mac のサポート
- Bajutsu の Python パッケージのリリースと、そのバージョン管理の方式

## 検討した代替案

| 案 | 今回採らない理由 |
|---|---|
| 環境変数で APK の場所を指定 | Runner の設定が 2 か所に分かれる |
| APK をチェックアウトへ手で配置 | チェックアウトが必要なままになる |
| プラットフォームごとの Release | 利用者が 2 つの項目を自分で対応づける |
| Bajutsu が Runner を自動取得 | 実行経路にネットワーク通信と整合性検証が増える |
| Runner 同梱の wheel を添付 | リポジトリにないバージョン管理の方式が必要になる |
| `runner-latest` を上書き | 利用者が過去の Runner に戻れない |
| Xcode ごとのアーカイブ | macOS ジョブの時間が増え、未検証のビルドも配ることになる |
| 毎回両方をビルド | 変わっていない Runner に macOS の時間を使う |
| 更新された側だけを公開 | 利用者がもう一方を過去の Release から探すことになる |
| 選び方の説明だけでチェックしない | 選び間違いが原因のわかりにくいエラーになる |
| 通った側を公開し他方はコピー | `main` より古い Runner が Release に混ざる |
| ビルド直後に公開 | 展開すると壊れるアーカイブが利用者に届きうる |

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 両プラットフォームの互換性チェックとテスト
- [x] 設定キー `driver.runner.apkDir` とテスト
- [x] 両プラットフォームのアーカイブ用ターゲット
- [x] `scripts/runner_release.py` と高速ゲートのテスト
- [x] ワークフロー：起動条件、ビルドと検証の 2 ジョブ、公開ジョブ
- [x] 日英のドキュメントと、ブラウザからのダウンロードの確認
- [x] 最初の Release を Releases ページで確認

ログは次のとおりです。

- [#2795](https://github.com/bajutsu-e2e/bajutsu/pull/2795)：単位 1 と 2 を実装した。両ランナーは `GET /health` でプロトコル番号 1 を返す。ほかの応答では run が停止する。
  ビルド済みの Android ランナーは `driver.runner.apkDir` で指定する。
- [#2797](https://github.com/bajutsu-e2e/bajutsu/pull/2797)：単位 3 から 5 を実装した。アーカイブはプラットフォームごとの `make` ターゲットで作る。
  `scripts/runner_release.py` がビルドするかコピーするかを決め、`runner-release.yml` が両方を公開する。Release はまだない。
- [#2801](https://github.com/bajutsu-e2e/bajutsu/pull/2801)：単位 6 のうち、日英のダウンロード手順を書いた。ブラウザからのダウンロードの確認は最初の Release を待つため、この単位は未完了のままにする。
- [#2811](https://github.com/bajutsu-e2e/bajutsu/pull/2811)：最初の実行は何も公開しなかった。iOS の検証が、コールド起動するランナーを待ちきれなかったためである。
  iOS のジョブは、`ios-e2e.yml` と同じく最大 300 秒待つようにした。
- [#2816](https://github.com/bajutsu-e2e/bajutsu/pull/2816)：単位 6 と 7 を完了した。最初の Release である `runner-20261207-2847d758b-2` は、両方のアーカイブを添えて Releases ページに公開されている。
  ランナーをビルドしていない Mac で、iOS のアーカイブをブラウザからダウンロードした。macOS はアーカイブと展開後のファイルに検疫の属性を付けた。
  属性が付いたままでも、Xcode 27.0 と iOS 27.0 の Simulator でランナーは起動し、プロトコル番号 1 を返した。
  起動には `bajutsu run` ではなく `xcodebuild test-without-building` を使った。借りた Simulator は、Bajutsu が指定できないデバイスセットにあったためである。
  したがって、ブラウザでダウンロードしたランナーを `bajutsu run` で使う経路は未確認である。
  macOS がランナーの実行を止める Mac に備えて、検疫を解除するコマンドの記載は残す。
- [#2817](https://github.com/bajutsu-e2e/bajutsu/pull/2817)：ブラウザでダウンロードしたランナーを使う `bajutsu run` を実行した。Safari でダウンロードした iOS のアーカイブで、検疫の属性を残したまま smoke シナリオが成功した（Xcode 27.0、iOS 27.0 の Simulator）。
  借りた Simulator のデバイスセットを Bajutsu から扱うため、リポジトリ外の一時的な `xcrun` と `xcodebuild` のラッパーを使った。
- [#2842](https://github.com/bajutsu-e2e/bajutsu/pull/2842)：コミットだけでタグが一意になり、最新の Release は `publishedAt` で選ばれるため、タグから run 番号を外した。
  公開済みのコミットを再ビルドすると、2 つ目の Release を作るのではなく、既存の Release を置き換えるようにした。

## 参考

- [BE-0245](../BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server-ja.md)：
  常駐 UI Automator サーバー
- [BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner-ja.md)：同梱の iOS
  Runner と `build-info.json`
- [BE-0456](../BE-0456-runner-device-signing-build/BE-0456-runner-device-signing-build-ja.md)：iOS 実機用の
  署名ビルド
