[English](BE-0583-toolchain-version-capability.md) · **日本語**

# BE-0583 — 機能が要するツールチェインと OS のバージョンで capability を絞る

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0583](BE-0583-toolchain-version-capability-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0583%22) |
| 実装 PR | [#2947](https://github.com/bajutsu-e2e/bajutsu/pull/2947) |
| トピック | ドライバとバックエンドのアーキテクチャ |
<!-- /BE-METADATA -->

## はじめに

capability は、バックエンドが何をできるかを表します。ただし、その機能にどのツールチェインや OS のバージョンが要るかは表しません。`setLocation` と `openUrl` は iOS 16.4 を要し、`setLocation` はさらに Xcode 16.3 以降でビルドしたランナーを要します。Bajutsu がそれを知るのは、ステップが走って失敗したときだけです。Android にも同じ隙間があります。`selectPhotos` とアプリ単位のロケールは API レベル 33 を要します。

本項目は、機能が要するバージョンを capability のモデルに加えます。Mac とランナーのバージョンは、デバイスを使う前に検査します。デバイスのバージョンも、宣言された範囲に対してこの時点で検査します。デバイスそのものへの検査は、プールがデバイスを渡した後に行います。Mac の Xcode と Simulator SDK を読みます。ランナーをビルドした Xcode は、ランナー自身の記録から取ります。デバイスの iOS バージョンと API レベルも読みます。capability ごとの下限は 1 つの表に集めます。この表が、定数やリテラルとして散らばる下限を置き換えます。環境が持たない機能を要するシナリオは、preflight で失敗します。理由には、下限と見つかったバージョンを書きます。

範囲は、iOS の toolchain 表と Android の API レベル表を 1 つの下限表に統合するところまでです。Xcode のバージョンでジョブをワーカーへルーティングする部分は、後続の項目とします。

## 動機

すでにある capability の検査は、別の問いに答えています。preflight の capability 検査（[BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md)）は、ドライバーがその capability を提供するかを問います。ワーカーの capability（[BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md)）は、ホストの OS がそのドライバーを動かせるかを問います。入っているツールがその機能に足りるほど新しいか、という問いに答える検査はありません。

iOS では、隙間が 3 か所に表れています。

- `setLocation` と `openUrl` は、iOS 16.4 未満で実行時に失敗する。`backends.py` のコメントによると、実機用の capability 集合は、その下限を下回っても `setLocation` を広告する。デバイスの iOS バージョンを知る手段がないためである
- ランナーのツールチェインが Swift 6.1 より古いと、`setLocation` はコンパイルごと外れる。原因は `XcuitestElementProvider.swift` の `#if compiler(>=6.1)` である。ランナーは `unsupported` と答える。ドライバーは下限として「Xcode 16.3」を報告する。Mac の Xcode は、ランナーをビルドしたものより新しい場合がある。Mac の Xcode だけでは答えられない
- `bajutsu doctor` は Mac の Xcode と Simulator SDK をすでに読むが、使い道は同梱ランナーとのずれの警告である（[BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner.md)）。preflight にはその値が届かない

Android にも、デバイス軸で同じ隙間があります。フォトピッカー（API 33）とアプリ単位のロケール（API 33）の下限は、別々の定数にあります。ロケールの下限は、`preconditions.py` が宣言済みの `apiLevel` の範囲に照らして検査します（[BE-0478](../BE-0478-android-device-control-parity/BE-0478-android-device-control-parity.md)）。フォトピッカーの下限は、ステップの実行時に検査します。下限は 1 つずつ別々に足されました。検査の場所と時点が、そろっていません。

Android のホスト側ツールを調べた結果、足すべきものはほとんどありませんでした。platform-tools のドキュメントは `adb` を後方互換としています。新しいホスト `adb` を要する機能は `install --incremental` と `pair`（どちらも adb 30 以降）の 2 つで、Bajutsu はどちらも使いません。例外はエミュレータです。API 34 のシステムイメージにはエミュレータ 32 以降が要り、古いエミュレータは新しいイメージを起動できません。

本項目が入ると、次の結果を確かめられます。ランナーが `setLocation` の下限より古い Xcode でビルドされた Mac を考えます。`setLocation` ステップを含むシナリオを `bajutsu run` すると、デバイスを取得する前の preflight で失敗します。理由には、capability の名前、下限、見つかったバージョンを書きます。`apiLevel` が 33 未満を含む Android ターゲットでは、`selectPhotos` ステップを含むシナリオも同じ形で失敗します。こうした機能を要さないシナリオは、これまでどおり動きます。

## 詳細設計

### 3 つのバージョン軸

機能が依存するバージョンは 3 つあります。軸ごとに、出どころと Bajutsu の知れる時点が違います。

| 軸 | 例 | 知れる時点 |
|---|---|---|
| ホストのツールチェイン | Xcode、Simulator SDK | デバイスを選ぶ前 |
| ランナーのビルド | ランナーをビルドした Xcode | デバイスを選ぶ前 |
| デバイスの OS | iOS runtime、Android API レベル | デバイスを選んだ後、または宣言された範囲から |

前の 2 つはデバイスができる前に答えが出るので、`capabilities_for_run` が capability 集合をそれで絞れます。デバイス軸は絞れません。その時点では、デバイスのバージョンを持つ config フィールドがないためです（[BE-0475](../BE-0475-ios-runner-set-location/BE-0475-ios-runner-set-location.md) が同じ限界を記録しています）。そこでデバイス軸は 2 回検査します。config が範囲を宣言していればその範囲に対して、デバイスを取得した後は読み取った事実に対して検査します。

### 単位 1: ツールチェインの事実を読む

純粋な読み取り関数が `ToolchainFacts` を作ります。中身は、Xcode のバージョンとビルド番号、Simulator SDK のバージョンです。`xcodebuild -version` と `xcrun --sdk iphonesimulator --show-sdk-version` を、差し替え可能な実行関数で呼んで解析します。バージョンは `devices/version.py` の `Version` を再利用します。Xcode のないホストでは、推測せずに事実なしを返します。probe はプロセスを 1 つ使います。そこで 1 回の実行は事実を一度だけ読み、`capabilities_for_run` を呼ぶ全員へ渡します。lint（`target_lint.py`）と record（`record/cli.py`）もその関数を呼びます。lint は純粋でなければならないので、どちらも事実を渡さず、何も絞られていない集合を読みます。ツールチェインで絞る capability では、lint が通っても preflight が通るとは予測できなくなります。単位 6 は、この限界を、lint と実行の一致を述べるページに記録します。`doctor` はすでに同じ 2 つのコマンドを呼んでいます（`_host_toolchain`）。この単位は、その probe を capability の層へ移し、`doctor` からも呼べるようにします。

`xcodebuild -version` の出力形式と、ベータ版やリリース候補版の表記は、まだ確認できていません。Mac で実測して両方を確定してから、解析関数を固定します。解析関数のテストには、実測した文字列を使います。

### 単位 2: 下限を 1 つの表にする

表は、capability のトークンごとに、必要な最小バージョンを対応づけます。1 行は、軸の名前を、その軸の最小バージョンへ対応づけます。行が省いた軸には、制約がありません。軸は今のところ Xcode、iOS runtime、Android の API レベルの 3 つです。後続のバックエンドは、全行の列ではなく、行の値として自分の軸を足します。表はデータで、純粋です。設定表（[BE-0467](../BE-0467-environment-specific-settings/BE-0467-environment-specific-settings.md)）と同じく、preflight、実行、`doctor` が同じ表を読みます。

表は、既存の次の下限を引き取ります。

- コメントやメッセージに書かれた、`openUrl` と `setLocation` の iOS 16.4 の下限、`setLocation` の Xcode 16.3 の下限
- `_PHOTO_PICKER_MIN_API`、`APP_LOCALES_MIN_API`（と `preconditions.py` にあるその写し）

ランナーの `#available` と `#if compiler` のガードは、表の対象外です。実行時の最後の備えとして残します。

行は、根拠があるときだけ表に入れます。根拠は、ベンダーの文書か、実機ホストでの測定です。測定の場合は、コメントにその出典を書きます。本項目の調査では、次を確認できました。

- Apple 側の下限: `simctl push`、`privacy`、`keychain`（Xcode 11.4）、`simctl location`（Xcode 14）
- Android エミュレータの下限: API 33 と 34 のイメージ

確認できなかったのは `XCUIDevice.location` の下限です。Apple のドキュメントは iOS 16.4 を示します。コードにある「Xcode 16.3」は、API 自体ではなく、XCUIAutomation フレームワークの移動に由来する可能性があります。そこで単位 2 は、Mac での測定から始めます。測定が終わるまで、`setLocation` の最初の行には、コードが今使っている下限をそのまま置きます。

### 単位 3: ホストのツールチェインとランナーのビルドで絞る

`capabilities_for_run` は、環境が Xcode の下限を満たさない capability を外します。外すだけでは理由が失われます。集合は `frozenset[str]` で、`unsupported()` は理由をすべて自前の要件表から作るので、preflight は足りないトークンの名前しか言えません。そこで絞り込みは、外した capability を、下限と見つかったバージョンとともに、集合とは別に報告します。単位 6 の理由は、この報告から preflight が作ります。検査に使う事実は 2 つです。

- ホストの Xcode。ホスト自身のツールが提供する capability（`simctl` の操作）に使う
- ランナーのビルドツールチェイン。ランナーがコンパイルして持つ capability（`setLocation`）に使う

ランナーのツールチェインは、どのランナーが動くかで決まります。

- 最新の同梱ランナー（wheel のインストール、またはソースと一致する同梱物を持つ checkout）は、`build-info.json` を持つ。`make runner-bundle` が Xcode と SDK を書き込む
- checkout で古くなった同梱ランナーは、実行前に Mac の Xcode でビルドし直される。ツールチェインは `build-info.json` の記録ではなく、その Xcode になる。両者は、`doctor` がすでに行う古さの検査で見分ける
- 実機向けにソースからビルドしたランナーは、Mac の Xcode でビルドされる。キャッシュキーは `xcode_version` をハッシュに含めるので、キャッシュ済みのビルドは常にその Xcode と一致し、ずれれば再ビルドされる
- `xcuitest.testRunner` で指定したランナーには記録がなく、ツールチェインは不明である

不明なバージョンでは、集合を絞りません。集合は今のままで、ステップ自身の実行時の検査が最後の備えとして残ります。これにより、推測でシナリオを拒否することがなくなります。prime directive 2 も保たれ、拒否は常に測定した事実に基づきます。

### 単位 4: デバイス軸を検査する

デバイスの iOS バージョンと API レベルは、2 つの検査で扱います。

- **宣言された範囲**：`runsOn.ios.os` や `runsOn.android.apiLevel` が下限未満のバージョンを含む場合、preflight は失敗する。メッセージは範囲を狭めるよう促す。これは Android のロケールだけが対象だった `_app_locale_api_problem` を一般化したものである
- **取得したデバイス**：`runsOn` の条件を宣言した実行では、プールが渡すデバイスのバージョンはすでに読み取られている（`DeviceFacts`）。条件がなければバージョンは不明で、この検査は行わない。デバイスの取得直後、最初のステップの前に、シナリオが要する全 capability をそのバージョンに照らして検査する。失敗時のメッセージは preflight と同じにする

2 つめの検査は、[BE-0475](../BE-0475-ios-runner-set-location/BE-0475-ios-runner-set-location.md) が認めた例外の隙間を塞ぎます。その例外は、広告された capability が `UnsupportedAction` を起こさないという原則への例外でした。ステップ単位の `UnsupportedAction` は、最後の備えとして残します。

### 単位 5: エミュレータの下限

`doctor` に、別の表を 1 つ持たせます。システムイメージの API レベルを、そのイメージを起動できるエミュレータのバージョンへ対応づける表です。行は Android のドキュメントで確認できたもの（今のところ API 33 と 34）だけです。検査は `emulator -version` と、入っている各 Android Virtual Device の API レベルを読みます。入っているエミュレータで起動できないイメージを報告し、入れるべきエミュレータのバージョンを示します。

この下限は capability ではありません。ステップではなくイメージに依存するので、下限表には入れません。Bajutsu はエミュレータを起動せず、`adb` は起動済みのものを操作します。実行時の検査を足しても何も加わりません。

下限が未確認のイメージは行を足さないので、表の欠けが実行を止めることはありません。

ホストの `adb` には下限を置きません。ドキュメントは後方互換としており、Bajutsu は新しい `adb` を要する機能を使わないためです。

### 単位 6: 理由、`doctor`、ドキュメント

preflight の理由は、[BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md) の形を保ち、下限と見つかったバージョンを加えます。例は `setLocation needs Xcode 16.3 or later; the runner was built with Xcode 16.2` です。理由は軸の名前を含むので、読者は Xcode を更新するのか、ランナーをビルドし直すのか、新しいデバイスを選ぶのかを判断できます。

`doctor` は、ツールチェインの事実を表示し、同梱ランナーとのずれの注意書きも同じ表に統合します。振る舞いを述べるドキュメントのページは、同じコミットで直します。lint と実行の一致を述べるページには、ツールチェインで絞る capability の限界を書きます。`make docs-reference` でリファレンスを再生成します。

### 範囲外

Xcode のバージョンによるジョブのワーカーへのルーティングは、範囲外です。ルーティングトークンは完全一致なので、下限を表すには、ワーカー自身のバージョンまでの全メジャーを広告する必要があります。[BE-0166](../BE-0166-capability-routed-queues/BE-0166-capability-routed-queues.md) と [BE-0467](../BE-0467-environment-specific-settings/BE-0467-environment-specific-settings.md) は、この表ができれば扱えます。トークンの導出元が、この表ただ 1 つになるからです。

## 検討した代替案

**バージョンを比べる代わりに機能を probe する。** `xcrun simctl help <サブコマンド>` を実行すれば、サブコマンドの有無がわかります。ただし probe は検査ごとにプロセスを 1 つ使います。ランナーの `#if compiler(>=6.1)` のようなコンパイル時の下限は見えません。デバイスの iOS バージョンについても何も言えません。単位 2 の測定では、probe を表の行の裏取りに使えます。

**Xcode のバージョンを `worker.yaml` に宣言する。** [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md) は、そのファイルを probe で答えられない事実に限っています。Xcode のバージョンは probe で答えられる事実なので、宣言はマシンの実態からずれるだけです。

**`xcode16` のようなルーティングトークンを今すぐ広告する。** トークンは完全一致なので、下限を表すにはワーカー自身のバージョンまでの全メジャーが要ります。1 台のマシンについては、本項目のステップ単位の絞り込みで足ります。トークンは、この表の上に積む後続の段階です。

**実行時の失敗のままにする。** 今の振る舞いです。シナリオが決して動かないと利用者が知るまでに、デバイスのリースとランナーの起動を使います。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位 1: ツールチェインの事実を読む
- [x] 単位 2: 下限を 1 つの表にする（Mac での測定を含む）
- [x] 単位 3: ホストのツールチェインとランナーのビルドで絞る
- [x] 単位 4: デバイス軸を検査する（宣言された範囲と取得したデバイス）
- [x] 単位 5: エミュレータの下限
- [x] 単位 6: 理由、`doctor`、ドキュメント

ログ：

- [#2947](https://github.com/bajutsu-e2e/bajutsu/pull/2947) — 単位 1〜6。`bajutsu/common/devices/toolchain.py` が、注入したプローブ経由で Xcode と Simulator SDK を
  読みます。`doctor` もこのリーダ経由で読みます。`version_floors.py` が `openUrl`、`setLocation`、
  `push`、`clearKeychain`、`selectPhotos`、アプリ別ロケールの下限を 1 つの表にまとめます。adb ドライバ、
  adb 層、ロケールの前提条件は、それぞれが持っていた定数をやめて、この表を読みます。run は Mac の
  Xcode とランナーのビルドで capability の集合を絞り、宣言された `runsOn` の範囲と、割り当てたデバイスを
  最初のステップの前に検査します。理由には、下限と見つかった版を含めます。`doctor` はツールチェインの
  事実を表示し、エミュレータが起動できない AVD を報告します。設計からの差分は 4 点です。1 点目は、
  機能ごとに版の出どころが違うため、表の Xcode 軸を `hostXcode` と `runnerXcode` の 2 つにしたことです。
  2 点目は、エミュレータの表に、裏づけのある API 34 の行だけを置いたことです。3 点目は、`doctor` が
  ツールチェインの事実を、バンドル済みランナーの不一致の注記と 1 つの表にまとめず、その隣に表示することです。
  4 点目は、`setLocation` の iOS とランナーの下限を実機にだけ適用することです。Simulator は
  `simctl location` に切り替わり、その下限は Xcode 14 です。測定では、Xcode 27.2 の
  SDK ヘッダにある `XCUIDevice.location` と `XCUIApplication.openURL` の `ios(16.4)` 注記を確認しました。
  Xcode 16.3 の下限は、ヘッダには現れないランナーの `#if compiler(>=6.1)` に結び付けたままです。

## 参考

- Apple, [Xcode release notes](https://developer.apple.com/documentation/xcode-release-notes)：11.4 から 26 までのページ
- Android, [Platform-tools release notes](https://developer.android.com/tools/releases/platform-tools) と [Emulator release notes](https://developer.android.com/studio/releases/emulator)
- Android, [Android Gradle plugin release notes](https://developer.android.com/build/releases/gradle-plugin)：compileSdk と JDK の組み合わせ
