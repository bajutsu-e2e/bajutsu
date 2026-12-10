[English](BE-0570-developer-device-platform-lease.md) · **日本語**

# BE-0570 — 貸し出しコマンドによる Developer Device Platform の端末の借用

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0570](BE-0570-developer-device-platform-lease-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **承認済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0570") |
| トピック | デバイスクラウド実行 |
| 関連 | [BE-0237](../BE-0237-firebase-device-streaming-adapter/BE-0237-firebase-device-streaming-adapter-ja.md), [BE-0236](../BE-0236-device-cloud-provider-abstraction/BE-0236-device-cloud-provider-abstraction-ja.md), [BE-0511](../BE-0511-worker-device-lease-broker/BE-0511-worker-device-lease-broker-ja.md) |
| 由来 | [BE-0237](../BE-0237-firebase-device-streaming-adapter/BE-0237-firebase-device-streaming-adapter-ja.md) |
<!-- /BE-METADATA -->

## はじめに

この項目は、Google が提供する Android の実機を、Bajutsu の実行が Developer Device Platform から
借りられるようにします。追加するのは `bajutsu ddp-lease` というコマンド1つです。このコマンドは端末を
予約し、手元の Android Debug Bridge（`adb`）へ接続し、実行後に解放します。

コマンドは [BE-0511](../BE-0511-worker-device-lease-broker/BE-0511-worker-device-lease-broker-ja.md)
の貸し出しコマンドの契約に従います。契約では、Bajutsu がコマンドを起動し、端末を示す1行の JSON を
読み取ります。端末を返すときはコマンドを終了させます。`leased` デバイス provider はこの契約をすでに
扱えるため、Android ドライバーとランナーは変わりません。

以降で使う用語は2つです。

- **Developer Device Platform**：提供された端末でテストする Google Cloud のサービス
- **Device Streaming**：予約した端末を手元の `adb` へつなぐ、同サービスの機能

## 動機

Google が提供する Android の実機でシナリオを実行したいチームには、端末を手に入れる公式の手段が
Bajutsu にありません。運用者は手作業で端末を予約して接続し、`--udid` を渡して、解放も忘れずに行う
必要があります。解放を忘れた予約は、期限が切れるまで課金が続きます。

以前の項目
[BE-0237](../BE-0237-firebase-device-streaming-adapter/BE-0237-firebase-device-streaming-adapter-ja.md)
は、同じ要求に対して Firebase のアダプターを提案しました。その後、前提が3点変わっています。

- Firebase Test Lab は非推奨になり、2027年9月30日に終了する。後継は Developer Device Platform である。
- Device Streaming は Developer Device Platform の機能として継続する。Android の Command Line
  Interface (CLI) には `android device remote` がある。Android Studio なしで予約と接続ができる。
- Bajutsu の `leased` provider（[BE-0511](../BE-0511-worker-device-lease-broker/BE-0511-worker-device-lease-broker-ja.md)）が、借用と返却の流れを受け持つようになった。新しい
  provider の種類を作ると、同じ流れを重複して持つことになる。

この変更が機能したかどうかは、次の操作で確かめられます。運用者が `worker.yaml` に
`bajutsu ddp-lease` を書き、`--udid` も手作業の `adb connect` もなしでシナリオを実行します。実行の
終了後、`android device remote list` にその実行の有効な予約は残りません。

## 詳細設計

### 運用者が書く設定

運用者はホストで一度だけ `android auth login` を実行してサインインします。そのうえで `worker.yaml` に
コマンドを指定します。

```yaml
version: 1
environment: leased
platforms: [android]
drivers: [adb]
androidKinds: [device]
lease:
  command: ["bajutsu", "ddp-lease", "--project", "my-project", "--model", "tokay/34"]
  acquireTimeout: 90s
  releaseTimeout: 60s
```

`--model` には、`android device remote models` が出力する `<codename>/<api>` 形式を指定します。上の
2つのタイムアウトは初期値であり、作業単位1の計測で確かめます。

対象のターゲットは `runsOn.android.kind: device` を宣言します。実機のターゲットは
`runsOn.android.avd` を宣言できません。`avd` は貸し出しコマンドの `{device}` を埋める値です。そのため
機種はコマンド自体の引数で渡し、1つの `worker.yaml` は1機種を受け持ちます。

`androidKinds: [device]` を書くと、実機だけを貸すこのワーカーにエミュレーターのジョブが届きません。

`bajutsu worker` と、`--worker-config` を付けた直接の `bajutsu run` は、どちらもこのコマンドで端末を
借ります。

### コマンドの動作

| 段階 | 動作 |
|---|---|
| 予約と接続 | `android device remote create --connect=false` の後に `connect` を実行する |
| 準備の確認 | `adb` が接続先のシリアルを `device` 状態と報告するまで待つ |
| 応答 | そのシリアルを `device.address` に持つ JSON を1行出力する |
| 保持 | 実行が端末を使う間、予約を短い単位で延長する |
| 返却 | `disconnect` と `remove` を実行して終了する |

予約の作成と接続を分けるのは、時間のかかる接続の前に予約 ID を得るためです。接続の途中で終了
シグナルを受けても、予約を取り消せます。

コマンドは、終了シグナル、標準入力の終端、自身のエラーという3つの終了経路すべてで予約を返します。
応答より前の段階が失敗すると、コマンドは理由を標準エラー出力に書いて非ゼロで終了します。Bajutsu は
これを借用の辞退として扱います。応答後に延長が失敗した場合は、貸し出しが終わります。Bajutsu は、
実行が端末を返す前に貸し出しが終わったと報告します。

Android CLI の出力を解析できない場合もエラーにします。シリアルを推測すると、別の
端末を操作するおそれがあるためです。

強制終了されたプロセスは、何も解放できません。そこでコマンドは予約の終了時刻を常に間近に保ち、
延長を繰り返します。取り残された予約は短い時間で失効します。

### コードの配置

- `bajutsu/common/cloud/ddp/` は `android device remote` の各サブコマンドを包む。プロセスの実行手段を
  引数で受け取り、テストの差し替え点をここに一本化する。
- `bajutsu/cli/commands/ddp_lease.py` は、上記を使って貸し出しコマンドの契約を実装する。

コードは `android` と `adb` を子プロセスとして実行します。Python の依存関係も任意の追加パッケージも
増えません。

[BE-0511](../BE-0511-worker-device-lease-broker/BE-0511-worker-device-lease-broker-ja.md) は、リポジトリに貸し出し元を同梱しないと定めています。この項目はその記述の範囲を狭めます。
貸し出しの契約は中立のままで、`ddp-lease` は契約を実装するクラウドアダプターの1つです。リポジトリが
Amazon Web Services（AWS）Device Farm のアダプターをすでに持つのと同じ扱いです。

### ワーカーの借用時間の上限

現在のワーカーは、1ジョブの端末を借りる時間を合計90秒までとしています（[BE-0511](../BE-0511-worker-device-lease-broker/BE-0511-worker-device-lease-broker-ja.md)）。ジョブの全端末が
この時間を分け合います。提供された実機の予約は、より長くかかる可能性があります。その場合、2台必要な
ジョブは2台目を毎回辞退しかねません。再試行のたびに、課金対象の予約が新しく生まれます。

そこで、上限をジョブが必須とする台数に応じて広げます。新しい値は、次の2つの大きいほうです。

- 90秒
- 貸し出し元の `acquireTimeout` に必須の台数を掛けた時間

スキーマは `acquireTimeout` に上限を設けていないため、この値には天井を設けます。天井は、作業単位1で
計測した端末が使えるまでの時間から決めます。少なくとも予約2回分が収まる値にします。上限を使い切った
ワーカーは、これまでどおりジョブを辞退します。

`--workers` の追加分は、これまでどおり残り時間で借ります。この規則は、すべての貸し出し元に適用します。

コードのコメントは、上限をサーバーのジョブのリース期限より短くすると述べています。ワーカーは実行用の
スレッドで端末を借り、その間は別のスレッドがジョブのリースを更新し続けます。上限を広げてもジョブは失われません。同じ変更で、この
コメントも直します。

### 費用と権限

Device Streaming は、月ごとの無料枠を超えると分単位で課金されます。`--workers` が借りる並列の追加分は、
1台ごとに別の課金対象の予約になります。サインインするアカウントには、指定プロジェクトで device
streaming を使う権限が必要です。ドキュメントは、コマンドを紹介する箇所で両方を示します。

### 対象外

- **iOS**：Device Streaming が提供するのは Android の端末だけである。
- **Device Run による一括実行**：理由は「検討した代替案」に示す。
- **使い捨ての継続的インテグレーション（CI）マシンでの無人サインイン**：Android CLI の文書にある
  サインインはブラウザー方式だけで、サービスアカウントの手順はない。常設のワーカーホストでは一度の
  サインインで済む。
- **シナリオやターゲットからの機種選択**：1つのコマンドは1機種を受け持つ。

### 作業分解

1. **実サービスの計測**。設計が依存する事実のうち、公式文書にないものを課金プロジェクトで記録する。
   - `create` と `connect` の出力、および `adb` が示すシリアルの形式
   - `create` から端末が使えるまでの時間
   - 予約のデフォルトの長さと、`extend --duration` の意味
   - 接続経由の `adb forward`、`adb reverse`、`adb install` の挙動
2. **Android CLI のラッパー**。`bajutsu/common/cloud/ddp/` を追加し、記録した出力を元に解析処理を書く。
3. **貸し出しコマンド**。上記の各段階を持つ `bajutsu ddp-lease` を追加する。
4. **借用時間の上限**。`bajutsu/serve/cli/worker_devices.py` に上記の規則を適用し、コメントを直す。
5. **テスト**。`android` と `adb` のプロセスを偽物に差し替え、次を確かめる。
   - 応答の1行
   - 1台と2台のジョブの借用時間の上限と、その天井
   - 各終了経路での返却
   - 保持中の延長
   - 解析できない出力でのエラー
6. **ドキュメント**。`docs/self-hosting.md` と日本語版に、設定、サインイン、費用、権限を書く。
   「Bajutsu は貸し出し元を同梱しない」という記述と、`docs/architecture.md` を更新する。
7. **実サービスでの確認**。showcase のシナリオ1本を、直接実行とワーカー経由で1回ずつ通す。成功、
   失敗、キャンセルの各実行後に予約が残らないことを確かめる。コマンドを一度強制終了し、取り残された
   予約が失効することも確かめる。

### 基本原則との整合

- **AI は判定に関与しない**：コマンドは予約、接続、解放だけを担い、AI モデルを呼ばない。
- **決定性を優先する**：準備の完了は `adb` の状態を期限付きで待ち、固定の待ち時間を使わない。
- **アプリに依存しない**：プロジェクトと機種は `worker.yaml` に置き、アプリ固有の情報はコードに入らない。

## 検討した代替案

| 代替案 | 採らない理由 |
|---|---|
| [BE-0237](../BE-0237-firebase-device-streaming-adapter/BE-0237-firebase-device-streaming-adapter-ja.md) の Firebase 案と同じ、専用 provider の `ddp-streaming` | `leased` が持つ借用と返却の流れを二重に持ち、`worker.yaml` のスキーマも広がる |
| パッケージ外のサンプルスクリプト | 運用者が各自で複製して保守することになり、予約が漏れないことをゲートで確かめられない |
| Device Run による一括実行 | 受け付けるのは instrumentation、端末上の実行ファイル、XCTest である。Python ランナーを動かすホストは文書になく、執筆時点では Preview だった |
| Device Streaming の Application Programming Interface (API) の直接呼び出し | 端末の予約はできるが、`adb` を接続する方法が文書にない |

## 進捗

> 作業の進行に合わせて更新します。チェックリストは「詳細設計」の作業分解（MECE）と対応し、
> ログには変更内容と日付を古い順に記録して PR を添えます。

- [ ] 実サービスの計測
- [ ] Android CLI のラッパー
- [ ] 貸し出しコマンド（`bajutsu ddp-lease`）
- [ ] 借用時間の上限
- [ ] テスト
- [ ] ドキュメント
- [ ] 実サービスでの確認

## 参考

- [Migrate from Firebase Test Lab to Developer Device Platform](https://firebase.google.com/docs/test-lab/migrate)
- [Android Device Streaming](https://developer.android.com/studio/run/android-device-streaming)
- [`android device remote` command reference](https://developer.android.com/tools/agents/android-cli/commands/device_remote.md.txt)
- [Developer Device Platform, Device Run](https://docs.cloud.google.com/developer-device-platform/device-run)
- [BE-0007 — Android バックエンド](../BE-0007-android-backend/BE-0007-android-backend-ja.md)
- [BE-0511 — 貸し出し元からの端末の借用](../BE-0511-worker-device-lease-broker/BE-0511-worker-device-lease-broker-ja.md)
