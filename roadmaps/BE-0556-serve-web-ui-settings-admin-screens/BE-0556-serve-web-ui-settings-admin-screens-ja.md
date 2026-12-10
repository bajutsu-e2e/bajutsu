[English](BE-0556-serve-web-ui-settings-admin-screens.md) · **日本語**

# BE-0556 — serve の Web UI に、一覧と詳細を並べる全画面の Settings と Admin を設ける

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0556](BE-0556-serve-web-ui-settings-admin-screens-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0556") |
| 実装 PR | [#2746](https://github.com/bajutsu-e2e/bajutsu/pull/2746) |
| トピック | オーサリング体験 |
| 関連 | [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system-ja.md), [BE-0555](../BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings-ja.md) |
<!-- /BE-METADATA -->

## はじめに

この項目は、[BE-0555](../BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings-ja.md) が `bajutsu serve` の Web UI で始めたナビゲーションの整理を仕上げます。Settings はモーダルをやめて、全画面になります。新しい **Admin** 画面が、運用者向けの項目を Settings から引き取ります。Settings 画面と Insights 画面は、どちらも上のタブの並びをやめ、左に項目の一覧、右に選んだ項目の詳細を置く形になります。Author 画面は **Authoring** に改名します。

[BE-0555](../BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings-ja.md) はすでに、Orgs を Settings に入れ、Run 画面の中で Replay を Run に改名しています。Stats、Flaky、Usage、Coverage、Comparison も、1つの Insights 画面に統合しました。この項目は、それらの変更に手を加えません。

## 動機

Settings は、Config、AI、Secrets、Server、Orgs、Theme、Design の7項目をタブの並びで見せるモーダルです。モーダルは短い確認に向いています。サーバーの設定を読んだり、プロバイダーを編集したりする場所には向きません。モーダルは開く前の画面を覆うので、利用者は run を見ながらシークレットの一覧を読めません。ブラウザーの戻るボタンでは閉じず、アドレスも持ちません。7つのタブが並んだ状態では、8つ目の項目を足す余地もありません。

7つの項目の読み手は2種類に分かれます。Config、AI、Secrets、Theme は、利用者が自分の作業について選ぶ項目です。Server と Design は、動いているサーバーとインタフェースそのものを説明します。テーマエディタは、インスタンスの全セッションの見た目を変えます。いまは2種類が1つの並びに入っているので、AI プロバイダーを探す利用者は、サーバーの同時実行数の上限の前を通り過ぎることになります。

Insights でも、規模は小さいものの同じ配置の問題が起きています。5つの節は、上のタブの下のサブバーに並んでいます。Comparison は、バインドした config のターゲットが増減するたびに、このバーで現れたり消えたりします。ほかのタブの位置もそのたびにずれます。一覧なら、隠れた項目が隙間を残さないので、隣の項目は動きません。

Author は人を指す名詞です。ほかの4つのタブは、画面が見せる対象か、画面が行う動作を名前にしています。この画面はシナリオを capture し、edit し、enrich します。それはオーサリングです。

この項目が成功したかどうかは、次の3点で確かめられます。

| 観察 | 内容 |
|---|---|
| Settings | **Settings** をクリックすると画面全体が Settings に切り替わり、ブラウザーの戻るボタンで前の画面に戻る |
| 一覧と詳細 | Settings 画面、Admin 画面、Insights 画面のどれも、左に一覧、右に選んだ項目が出る |
| Authoring | ヘッダーの **Author** が **Authoring** になり、画面のテスト id も新しい名前に揃う |

## 詳細設計

### 画面とヘッダー

Settings と Admin は、5つの上部タブとは別の画面になります。それぞれにヘッダーのボタンを置きます。位置は、いまの Settings ボタンのある場所です。ボタンをクリックすると5つのタブが隠れ、**Back** ボタンと画面のタイトルだけを持つバーが現れます。

| 部分 | 動作 |
|---|---|
| Back | 来た画面に戻ります。画面を記録していないとき（アドレスを直接開いたとき）は、ページが Evidence を開きます |
| アドレス | `?tab=settings&section=<id>` と `?tab=admin&section=<id>` です。項目を選ぶたびにアドレスが変わり、ブラウザーの履歴に積まれます。そのため、ブラウザーの戻るボタンは、直前の項目、前の画面の順にたどります |
| 未知の節 | 存在しない節を指すアドレスは、画面の最初の項目を開きます。そのロールにまだ見えていない節を指す場合も、最初の項目を開きます。その節が現れた時点で、指定された節へ切り替えます。Orgs は、問い合わせの応答を受けてこの形で現れます |

アドレスの解析は、節の id の形だけを確かめます。画面が宣言していない id は、画面側が最初の表示できる項目へ切り替えます。[`parseShareQuery`](../../bajutsu/templates/serve.share.mjs) が run id に対してすでにそうしているのと同じです。

Open config のファイルブラウザーとテーマエディタは、モーダルのままにします。どちらも結果を返す短い作業なので、モーダルが合います。

Claude が使えないときにバナーが出す **Open Settings** のショートカットも残します。クリックすると、Settings 画面の AI 項目へ移動します。

### 一覧と詳細の部品

1つの部品を3つの画面で使います。左に項目の縦の一覧、右に選んだ項目のパネルを置く、2つの領域の配置です。この部品は、[BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system-ja.md) の部品カタログと参照ページに加えます。参照ページには、選んだ項目、隠れた項目、狭いウィンドウの状態を載せます。

| 観点 | 動作 |
|---|---|
| 項目の順序 | マークアップに宣言します。画面にスクリプトの変更なしで項目を足せます |
| 隠れた項目 | `hidden` を持つ項目は、隙間を残さず、キーボードのフォーカスも受けません。選択は最初の見える項目に戻ります |
| キーボード | 一覧は縦向きの `tablist` です。矢印キーで選択が動き、パネルが追随します |
| 狭いウィンドウ | 電話の幅より狭いと、一覧と詳細が縦に積まれます。先に一覧が出ます。項目を選ぶとパネルが **Back to list** の操作つきで出るので、失われる機能はありません |

Settings 画面と Admin 画面は、タイル分割を使いません。設定のパネルは、並べ替える面ではなく、フォームだからです。Insights もタイル分割を使いません。各節は1枚のカードで、詳細の側をすべて使います。

### Settings の項目

| 項目 | 内容 |
|---|---|
| Config | Open config、Compose from artifacts、バインドした config の表示。変更なし |
| AI | プロバイダー、モデル、reasoning effort、出力言語。変更なし |
| Secrets | バインドした config が宣言したシークレットの、書き込み専用の欄。変更なし |
| Orgs | データベース型のデプロイにおける admin 向けの org のメンバーシップ。表示される条件はいまと同じ |
| Theme | テーマのピッカー。テーマエディタのボタンはこの項目から外れる |

どの項目も、いまの動作とロールの制限をそのまま保ちます。

### Admin の項目

| 項目 | 内容 |
|---|---|
| Server | 動いているサーバーの設定。読み取り専用。変更なし |
| Design | デザイントークンの参照ページ。変更なし |
| Theme editor | テーマエディタを開くボタン。保存、アップロード、エクスポート、インポートの操作を持つ |

Admin ボタンは、すべてのロールに見せます。Server 項目は、いまもすべてのロールに見えます。ホスト型のデプロイでは、サーバーマシンのパスを伏せています。この項目は、その選択を保ちます。名前は項目の想定する読み手を示しますが、項目を制限はしません。viewer は、サーバーのバージョンと同時実行数の上限を読めます。変更を伴う操作は、いま必要なロールをそのまま要求します。たとえばテーマエディタの **Upload to Server** は、`--themes` つきで起動したインスタンスでだけ使えます。

テーマのピッカーを Settings に残すのは、テーマを選ぶことが、ブラウザーが覚える個人の選択だからです。テーマのトークンを編集することは、Admin に置きます。アップロードしたテーマは、インスタンスの全セッションで共有されるからです。

### Insights

上部タブの下にあるサブバーはなくなります。Insights 画面は、5つの節を左の一覧に並べます。Stats、Flaky、Coverage、Comparison、Usage です。Comparison は、バインドした config が複数のターゲットを宣言したときだけ表示します。節のビューとそのローダーは、[BE-0555](../BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings-ja.md) が出荷したままにします。`/stats`、`/flakiness`、`/usage`、`/coverage` の単独ページと、行をクリックすると Evidence が開く規則も同じです。

Run 画面は、Run、Record、Crawl のモード切り替えを保ちます。この3つは、1つのフォームのモードであり、選び分ける項目ではないので、一覧には合いません。

### Authoring

ラベル、`data-view` の値、画面の要素 id、すべての `data-testid` の接頭辞を、`author` から `authoring` に変えます。Evidence の操作の表示は **Open in Authoring** になります。いまはどのアドレスも上段のタブを指さないので、保存済みのリンクは壊れず、受け付けるべき旧アドレスもありません。Python 側の変更は要りません。モジュール名、関数名、スタイルのクラス名は、名前を保ちます。公開されているのは、見える名前とテスト id だけだからです。

新しい画面のテスト id も同じ形にします。ヘッダーのボタンは `nav.settings` と `nav.admin`、バーの戻るボタンは `nav.back` です。Settings は `settings.*` の id を保ち、Admin の項目は `admin.*` を使います。テーマエディタを開くボタンは、エディタ自身のダイアログが変わらないので、`nav.open-theme` の id を保ちます。

### ドキュメントとテスト

`docs/web-ui.md` と `docs/ja/web-ui.md` に、新しいナビゲーションを書きます。`demos/serve-ui/` のシナリオと `tests/serve/` の UI テストは、新しい id に移します。対象は、改名したテスト id か、旧 Settings のモーダルを指すものです。

新しいシナリオは、画面ごとに作ります。画面を開き、項目を選び、Back ボタンを使います。ロールの制限は動かないので、各制限の既存のテストが viewer の確認を引き続き担います。

### プライムディレクティブ

この項目が変えるのは画面だけです。どのロールの制限も動かしません。Large Language Model (LLM) の呼び出しを加えず、判定には触れず、アプリごとの設定も加えません。

## 検討した代替案

| 代替案 | 採らなかった理由 |
|---|---|
| Settings をモーダルのまま、タブだけを左の一覧に変える | モーダルは開く前の画面を覆い、アドレスがなく、戻るボタンも効きません。一覧にしても、全画面が与える以上のものは得られません |
| Admin を Settings の中の、もう1つの一覧のグループにする | 依頼は別のボタンでした。個人の選択とサーバーの事実を1つの一覧に混ぜると、いま AI プロバイダーが探しにくい原因が残ります |
| Admin ボタンを admin ロールにだけ見せる | viewer は、Server 項目がいま見せているサーバーのバージョンと同時実行数の上限を失います。各項目はすでに自分の制限を持つので、ボタンを隠しても制限は増えません |
| Settings と Admin の画面でも5つの上部タブを見せておく | 選択肢がまた7つに見え、5つのタブのどれも選択中として示せません。専用のバーは、日常の画面を離れたことを伝えます |
| 内部 id は `author` のまま、ラベルだけを変える | 画面の名前とテスト id が食い違い、テストを読む人が読み替えることになります。どのアドレスもこのタブを指さないので、改名しても保存済みのリンクは壊れません |
| Run、Record、Crawl も左の一覧にする | この3つは、すべての欄を共有する1つのフォームのモードです。一覧にすると、3つの画面があるように見えます |

## 進捗

> 作業の進行に合わせて更新します。チェックリストは、*詳細設計* の MECE な作業分解を写したものです
> （作業の単位ごとに1つの項目）。ログは、何がいつ変わったかを古い順に記録し、PR へリンクします。

- [x] 一覧と詳細の部品を共有のカタログと参照ページに加える。選んだ項目、隠れた項目、狭いウィンドウの状態を持たせる。
- [x] Settings と Admin の画面の土台：**Back** つきの専用バー、アドレス、ブラウザーの履歴。
- [x] モーダルに代わる Settings 画面。Config、AI、Secrets、Orgs、Theme の項目を持つ。
- [x] Admin 画面とヘッダーの Admin ボタン。Server、Design、Theme editor の項目を持つ。
- [x] サブバーに代わる、左の一覧の Insights。
- [x] ラベルと id の Author を Authoring に改名する。
- [x] テスト：各画面と Back ボタンの `demos/serve-ui/` シナリオ。旧 id を指す `tests/serve/` の UI テスト。
- [x] ドキュメント：`docs/web-ui.md` と `docs/ja/web-ui.md`。

ログ：まだ記録はありません。

## 参考

- [BE-0555](../BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings-ja.md)：この項目がナビゲーションの整理を仕上げる、元の項目。
- [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system-ja.md)：共有の部品を持つデザインシステム。
- [BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url-ja.md)：新しいアドレスが解析の規則に倣う共有アドレス。
- [BE-0191](../BE-0191-pluggable-theme-system-serve-ui/BE-0191-pluggable-theme-system-serve-ui-ja.md)：エディタが Admin に移るテーマ機構。
- [`docs/ja/web-ui.md`](../../docs/guides/web-ui.md)：Web インタフェースの現在の説明。
