[English](README.md) · **日本語**

# BajutsuAndroidUIAutomatorServer — 常駐 UI Automator サーバ

BajutsuAndroidUIAutomatorServer は、自己完結した UI Automator インストルメンテーションです。bajutsu は、
このサーバを Android Package Kit（APK）として対象デバイスにインストールします。サーバは、画面の読み取りを
ローカルソケット越しに答えます。実行のあいだは、`UiAutomation` セッションを 1 つだけ生かし続けます。

このサーバの目的は、`adb exec-out uiautomator dump` が呼び出しのたびに払う起動コスト（毎回およそ 2.4 秒、
ツリーの大きさによりません）を取り除くことです。このコストのために、Android の adb バックエンドは iOS より
一桁遅く画面を読みます。ロードマップ項目
[BE-0245](../roadmaps/BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server-ja.md)
を参照してください。

## BajutsuAndroid との違い

[`BajutsuAndroid`](../BajutsuAndroid/) は**アプリ埋め込み型**のライブラリで、BajutsuKit の Android 版です。
対象アプリが Gradle のパス指定で取り込みます。このライブラリは、クリップボード（BE-0233）のように、
プラットフォームがアプリのプロセスからしか公開しない機能への足がかりを、bajutsu に与えます。

このサーバはその逆で、bajutsu 自身がインストールして駆動する**アプリ非依存**のインストルメンテーション
です。Appium の UiAutomator2 サーバと同じ働き方をします。画面（UI）を持たず、どのアプリにも埋め込まれず、
そのとき画面に出ているアプリを読みます。そのため、アプリのビルドには取り込まず、独立した Gradle プロジェクト
として存在します。

## 構成

- サーバは `androidTest` のインストルメンテーションである。`am instrument -w` が、返らない単一のブロッキング
  `@Test`（`ResidentServerTest.serve`）を走らせる。この `@Test` はソケットを開き、インストルメンテーション
  が終了させられるまで応答を続ける。これによって `UiAutomation` セッションが温かいまま保たれる。
- 通信は、ループバック（ポート 6790）に束ねた素の `ServerSocket` の上に手書きした HTTP/1.1 である。HTTP や
  JSON の依存はない。サーバは少数の決まった経路だけに答える。
- `GET /source` は `UiDevice.dumpWindowHierarchy()` の XML を返す。XML の形式は、bajutsu の
  `parse_hierarchy` がすでに解析している `AccessibilityNodeInfoDumper` の形式と同じである。
- `POST /keys` は、フォーカス中の編集可能な欄（パスワード欄を含む）に、キーイベントで文字列を入力する。
  文字列は base64 のリクエスト本文で届く。入力欄のテキスト変更イベントを観測できたときは、応答で知らせる。
  フォーカス中のノードが編集可能でないときは、何も注入せずに `412` を返す。
- `POST /type` は、`adb shell input text` で入力できない文字列を、入力フォーカスを持つ欄に入力する。
  文字列は base64 のリクエスト本文で届き、サーバは `ACTION_SET_TEXT` で設定する。

### Python 側で揃えるウィンドウの差異

`dumpWindowHierarchy()` はすべてのウィンドウをたどります。そのため XML には、SystemUI のステータスバー
（時計、Wi-Fi、電池、通知アイコン、29 ノード）も入ります。プラットフォームの `uiautomator dump` は、
対象ウィンドウに絞ってこれを除いています。アプリの内容は同一です。

`bajutsu.common.backend_cli.adb_resident.narrowed_root` が SystemUI の装飾ウィンドウを取り除きます。
そのため、両方の経路が同じ Element を返します。ロードマップ項目の作業単位 2 が、この等価化を求めています。

`narrowed_root` は、SystemUI のウィンドウを取り除く前に、そこからヘッドアップ通知を読みます。読むのは、
フレームとタイトルと本文です。
adb ドライバは、その結果を使って、操作の点を覆うバナーを操作の前にスワイプで消します
（[BE-0496](../roadmaps/BE-0496-android-heads-up-notification-dismiss/BE-0496-android-heads-up-notification-dismiss-ja.md)）。
`uiautomator dump` のフォールバックはこのウィンドウを運ばないため、バナーのガードにはこのサーバーが必要です。

### Python 側の実装

Python 側は、次の 3 つでこのソケットに届きます。

- `adb forward`
- `fetch_hierarchy` の配線
- デバイスのリース（貸し出し）に結んだライフサイクル

コードは [`bajutsu/common/backend_cli/adb_resident/`](../bajutsu/common/backend_cli/adb_resident/) に
あります。Android の環境クラスが、デバイスのリースに配線しています（BE-0245）。

adb バックエンドは、2 つの APK が見つかるとサーバを使います。APK は、チェックアウトでビルドしたものか、
`driver.runner.apkDir` で指定したものです。`apkDir` を指定せず APK もなければ、`uiautomator dump` で読み取ります。`apkDir` を指定して
APK が欠けていれば、実行は停止します。サーバを
使わない場合は、`BAJUTSU_ADB_RESIDENT=0` を設定します。

## ビルド

```bash
make -C BajutsuAndroidUIAutomatorServer build   # ホスト APK と インストルメンテーション（androidTest）APK
```

このビルドは `make check` に含まれません。Python のゲートは Kotlin をビルドしないからです。ビルドは追跡下の
`./gradlew` を通るので、新しいクローンにシステム側の Gradle は要りません。必要なのは Android の
Software Development Kit（SDK）だけです。

## ビルド済みのサーバをダウンロードする

[runner のリリース](https://github.com/bajutsu-e2e/bajutsu/releases)には、2 つの APK が含まれます。
ダウンロードすれば、Android SDK でのビルドも、このディレクトリのチェックアウトも不要です。runner の
リリースは、タグが `runner-` で始まる GitHub Release です。

アーカイブとチェックサムのファイルは、GitHub のコマンドラインツール `gh` でダウンロードできます。まず、
最新の `runner-` タグを調べます。

```bash
gh release list --repo bajutsu-e2e/bajutsu --limit 100
```

次に、Android の 2 つのファイルを、config ファイルと同じ場所の `runners` ディレクトリへダウンロードします。

```bash
gh release download <tag> --repo bajutsu-e2e/bajutsu --pattern 'bajutsu-runner-android-*' --dir runners
```

2 つのファイルは、ブラウザでリリースのページからもダウンロードできます。アーカイブをチェックサムと照合します。
出力の末尾が `OK` なら、アーカイブは壊れていません。

```bash
(cd runners && shasum -a 256 -c bajutsu-runner-android-<date>-<commit>.zip.sha256)
```

アーカイブを展開します。古いファイルは上書きします。

```bash
unzip -o runners/bajutsu-runner-android-<date>-<commit>.zip -d runners
```

展開したディレクトリを、ターゲットに指定します。相対パスは、config ファイルの場所を起点に解決します。

```yaml
targets:
  my-app:
    platform: android
    subject: { id: com.example.app }
    driver:
      runner: { apkDir: runners/bajutsu-runner-android }
```

サーバと Bajutsu は、同じ[プロトコル番号](../docs/ja/drivers.md#ランナーのプロトコル番号)を話す必要があります。
番号が一致しなければ、実行は停止します。各リリースのノートには、両ランナーのプロトコル番号が載っています。
番号の一致するリリースを選ぶか、Bajutsu を更新してください。`apkDir` の詳細は
[設定リファレンス](../docs/ja/configuration.md#ビルド済みの-android-ランナー)にあります。

## 遅い読み取りの測定

次の手順では、idle にならない画面で 1 回の `GET /source` を測り、時間の内訳を確かめます。もっとも時間が
かかるのは、500 ミリ秒より短い間隔でアクセシビリティイベントを出し続ける画面です。このとき
`UiDevice.waitForIdle()` は上限いっぱいまで待ちます。待ちの予算を導入する前は、この画面の読み取りに
Application Programming Interface（API）レベル 34 のエミュレータで 120.9 秒かかりました。

ビルド済みのサーバー、インストール済みの 2 つの APK、起動済みのエミュレータまたは端末が必要です。Bajutsu
は実行時に APK を自分でインストールするので、Android の実行のあとならインストールは不要です。

1. 時計アプリのストップウォッチのタブを開き、ストップウォッチを開始する。表示は 1 秒に約 10 回更新される。

2. サーバーを起動する。このコマンドは終了しないので、専用の端末で実行する。

   ```bash
   adb shell am instrument -w -e class dev.bajutsu.android.server.ResidentServerTest#serve dev.bajutsu.android.server.test/androidx.test.runner.AndroidJUnitRunner
   ```

3. サーバーのポートを転送する。

   ```bash
   adb forward tcp:6790 tcp:6790
   ```

4. 1 回の読み取りを測る。約 3.6 秒で `200` が返れば、ホストの読み取りの待ち時間 5 秒に予算が収まっている。

   ```bash
   curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' 'http://127.0.0.1:6790/source?budgetMs=3500'
   ```

5. 時間の内訳を読む。`source waits` の行に各段階が並ぶ。

   ```bash
   adb logcat -d -s BajutsuResidentServer:D
   ```

   ```text
   source waits: idle=1074ms dump=2140ms idle=330ms dump=25ms total=3570ms budget=3500ms
   ```

6. 後片付けをする。

   ```bash
   adb forward --remove tcp:6790
   ```

   ```bash
   adb shell am force-stop dev.bajutsu.android.server
   ```

`tests/test_adb_resident_budgets.py` は、端末なしで `make check` のたびに、これらの待ちがホストの待ち時間に
収まることを確かめます。数値そのものは
[`bajutsu/common/backend_cli/adb_resident/budgets.py`](../bajutsu/common/backend_cli/adb_resident/budgets.py)
にあります。
