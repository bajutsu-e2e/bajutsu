[English](BE-0184-persist-serve-ai-provider-settings.md) · **日本語**

# BE-0184 — serve の AI プロバイダー設定を再起動をまたいで永続化する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0184](BE-0184-persist-serve-ai-provider-settings-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0184") |
| 実装 PR | [#874](https://github.com/bajutsu-e2e/bajutsu/pull/874)、[#955](https://github.com/bajutsu-e2e/bajutsu/pull/955) |
| トピック | AI プロバイダ設定 |
| 関連 | [BE-0136](../BE-0136-serve-write-once-secrets/BE-0136-serve-write-once-secrets-ja.md)、[BE-0175](../BE-0175-serve-web-ui-ant-sso-login/BE-0175-serve-web-ui-ant-sso-login-ja.md)、[BE-0015](../BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting-ja.md)、[BE-0229](../BE-0229-per-org-provider-settings-resolution/BE-0229-per-org-provider-settings-resolution-ja.md) |
<!-- /BE-METADATA -->

## はじめに

serve の Web UI で選んだ AI プロバイダー、model、推論の effort（reasoning effort）は、serve
プロセスの環境変数上にしか存在しません。保存時に `os.environ` へ書き込まれ、そこから読み戻され
るだけで、ディスクには書かれません（[BE-0175](../BE-0175-serve-web-ui-ant-sso-login/BE-0175-serve-web-ui-ant-sso-login-ja.md) はプロバイダー選択について、この性質を「このセッ
ション限り、ディスクには書かない」と明記しています）。そのため serve を再起動するたびに、これらの値は起動時の環境変数
（または設定ファイルの `ai:` ブロック）が与える値にリセットされます。再起動の例は、再デプ
ロイ、クラッシュ、ローカルプロセスの単純な再起動です。リセットのたびに、運用担当者は手で入力し直します。
本提案は、保存した設定が再起動後も残る永続化の仕組みを導入します。
Claude API キーは、write-once（設定・上書きはできるが、平文は返さない方式）の secret
store（[BE-0136](../BE-0136-serve-write-once-secrets/BE-0136-serve-write-once-secrets-ja.md)）によって、すでに同じ性質を備えています。

## 動機

Settings 画面でプロバイダー・model・effort を設定した運用担当者は、その設定が保持され続けるこ
とを期待します。[BE-0136](../BE-0136-serve-write-once-secrets/BE-0136-serve-write-once-secrets-ja.md) は API キーに対して、この性質をすでに提供しています。API
キーは組織ごとに暗号化されて保存され、再起動をまたいで残ります。プロバイダー・model・effort は
機密情報ではないため、[BE-0136](../BE-0136-serve-write-once-secrets/BE-0136-serve-write-once-secrets-ja.md) の write-once・非公開読み出しという形式までは必要ありません。
一方、ホスティングされたマルチテナント環境（[BE-0015](../BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting-ja.md)）では、API キーと同じ組織単位の永続性がこれらの
値にも必要です。これらの値に機密性はないので、デプロイのたびに入力し直す手間は、
セキュリティ上の利点のない単なる摩擦です。

本提案は、姉妹項目「serve の Web UI で AI プロバイダーごとの設定を持てるようにする」（未採番）
が提案するプロバイダーごとの設定構造を前提とします。永続化が扱うのは、その構造が持つ値が起動時
にどこから来て、保存時にどこへ行くかです。構造そのものの形は対象にしません。

## 詳細設計

1. **保存先。** ローカルで動く serve は、プロバイダーごとの設定一式を、serve が保持する他の
   ローカル状態と並ぶ小さなファイルに永続化します。ホスティングされたマルチテナント環境では、
   secret store やジョブ記録がすでに使っている、組織ごとに永続化される DB ベースのストレージ
   （[BE-0015](../BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting-ja.md) / [BE-0136](../BE-0136-serve-write-once-secrets/BE-0136-serve-write-once-secrets-ja.md) と同じ方式）を通じて組織単位で永続化します。どちらの経路でも secret
   store そのものは再利用しません（理由は「検討した代替案」を参照）。
2. **起動時の読み込み。** 起動時に、永続化済みの設定一式が存在すればそれを読み込み、存在しな
   ければ起動時の環境変数やバインド済み設定の `ai:` ブロックが与える値にフォールバックします。
   これにより、解決されるプロバイダー・model・effort は、リセットされるのではなく最後に保存
   した内容と一致します。
3. **ゼロコンフィグとの両立。** Settings 画面を一度も開いたことがない運用担当者には変化があり
   ません。何も永続化されていない場合は現状どおり環境変数由来のデフォルトにフォールバックする
   ため、AI を使わないゼロコンフィグの経路（[BE-0101](../BE-0101-ai-free-zero-config/BE-0101-ai-free-zero-config-ja.md)）はそのまま維持されます。
4. **アクセス方法。** API キーとは異なり、これらの値は読み戻して編集画面に表示する対象です。
   [BE-0136](../BE-0136-serve-write-once-secrets/BE-0136-serve-write-once-secrets-ja.md) のような write-once・非公開読み出しという制約を持ち越す必要はありません。

## 検討した代替案

- **運用担当者の `bajutsu.config.yaml` に書き戻して永続化する案。** 却下しました。Settings
  画面が、運用担当者自身が所有し Git 管理している設定ファイルを、本人の知らないところで書き換
  えるべきではないためです。Git 由来やアップロードされた設定は、すでに外部からの、基本的に読み
  取り専用の入力として扱われています（たとえば [BE-0121](../BE-0121-serve-csrf-host-allowlist/BE-0121-serve-csrf-host-allowlist-ja.md) のビルドコマンドに関する信頼境界）。
  serve ローカルの好み設定をそこに書き戻すと、この境界が曖昧になります。
  別のストアを用意すれば、同じ利点をその曖昧さなしに得られます。
- **既存の write-once secret store（[BE-0136](../BE-0136-serve-write-once-secrets/BE-0136-serve-write-once-secrets-ja.md)）をこれらの値にも流用する案。** 却下しました。
  この store は意図的に write-once・非公開読み出しという形式になっており、これは認証情報には
  適していますが、UI が読み戻して運用担当者に見せ、編集させる必要がある値には合いません。ここ
  では、普通に読み書きできるストアの方が適切です。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 永続化ストアのローカルファイル版を追加する（`LocalProviderSettingsStore`。serve の run
  ディレクトリと並ぶ JSON ファイル）。
- [x] ホスティング環境向けに組織ごとの DB ベースのストア版を追加する。
  [BE-0229](../BE-0229-per-org-provider-settings-resolution/BE-0229-per-org-provider-settings-resolution-ja.md)
  が出荷しました。この項目が待っていた実行時の組織単位解決を先に追加したうえで、この項目が挙げていた
  DB ベースの `ProviderSettingsStore` を組み込んでいます。
- [x] serve 起動時に永続化済みの設定を読み込み、既存の環境変数由来のデフォルトにフォールバックする。
- [x] 何も永続化されていない場合に AI を使わないゼロコンフィグの経路が影響を受けないことを確認する。

### ログ

- 2026-07-10：ローカルファイルによる永続化を出荷しました。読み戻し可能な `ProviderSettingsStore`
  の seam と、ファイルベースの `LocalProviderSettingsStore`（`bajutsu/serve/provider_store.py`）を
  追加し、ローカル serve の構築経路に組み込みました。保存したプロバイダー・model・effort は保存時
  にストアへ書き出され、起動時に復元されます。ファイルが壊れている場合は serve を落とさず、明示的な
  警告を出して環境変数由来のデフォルトにフォールバックします。ホスティング環境向けの組織ごとの
  DB ベース版は、この時点では保留していました（出荷時期は次のログ項目を参照）。
  （[#874](https://github.com/bajutsu-e2e/bajutsu/pull/874)）
- 2026-07-12：保留していた組織ごとの DB ベースのストアが
  [BE-0229](../BE-0229-per-org-provider-settings-resolution/BE-0229-per-org-provider-settings-resolution-ja.md)
  （[#955](https://github.com/bajutsu-e2e/bajutsu/pull/955)）で出荷されました。実行時の組織単位解決に加えて、
  この項目が保留していた DB ベースの `ProviderSettingsStore` を組み込んでいます。すべての項目が完了したため、
  状態を **実装済み** に変更します。

## 参考

- [BE-0136](../BE-0136-serve-write-once-secrets/BE-0136-serve-write-once-secrets-ja.md)：API キーを組織ごとに永続化する write-once の secret store。本提案が範とする先例です。
- [BE-0175](../BE-0175-serve-web-ui-ant-sso-login/BE-0175-serve-web-ui-ant-sso-login-ja.md)：プロバイダー選択がセッション限りでディスクに書かれない性質を明記した項目。
- [BE-0015](../BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting-ja.md)：マルチテナントでのホスティング。組織単位の永続性が必要になる文脈です。
- [BE-0101](../BE-0101-ai-free-zero-config/BE-0101-ai-free-zero-config-ja.md)：AI を使わないゼロコンフィグの経路。何も永続化されていない場合に維持されます。
- [BE-0229](../BE-0229-per-org-provider-settings-resolution/BE-0229-per-org-provider-settings-resolution-ja.md)：本項目が保留していた組織ごとの DB ベースのストアを出荷しました。
- 姉妹項目「serve の Web UI で AI プロバイダーごとの設定を持てるようにする」（未採番）は、本項
  目が永続化するプロバイダーごとのデータ構造を提案しています。
