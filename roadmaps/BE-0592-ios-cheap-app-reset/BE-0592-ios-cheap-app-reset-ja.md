[English](BE-0592-ios-cheap-app-reset.md) · **日本語**

# BE-0592 — Reset the iOS app's data without reinstalling it

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0592](BE-0592-ios-cheap-app-reset-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装中** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0592%22) |
| 実装 PR | [#3259](https://github.com/bajutsu-e2e/bajutsu/pull/3259), [#3351](https://github.com/bajutsu-e2e/bajutsu/pull/3351), [#3357](https://github.com/bajutsu-e2e/bajutsu/pull/3357) |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios.md), [BE-0276](../BE-0276-scenario-permission-state/BE-0276-scenario-permission-state.md), [BE-0447](../BE-0447-install-app-step/BE-0447-install-app-step.md), [BE-0475](../BE-0475-ios-runner-set-location/BE-0475-ios-runner-set-location.md), [BE-0424](../BE-0424-app-crash-diagnostics/BE-0424-app-crash-diagnostics.md), [BE-0473](../BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts.md), [BE-0557](../BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator.md) |
<!-- /BE-METADATA -->

## はじめに

iOS 環境は、シナリオの前にアプリをまっさらな状態にします。デフォルトの `subject.reinstall: clean` は、アプリをアンインストールして入れ直します。そのあと全権限をリセットし、模擬位置情報を解除します。`simctl` のプロセスが 4 つ走り、ウォームなランナーでは境界 1 つにつき約 0.83 秒かかります。showcase の 11 シナリオでは約 8 秒です。

本項目は、同じ保証にアンインストールとインストールが要るかを問い、3 つを提案します。1 つ目は、バイナリを残したままデータをその場で消す新しい `reinstall: data` 水準です。2 つ目は、直前のシナリオが権限と位置情報を変えていないときにリセットを省く追跡規則です。3 つ目は、`data` をデフォルトにしてよいかを測定で決める適合フィクスチャです。`clean` の意味はどの段階でも変えません。状態が漏れる高速なリセットは実行を非決定的にします。隔離が採用の条件で、速度はその見返りです。

## 動機

showcase の 1 回の実行は、94 秒のうち 56 秒をシナリオ間で使います。ウォームな境界は 1 つで約 4.9 秒です。リセットはその一部にすぎず、本項目はそれ以上を主張しません。次の数値は、リースした iPhone 17 Pro シミュレータ（iOS 27.3）で `simctl` をサブプロセスとして 6 回ずつ測った中央値です。

| 呼び出し | 中央値 |
|---|---|
| `simctl uninstall` | 0.20 秒 |
| showcase アプリの `simctl install` | 0.29 秒 |
| `simctl privacy reset all` | 0.18 秒 |
| `simctl location clear` | 0.16 秒 |
| `simctl privacy grant`（権限 1 つ） | 0.16 秒 |
| `simctl get_app_container` | 0.16 秒 |
| `simctl keychain reset` | 0.16 秒 |
| 解決済みコンテナの中身を Mac から消す処理 | 0.01 秒 |

`simctl` のプロセスは、1 つにつき約 0.16 秒の固定費を払います。処理の中身より、プロセスの数が効きます。リセット全体を 8 回繰り返すと、3 つの中央値が得られました。アンインストール、インストール、権限リセット、位置情報の解除の合計は 1.95 秒でした。最速は 1.03 秒でした。ループは `terminate` の呼び出しも 1 回含み、約 0.16 秒かかります。呼び出しごとの中央値の合計にこれを足すと約 1.0 秒で、最速と一致します。中央値が高いのは Mac の揺らぎのためです。本項目は、呼び出しごとの合計 0.83 秒を基準にします。この選び方は節約を小さく見積もります。判断の前に、単位 1 で基準を 1 つ測り直します。その場でのワイプに同じ権限リセットと位置情報の解除を足すと 0.78 秒でした。権限リセットと位置情報の解除だけなら 0.35 秒でした。

シナリオごとの最初の要素ツリーの読み取りは、約 1.9 秒かかります。この読み取りも疑わしい候補でしたが、再インストールが原因ではありません。`--trace-driver` で測ると、`clean` のシナリオ開始 6 回の中央値は 1.91 秒でした。`overwrite` の 6 回は 2.06 秒でした。この水準はアンインストールせず、データコンテナも保ちます。コンテナが新しいことは、読み取りが遅い理由ではありません。この読み取りは起動経路の課題なので、本項目は何も主張しません。

したがって、得られるのは小さく具体的な分です。アンインストールとインストールを省くと、境界ごとに約 0.5 秒を節約できます。何も変わっていないときに権限と位置情報のリセットを省くと、さらに 0.34 秒を節約できます。2 つの呼び出しを同時に走らせる案は別の改善で、[#3094](https://github.com/bajutsu-e2e/bajutsu/issues/3094) が扱います。本項目はこれを取り込みません。合計は showcase 1 回の実行で約 8 秒です。

## 詳細設計

### 現在の clean の保証

`clean` は `xcuitest_environment.py` の `_prepare_simulator(cold=False)` を実行します。手順は次の 5 つです。

第 1 に、バンドルをアンインストールします。アプリのデータコンテナと拡張機能のコンテナが消えます。App Group コンテナは、最後の所属アプリと一緒に消えます。

第 2 に、バンドルを入れ直します。プロビジョン済みのアプリは自前のビルドを持ちません。そのため、環境はインストール済みバンドルをコピーして、コピーを入れます（[BE-0557](../BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator.md)）。

第 3 に、`simctl privacy reset all` を実行します。アンインストールとインストールは、権限データベースに触れません。

第 4 に、シナリオの `permissions` を適用します（[BE-0276](../BE-0276-scenario-permission-state/BE-0276-scenario-permission-state.md)）。

第 5 に、`simctl location clear` を実行します。模擬位置情報はランナーより長く残ります（[BE-0475](../BE-0475-ios-runner-set-location/BE-0475-ios-runner-set-location.md)）。

キーチェイン、ペーストボード、その他のデバイス共有の状態は消しません。消せるのは `erase` だけです。次の節は、`clean` が実際に消すものと、消えたように見えるだけのものを分けます。

### 隔離表

行ごとに、リースしたシミュレータで項目を仕込み、リセットを実行し、読み戻して確認しました。

| 状態 | 今日の clean の後 | その場でのワイプの後 | 根拠 |
|---|---|---|---|
| `Documents`、`Library`、`tmp` のファイル | 消える | 消える | 測定 |
| メタデータファイルを残したワイプ後の起動 | 該当なし | 起動する | 測定 |
| 権限の許可 | 戻る | 同じ呼び出しで戻る | 両方で同じ呼び出し |
| 模擬位置情報 | 解除される | 同じ呼び出しで解除される | 両方で同じ呼び出し |
| ペーストボードのテキスト | **残る** | 残る | 測定 |
| アプリのキーチェイン項目 | アンインストール後も残る | 残る | 測定 |
| App Group のファイル | 最後の所属アプリと一緒に消える | パスを指定すれば消える | 測定 |
| App Group のデフォルト値 | 最後の所属アプリと一緒に消える | キャッシュを流せば消え、流さなければ残る | 測定 |
| 拡張機能のコンテナ | アプリと一緒に消える | `clean` への切り替えで消える | 未測定 |
| 通知の許可と保留中の通知 | 消える | **残る** | 測定 |
| 設定デーモンが持つデフォルト値のキャッシュ | 消える | キャッシュを流せば消え、流さなければ多くの回で残る | 測定 |

仕込んだペーストボードのテキストとキーチェイン項目は、`clean` の後も残りました。この 2 行は、今日すでにある漏れです。どちらかに依存するシナリオは、`erase` か、消すステップを必要とします。本項目はこの契約を保ち、`data` もこれ以上に広げません。高速な水準は、`clean` より多く漏らしてはなりません。例外として受け入れるのは通知の状態だけです。ワイプには通知の状態を消すサポートされた方法がないため、`data` はオプトインにとどめ、例外をリファレンスに明記します。拡張機能のコンテナは未測定のままです。

設定デーモンのキャッシュを流す通常の方法は、使えません。シミュレータ内で `killall` を起動すると、iOS 27.3 では `ENOENT` で失敗します。`user/foreground/com.apple.cfprefsd.xpc.daemon` への `launchctl kill SIGKILL` なら流せます。デーモンが動いていないときの終了コードは 3 です。その場合、流すキャッシュはありません。`launchctl kickstart -k` でも流せますが、launchd が数秒待たせることがあります。

### 単位 1：隔離の適合フィクスチャと調査

シナリオ群と小さなプローブを、一度だけ書きます。プローブは表のすべての行を仕込み、検証対象のリセットを実行します。そのあと、各行がまっさらであることを表明します。最初に `clean` で実行して基準を作ります。漏れる行は既知として記録し、消える行が `data` の合格ラインになります。調査では、未測定の 4 行のうち 3 行に答え、設定キャッシュを流す方法を見つけます。拡張機能のコンテナは未測定のままです。拡張機能を持つアプリは単位 3 の `clean` への切り替えを使うので、この行に依存する判断はありません。製品コードの変更は、調査のあとです。

### 単位 2：data 水準

`reinstall` の階段に、弱い順で `overwrite` と `clean` の間へ `data` を加えます。`overwrite` はデータを保ちます。`data` はデータを消してバイナリを保ちます。`clean` はアンインストールします。`erase` はデバイスを消します。変更の対象は、`preconditions.py` の `Literal` と階段です。JSON Schema とリファレンスのページも変わります。

`with_erase` は変えません。`--no-erase` は `erase` を `clean` に下げ、`data` には下げません。`--erase` は引き続き最上位に上げます。シナリオ自身の `subject.reinstall` は、ターゲットの値より優先します。ターゲットが `data` でも、`clean` を宣言したシナリオは完全な再インストールを受けます。初回インストールを試すシナリオは、こうして再インストールを保てます。Android に変更は要りません。`start` はすでに `overwrite` 以外のすべての水準で `pm clear` を実行します。インストールの前にも、`overwrite` 以外ではアンインストールするので、`install -r` は新しい APK だけを見ます。Android はインストール済みのビルドを記録しないので、省けるインストールもありません。Android の `data` は、今日の `clean` と同じ動作です。

新しい値は `targets.<name>.subject.reinstall` の設定です。どのアプリも同じ方法で読みます。ツール、ドライバ、ランナーはアプリ名を持ちません。

### 単位 3：その場でのワイプ

水準が `data` のとき、iOS 環境は 7 つの手順を踏みます。

第 1 に、アプリを終了します。今日は再開経路があとで終了するため、順序が前へ動きます。

第 2 に、バンドルがない場合か、ダイジェストが最後のインストールと違う場合に限り、インストールします。ダイジェストの省略は [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) の単位 14 に由来します。古いビルドが残るデバイスの新しいリースでは、ワイプの前に上書きインストールします。

第 3 に、`simctl get_app_container <bundle> data` でデータコンテナをランナーごとに一度だけ解決します。次のインストールまでパスを保つので、定常状態は追加のプロセスを払いません。

第 4 に、コンテナ直下のファイルとディレクトリを削除します。コンテナマネージャのメタデータファイルは残します。プローブでも残し、毎回アプリが起動しました。

第 5 に、App Group コンテナ（`get_app_container <bundle> groups`）を同じ方法で空にします。

第 6 に、`user/foreground/com.apple.cfprefsd.xpc.daemon` へ `launchctl kill SIGKILL` を送り、設定デーモンのキャッシュを流します。終了コード 3 は成功とみなします。

第 7 に、権限のリセットと位置情報の解除を、今まで通り実行します。

プロビジョン済みのアプリは、その場でワイプできます。`clean` で `_reinstall_provisioned` が作るバンドルのコピーは要りません。ワイプを実行できないことがあります。コンテナがない場合、グループのパスが読めない場合、キャッシュを流せない場合です。拡張機能を埋め込んだアプリも同じ扱いです。拡張機能のコンテナは未測定だからです。そのときは完全な `clean` に戻り、理由を記録します。行っていないリセットを、この水準が成功として報告することはありません。

### 単位 4：権限と位置情報の追跡

環境は、ランナーごとに 1 つの事実を記録します。直前のシナリオが権限または位置情報を変えた可能性の有無です。`apply_permissions` か `setLocation` ステップのあとは、変えた可能性があります。ランナーが応答したシステムアラートのあとも同じです。まだシナリオを実行していないランナーも、変えた可能性があるものとして扱います。可能性がないと分かれば、環境は `privacy reset` と `location clear` の呼び出しを省きます。節約は 0.34 秒です。

規則は、リセットする側に倒してあります。状態を書き込む経路のすべてが、ランナーの観測できるものを通る場合に限り、呼び出しを省きます。再インストールはこの状態に触れないため、規則は `clean` と `data` の両方に適用します。

### 単位 5：デフォルト

単位 1 で、`data` が `clean` の消す行をすべて消すと示されたとします。そのとき、本項目の後続の変更で、値を設定しないシナリオとターゲットのデフォルトを `data` にします。1 行でも失敗すれば、`data` はオプトインの水準にとどまり、デフォルトは `clean` のままです。理由は表に記録します。どちらの場合も、`clean` の意味は変わりません。

### 単位 6：文書化

`docs/reference/config.md` と `docs/reference/platform-support.md` の `reinstall` の行を更新します。`docs/concepts.md` の決定性の規則と、用語集の項目 **Erase, clean, overwrite** も更新します。`make docs-reference` を実行します。

### 用語集

**`data`**（`subject.reinstall` の水準）：インストール済みのバイナリを保ったまま、アプリのデータコンテナをその場で消します。`glossary.md` の項目 **Erase, clean, overwrite** に属します。この項目の名前は、4 つの水準を扱う名前に改めます。

## 検討した代替案

**4 つの呼び出しを並行して実行する。** 作業量は減らず、経過時間だけが減ります。[#3094](https://github.com/bajutsu-e2e/bajutsu/issues/3094) が扱い、本項目と両立します。

**`clean` 自体をその場でのワイプにする。** 文書化された水準の動作が、全ユーザーで一度に変わります。本物の再インストールが必要なシナリオは、戻る道を失います。新しい水準なら、証拠で先に決められます。

**`overwrite` とダイジェストの省略に頼る。** `overwrite` はデータを保つため、隔離になりません。

**`simctl erase` を使う。** 階段の最上位で、デバイスを停止します。ウォームな再開では使えません。

**シナリオごとにまっさらなデバイスを複製する。** デバイス共有の状態も消せます。コストは秒の単位で、十分の一秒では済みません。

**アプリの内側からリセットする。** ランナーは自分のサンドボックスで動きます。アプリ内のリセットは、アプリ依存のコードをアプリ非依存のツールに入れます。

## 進捗

> 作業の進行に合わせて更新します。チェックリストは *詳細設計* の MECE な作業分解（作業の単位ごとに 1 つのチェックボックス）に対応し、ログは変更内容と日付を（古い順に）PR へのリンク付きで記録します。

- [x] 単位 1：隔離の適合フィクスチャと、未測定の行の調査。
- [x] 単位 2：設定モデル、スキーマ、リファレンスの `data` 水準。
- [x] 単位 3：iOS 環境のその場でのワイプ。
- [ ] 単位 4：権限と位置情報の追跡。
- [x] 単位 5：デフォルトの判断。
- [x] 単位 6：文書化と用語集。

ログは次のとおりです。

2026-12-15：上の測定とともに提案しました。

2026-12-21：[#3259](https://github.com/bajutsu-e2e/bajutsu/pull/3259) で、単位 1 の前半として、ホスト側のプローブ（`make ios-reset-probe`）を追加しました。状態を仕込んでから確認するシナリオ群（`demos/showcase/ios/scenarios-reset/`）も追加しています。Simulator での調査はまだ実行していないため、単位 1 は未完了で、製品コードは変えていません。showcase アプリは App Group と拡張機能のどちらも宣言していません。プローブは keychain と通知の状態を仕込めません。これらの行には、フィクスチャアプリか手作業の確認が必要です。

2026-12-28：[#3351](https://github.com/bajutsu-e2e/bajutsu/pull/3351) で単位 1 の後半を終えました。アプリだけが扱える状態を仕込んで読み戻す `demos/reset-fixture/` を追加し、プローブが使うようにしました。iOS 27.3 の iPhone 17 Pro の Simulator で 6 回測定した結果が、上の表です。キャッシュを流さない場合、アプリのデフォルト値は 5 回、App Group のデフォルト値は 6 回、ワイプの後も残りました。`data` は、通知の例外を明記したオプトインの水準として出荷します。拡張機能のコンテナと模擬位置情報は未測定です。そのため、拡張機能を持つアプリでは `data` を `clean` に切り替えます。シナリオ群は `clean` で合格し、これが比較の基準になります。

2026-12-28：[#3357](https://github.com/bajutsu-e2e/bajutsu/pull/3357) で単位 2、3、5、6 を実装しました。`reinstall: data` はオプトインの水準です。通知の状態がワイプの後も残るため、デフォルトは `clean` のままです。デバイスグループの 2 つ目以降のメンバーは、`data` を `clean` として扱います。先のアプリと共有する App Group を空にしないためです。ワイプは、作りたてのコンテナにある `Library/Caches`、`Library/Preferences`、`SystemData` も作り直します。showcase アプリでは、この水準による短縮は測定できませんでした。アプリを 330 MB に増やすと、インストールが約 1.2 秒長くなりました。`data` が省くのはこの部分です。showcase の `modals` シナリオでは、`data` で起動し直したアプリへ、ランナーがアクセシビリティ経由で接続できないことがありました（`kAXErrorAPIDisabled`）。その場合はスクリーンショットの失敗で実行が中断します。約 30 回の実行で 4 回起きましたが、その後、ホストが空いた状態の 20 回では一度も起きていません。原因は特定できていません。原因の候補は、設定デーモンのキャッシュを流す操作です。この操作を省いて 20 回実行すると、失敗は 0 回でした。ただし、交互に実行した現行版の失敗も 0 回です。したがって、切り分けはできていません。キャッシュを流したあとにランナーを起動し直す版は試していません。

## 参考

- [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) の単位 14：`overwrite` に限ったバンドルのダイジェストの省略。
- [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios.md)：シナリオ間のランナー再利用。変更するのはそのウォーム再開。
- [BE-0276](../BE-0276-scenario-permission-state/BE-0276-scenario-permission-state.md)、[BE-0475](../BE-0475-ios-runner-set-location/BE-0475-ios-runner-set-location.md)：リセットが扱う権限と位置情報の状態。
- [BE-0447](../BE-0447-install-app-step/BE-0447-install-app-step.md)：インストールのステップ。本物のインストールを残す手段。
- [BE-0424](../BE-0424-app-crash-diagnostics/BE-0424-app-crash-diagnostics.md)：ウォーム再開が刻む起動マーカー。
- [BE-0473](../BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts.md)：`reinstall` の階段。
- [BE-0557](../BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator.md)：プロビジョン済みアプリの再インストール。
- [#3094](https://github.com/bajutsu-e2e/bajutsu/issues/3094)、[#3091](https://github.com/bajutsu-e2e/bajutsu/issues/3091) から [#3093](https://github.com/bajutsu-e2e/bajutsu/issues/3093)：同じシナリオ速度の調査から生まれた Issue。
