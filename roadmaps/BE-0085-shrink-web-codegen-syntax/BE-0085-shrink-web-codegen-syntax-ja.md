[English](BE-0085-shrink-web-codegen-syntax.md) · **日本語**

# BE-0085 — web（Playwright）codegen の未対応構文の縮小

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0085](BE-0085-shrink-web-codegen-syntax-ja.md) |
| 提案者 | [@hirosassa](https://github.com/hirosassa) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0085") |
| 実装 PR | [#287](https://github.com/bajutsu-e2e/bajutsu/pull/287) |
| トピック | codegen 網羅性 |
<!-- /BE-METADATA -->

## はじめに

本項目は、**Playwright（web）codegen エミッタ**が素の `// TODO` に落とす構文の範囲を減らします。XCUITest エミッタについて同じことを行う
[BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md) の web 版です。

## 動機

`codegen` は、通過したシナリオを出力先フレームワークの流儀のネイティブテストに変換します。出力先は XCUITest（Swift）と、
[BE-0062](../BE-0062-playwright-codegen/BE-0062-playwright-codegen-ja.md) 以降は Playwright（TypeScript）です。
どちらも、いまは 1 つの共有シナリオウォークの背後にあります（[BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification-ja.md)）。
エミッタが翻訳できない構文は失敗ではなく `// TODO` になるので、出力は常にコンパイルでき、レビュー可能です。ただし `// TODO` の
1 行ごとに人手の移植が発生します。

[BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md) は、XCUITest エミッタのフォールバック処理を磨きました。複合セレクタは構造的に写され、忠実な形が無い構文はエンドポイントと理由を
明記した**ラベル付き** `// TODO` を出します。Playwright エミッタ（`bajutsu/codegen_playwright.py`）は同じ面で遅れています。

- ネットワークの `request` アサーションと `until: { request }` 待機は、素の `// TODO`（`"network 'request' assertion (no bajutsu runtime in the emitted test)"`）を出し、**エンドポイントも正確な理由も示しません**。しかも、早々に諦めた文言です。Playwright には第一級のネットワーク傍受があるので、これらの構文は web では
本当はマッピング不能ではありません（後述）。
- `requestSequence` と `responseSchema` アサーションは汎用の `// TODO: unsupported assertion` に落ち、何も名指ししません。
- locator ビルダが描画できないセレクタ（`within`、描画できない glob、trait の組み合わせ）は、レビュアが対処できる理由の無い素の `// TODO: unsupported selector` を出します。

XCUITest エミッタは、ネットワーク構文をラベル付けすることしかできませんでした。オンデバイスのランナーにネットワーク傍受の口が無いためです。
一方、Playwright はそれらを忠実に生成できます。この違いが、本項目を [BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md) の単なる複製以上にしています。web エミッタは、iOS 側が文書化するしかなかった欠落を
*塞ぐ* べきです。

## 詳細設計

統制ルールは [BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md) と同じです。構文がフォールバック集合から抜けるのは、**忠実で決定的かつ AI 非依存**の構造マッピングが存在するときに限ります。
そうでなければ `// TODO` のまま、ただし何をなぜ残すのかを明記したラベル付きにします。決定的な `run` / CI ゲートには変更を加えません。
本項目が影響するのは codegen の出力だけだからです。

- **ネットワーク `request` / `until: { request }` → 忠実にマッピング。** Playwright はネットワークをネイティブに観測します。リクエストマッチャ（`method` / `url` / `urlMatches` / `path` / `pathMatches` / `status`）を Playwright の `Request` / `Response` に対する述語にし、`await page.waitForResponse(r => …)`（リクエストのみを検査するなら `waitForRequest`）として出力します。`until: { request }` 待機は同じ `waitForResponse` をステップのタイムアウトで包んだものです。`status` は `response.status()` を、`bodyMatches` は `response.text()` / `request.postData()` を見ます。このマッピングはマッチャの構造的な翻訳であり、推測を含みません。そのため、ラベル付けにとどまらず *生成* の対象になります。
- **`requestSequence` → 順序付きの `waitForResponse`。** 要素ごとに 1 つの待機を順番に出します（sequence アサーションは順序が眼目で、ランタイムの検査と対応します）。
- **`responseSchema` → ラベル付き `// TODO`。** レスポンスボディを JSON Schema で検証するには、生成テストにスキーマライブラリ（生成ファイルが前提にすべきでない外部依存）が要ります。そこで `// TODO` のままにします。ただし、素の「unsupported assertion」ではなく、[BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md) のネットワーク TODO と同様にエンドポイントとスキーマファイルを明記したラベル付きにします。
- **未対応セレクタ → ラベル付き `// TODO`。** locator ビルダが None を返すとき（`within` の幾何的包含、描画できない glob、対応外の trait 組み合わせ）、素の「unsupported selector」ではなく、*どの* セレクタが *なぜ* Playwright locator を持たないのかを明記した `// TODO` を出します。[BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md) が XCUITest 側に与えたのと同じ誠実な欠落の扱いです。

エンドポイント記述は `bajutsu.assertions.request_label` を再利用します。これは、ランナー、coverage、XCUITest エミッタがすでに共有しているマッチャ記述です。
したがって、生成コメントはバックエンド間で同一表記になります。

作業は [BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md) と同じく漸進的で、1 構文を 1 つの小さな PR で扱います。各スライスは、Linux ゲート上の golden codegen テストと共に出します。
codegen は純粋なので、生成テキストの検証にブラウザは不要です。

## 検討した代替案

- **web エミッタを XCUITest と同様に扱い、ネットワーク構文を *ラベル付け* するだけにする。** 却下。Playwright のネイティブなネットワーク傍受を捨ててしまいます。この能力があるからこそ、web エミッタは、iOS エミッタにはできない本物のアサーション生成ができます。ラベル付けは本当にマッピング不能なもの（`responseSchema`、描画できないセレクタ）向けのフォールバックであり、`request` / `until` 向けではありません。
- **未対応構文で `// TODO` を出す代わりに生成を失敗させる。** [BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md) と同じ理由で却下。失敗させると、出力は常にコンパイルできるという codegen の約束を壊し、1 つの未マッピング構文がフローの残り全体の出力をブロックします。
- **すべての欠落をベストエフォートの推測で埋める**（例: `within` を最も近い描画可能な locator で近似）。却下。推測は決定性に反し、誤った理由で成功するテストを生みます。[BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md) が記録する prime directive の懸念と同じです。
- **[BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md) に畳み込み、独立項目にしない。** [BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md) の詳細設計は XCUITest 固有（NSPredicate / `simctl`）で、web のマッピングは本質的に異なります（Playwright が対応するネットワーク構文を *生成* します）。同じ `codegen 網羅性` トピックの兄弟項目にすれば、統制ルールを共有しつつ各エミッタの設計を読みやすく保てます。

## 進捗

- [x] ナビゲーション前のやり取り記録。`page.on('requestfinished', …)` が `{ method, url, status, body }` を `exchanges` 配列へ積み（ランタイムの web コレクターがフックするのと同じイベントです）、生成したアサーションがその配列を読みます。
- [x] アサーションのマッピング。`request` は時点検査（`toBe(count)` または `some(...)`）、`until: { request }` は `expect.poll` の下限、`requestSequence` は順方向の走査、`responseSchema` はラベル付き `// TODO` です。
- [x] 記録したやり取りに対する述語。`path` / `pathMatches` は `new URL(e.url).pathname`、正規表現は `RegExp.test`、`status` は `e.status` を見ます。`bodyMatches` は `e.body !== null` をガードします。

## 参考

- `bajutsu/codegen_playwright.py` ：web エミッタと現在の `// TODO` 箇所。`bajutsu/assertions.py` の `request_label` は、共有のマッチャ記述です。
- [BE-0026](../BE-0026-shrink-unsupported-syntax/BE-0026-shrink-unsupported-syntax-ja.md)（XCUITest 版と統制ルール）、[BE-0062](../BE-0062-playwright-codegen/BE-0062-playwright-codegen-ja.md)（Playwright ターゲット）、[BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification-ja.md)（共有エミッタウォーク）。
- [docs/codegen.md](../../docs/guides/codegen.md)。
