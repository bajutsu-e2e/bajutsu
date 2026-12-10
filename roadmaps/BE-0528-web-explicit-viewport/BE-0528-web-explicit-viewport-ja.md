[English](BE-0528-web-explicit-viewport.md) · **日本語**

# BE-0528 — web ターゲットの viewport を user agent を変えずに指定する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0528](BE-0528-web-explicit-viewport-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0528") |
| 実装 PR | [#2678](https://github.com/bajutsu-e2e/bajutsu/pull/2678) |
| トピック | プラットフォーム対応 |
<!-- /BE-METADATA -->

## はじめに

web の[ターゲット](../../docs/reference/glossary.md)は、ブラウザのウィンドウサイズを Playwright のデバイスプリセット名で指定します。プリセットは、user agent（UA）、タッチ入力、モバイルフラグも一緒に置き換えます。この提案は、そうした副作用なしにサイズを指定する手段を、次の 2 か所に加えます。

| 場所 | 内容 |
|---|---|
| target の設定 | `runsOn.browser` に `viewport`（幅と高さ）と、任意の `deviceScaleFactor` を加えます。target のすべてのシナリオが、デスクトップの UA とポインタ入力のまま、そのサイズで始まります。 |
| `setViewport` ステップ | シナリオの途中でページのサイズを変え、ページが新しいサイズを報告するまで待ちます。新しい capability を必要とし、web だけで動きます。 |

## 動機

[BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation-ja.md) では、`runsOn.browser.emulate` に Playwright のデバイスプリセットを指定できます。プリセットは、viewport、device scale factor、`is_mobile`、`has_touch`、UA の 5 つをまとめて変えます。[BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation-ja.md) の設計には、viewport を指定できる明示モードも書かれていました。しかし出荷されたのはプリセットだけで、「デスクトップで幅 768 ピクセル」とは指定できません。また、[BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation-ja.md) は `setViewport` ステップを名指しで却下しました。命令的なリサイズが、シナリオ途中の非決定的な変化を招くという理由です。この項目は、その決定を覆し、理由には設計で答えます。リサイズの後には条件待ちを置き、各シナリオは target のサイズの新しいブラウザで始まります。

この不足から、4 つの要望が生まれます。

| 要望 | 内容 |
|---|---|
| レスポンシブの境界幅 | Cascading Style Sheets（CSS）のブレークポイント（768、1024、1440 ピクセルなど）の前後で、レイアウトが切り替わるかを確かめたい。境界幅に合うプリセットはありません。 |
| UA を変えずに幅だけ変える | UA でモバイル版を出し分けるアプリでは、プリセットが幅と UA を同時に変えます。幅の検証と UA の検証が混ざります。デスクトップの UA のまま狭い幅を見たい場合もあります。 |
| リサイズ時の挙動 | 実行中のリサイズに反応するページがあります（メニューを畳む、入力中の下書きを保つなど）。target 単位のサイズはシナリオの間に変わらないため、この経路を試せません。 |
| visual baseline の安定 | baseline の画像は、ピクセルサイズとスケールに依存します。プリセットの中身は Playwright の更新で変わりえますが、固定した数値は変わりません。 |

出荷後は、観測できる 2 つの差で効果を確かめられます。`viewport: { width: 768, height: 1024 }` を指定した target は、before と after のスクリーンショットをそのサイズで撮ります。ページが報告する UA はデスクトップのままで、タッチも有効になりません。`setViewport` ステップの後は、次のスクリーンショットが新しいサイズになり、`window.innerWidth` が新しい幅を報告します。

## 詳細設計

### target の設定

`runsOn.browser` に、任意のキーを 2 つ加えます。

```yaml
targets:
  web-tablet-width:
    platform: web
    runsOn:
      browser:
        kind: [chromium, firefox, webkit]
        viewport: { width: 768, height: 1024 }
        deviceScaleFactor: 1
```

`viewport` は、正の整数の `width` と `height` を取り、両方とも必須です。`deviceScaleFactor` は正の数を取ります。どちらのキーも単独で指定できます。両方を省略した target は、現在と同じコンテキストになるため、そのまま動きます。

**`emulate` との関係。** プリセットは、自身の viewport とスケールを持っています。`emulate` にプリセットを指定した target が新しいキーも指定すると、1 つの問いに 2 つの答えが生まれます。設定の読み込みは、この組み合わせを、両方のキー名を示すエラーで失敗させます。上書きを認めると、プリセットが想定しないサイズにモバイルの UA が載ります。この項目が取り除くのは、その混ざった状態です。デフォルトの `emulate: desktop` は、新しいキーと自由に組み合わせられます。

**コンテキストの作成。** ドライバーは、`viewport` と `device_scale_factor` を `new_context` に渡します。既存の `reduced_motion="reduce"` と並べます。ほかのエミュレーション項目は設定しません。UA、`is_mobile`、`has_touch` はデスクトップの値のままです。ドライバーは開始時に値を解決します。そのため、`reset_context` と `relaunch` は同一のコンテキストを作り直します。値は、`emulate` がすでに通る経路を通ります。経路は `make_driver`、`WebEnvironment.start`、doctor の画面プローブです。

**ブラウザマトリックス。** `kind` のリストや `--browsers` は、同じ target をブラウザごとに 1 回実行します。どのブラウザも同じ `viewport` を受け取ります。1 つのシナリオのスクリーンショットは、マトリックスの全体で同じサイズになります。

### `setViewport` ステップ

```yaml
steps:
  - setViewport: { width: 375, height: 812, timeout: 5 }
  - assert:
      - visible: { id: menu-toggle }
```

このステップは、target のキーと同じ `width` と `height` を取ります。ドライバーは、ページに対して Playwright の `set_viewport_size` を呼びます。その後、`window.innerWidth` と `window.innerHeight` が新しいサイズを報告するまで待ちます。ほかの条件待ちのステップと同じく、このステップは待ちの上限を秒で示す `timeout` を必須とします。そのため、作成者が上げられる数値は常にシナリオに書かれます。この待ちは条件待ちで、固定の待ち時間は入りません。ページがサイズを報告しない場合、ステップは両方のサイズをメッセージに含めて失敗します。

このステップが変えるのは viewport だけです。Playwright は、スケール、UA、タッチ入力をコンテキストの作成時に固定し、動いているページではこれらを変えられません。そのため、ステップは `deviceScaleFactor` を受け付けません。プリセットを切り替えるステップには新しいコンテキストが必要で、ページの状態が失われます。

**リサイズの有効範囲。** リサイズは、シナリオの終わりまで続きます。`relaunch` ステップは同じページを開き直し、新しいサイズを保ちます。各シナリオは target の設定から作った新しいブラウザで動くため、target のサイズで始まります。クロールの `reset_context` と `relaunch` も、同じ値からコンテキストを作ります。2 つのシナリオが、実行の順序に依存することはありません。

**capability による制限。** このステップは、新しい capability の `viewportResize` を必要とします。Playwright ドライバーは、この capability を `CAPABILITIES` に含めます。実行時の capability の集合は、`capabilities_for_run` が作ります。この関数は、iOS の実機向けバックエンドですでに設定に応じた絞り込みをしています。target の `emulate` がプリセットを指定するときは、この関数が `viewportResize` を集合から外します。動いているドライバーの `capabilities()` も同じように絞り込むため、2 つの集合は一致します。`emulate` にプリセットを指定したコンテキストは `is_mobile` を設定するため、ページ自身の viewport の meta タグがレイアウトの幅を決めることがあります。すると報告されるサイズが指定値と一致せず、正しいリサイズでも待ちがタイムアウトします。iOS と Android のバックエンドは、この capability を宣言しません。capability のプリフライトは、別のバックエンドでこのステップを使うシナリオを、シナリオの開始前に失敗させます。ステップの位置は、`navigate` と同じく `_deep_step_locations` で集めます。この走査は、`web:` や `app:` のブロックと割り込みの中で入れ子になったステップにも届きます。`selectOption` が使う浅い走査では、入れ子の `setViewport` が通り抜け、遅い失敗になります。設定の読み込みが target のキーとプリセットの併用を拒むのと同じく、この検査はプリセットを指定した target でのステップを拒みます。serve のルーティングは静的なままです。ルートは target の設定を持たないため、`web` のルートは `viewportResize` を宣言します。プリセットの target のジョブは web のワーカーに届き、そのワーカーの実行時のプリフライトが、シナリオの開始前にステップを拒みます。

**コード生成。** Playwright のジェネレーターは、このステップに対して `page.setViewportSize` を出力します。XCUITest と UI Automator のジェネレーターは、`navigate` と同じく、web 専用で生成しないことを示す `// TODO` 行を出力します。

### visual baseline

あるサイズで記録した baseline は、別のサイズの画像と一致しません。visual の比較は、この場合をすでにサイズ不一致として報告します。baseline のパスは、`paths.baselines` と、シナリオが指定するファイル名で決まります。同じシナリオを走らせる 2 つの target は、それぞれが `paths.baselines` を持たない限り同じ baseline を読みます。`viewport` や `emulate` のプリセットを指定する target は、自分専用の `paths.baselines` を持つことにします。この規則はドキュメントに書き、baseline のパスの決め方は変えません。1 つのシナリオの中では、`visual` のアサーションがそれぞれ baseline のファイル名を指定します。`setViewport` の前と後のアサーションには、別の名前が必要です。同じ名前を使うと、比較はサイズ不一致を報告します。

### 作業分解（MECE）

| 作業 | 内容 |
|---|---|
| 設定項目 | web のブラウザモデルに `viewport` と `deviceScaleFactor` を加え、値の範囲を検査します。`emulate` のプリセットとの組み合わせは失敗にします。`unpack_conditions` が条件として扱わないキーの一覧に、`emulate` と並べて 2 つのキーを加えます。 |
| コンテキストへの反映 | 値を `new_context` に渡し、`reset_context` と `relaunch` をまたいで保ちます。 |
| `setViewport` ステップ | シナリオのスキーマとハンドラーにステップを加えます。リサイズの後、必須の `timeout` の範囲で、報告されたサイズを待ちます。 |
| ドライバーのインタフェース、capability、コード生成 | `Driver` Protocol に `set_viewport` を加えます。web 以外の各ドライバー（XCUITest、XCUITest live、adb、WebView）には、`UnsupportedAction` を送出するスタブを置きます。fake ドライバーは、`selectOption` や `navigate` と同じくリサイズを記録して `viewportResize` を宣言し、ハンドラーのテストに使えるようにします。tracing のラッパーがメソッドを転送するよう、`_TRACED_METHODS` に `set_viewport` を加えます。Playwright ドライバーの `CAPABILITIES` に `viewportResize` を加えます。プリセットの target では、`capabilities_for_run` と動いているドライバーの `capabilities()` からこれを外します。ルートと実行時の集合が常に一致するとする `capabilities_for_route` の docstring を更新します。ステップの位置は `_deep_step_locations` で集めます。Playwright のジェネレーターでステップを出力し、ほかのジェネレーターでは web 専用の `// TODO` 行を出力します。 |
| テスト | コンテキストの引数、変わらないデフォルト、衝突エラーを確かめます。マトリックスの全ブラウザで同じサイズになることと、reset と relaunch をまたぐ安定性も確かめます。ステップの待ちとタイムアウトのメッセージ、次のシナリオが target のサイズで始まることも確かめます。モバイルのバックエンドでのプリフライトと、プリセットの target で `capabilities_for_run` が `viewportResize` を外すことも確かめます。モバイルの target で `web:` ブロックに入れ子になった `setViewport` も確かめます。`viewportResize` のドライバー適合テストを加え、capability を持たないバックエンドが `UnsupportedAction` を送出することを確かめます。 |
| ドキュメント | キーを `docs/configuration.md` と `docs/drivers.md` に、ステップをシナリオのリファレンスに書き、`docs/ja/` の対応ページも更新します。プリセットとの併用を禁じる規則と、サイズを指定した target が専用の `paths.baselines` を持つ規則も書きます。`setViewport` の前後の `visual` アサーションには別の baseline 名が必要なことも書きます。 |

この提案は、prime directives の範囲に収まります。viewport は固定のデータで、ステップの待ちは条件待ちなので、run と CI のゲートにモデルは入りません（原則 1）。固定のサイズと、待ちを伴うリサイズが、レイアウトの再現性を保ちます（原則 2）。サイズは target の設定に置き、ステップはほかの web 専用ステップと同じ capability の制限を通ります（原則 3）。

## 検討した代替案

| 案 | 採らなかった理由 |
|---|---|
| 近いプリセットを使う | プリセットは、サイズと一緒に UA とタッチ入力も変えます。この項目が取り除く混在そのものです。 |
| プリセットの UA を残し、`viewport` で上書きする | プリセットが想定しないサイズにモバイルの UA が載ります。組み合わせを失敗にすれば、意味が 1 つに決まり、テストも 1 つで済みます。 |
| 設定で独自のプリセットを定義する（例：`devices: { tablet-width: { viewport, userAgent } }`） | 柔軟ですが、よくある「幅だけ変えたい」には大げさです。ここで提案するキーを壊さずに、あとの項目で加えられます。 |
| target の設定だけにし、ステップを設けない | [BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation-ja.md) は、実行中の環境を安定させるために、ステップを却下しました。しかし target 単位のサイズでは、リサイズ時の挙動を試せません。このステップは新しいサイズを待ち、各シナリオを target のサイズから始めるので、必要な安定は保たれます。 |
| 実行中にプリセットを切り替えるステップ | プリセットは UA とタッチ入力を変えるため、新しいコンテキストが必要です。新しいコンテキストはページの状態を失うので、このステップは relaunch と変わらなくなります。 |

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 設定項目（`viewport` と `deviceScaleFactor`、`emulate` との衝突検査）
- [x] コンテキストへの反映（`new_context` の引数、`reset_context` と `relaunch` をまたぐ安定性）
- [x] `setViewport` ステップ（スキーマ、ハンドラー、サイズの待ち、必須の `timeout`）
- [x] ドライバーのインタフェース、capability、コード生成（`set_viewport`、`viewportResize`、ジェネレーター）
- [x] テスト
- [x] ドキュメント（`configuration.md`、`drivers.md`、シナリオのリファレンス、両言語、baseline の規則を含む）

ログ：

- [#2678](https://github.com/bajutsu-e2e/bajutsu/pull/2678) — 6 つの単位を 1 つの変更でまとめて実装しました。ステップの失敗メッセージには、要求したサイズに加えて、ページが返したサイズも示します。actuation の記録には、新しい `window` チャネルを使う `setViewport` ジェスチャを加えました。`platform-parity.md` のテストはすべての capability トークンに行を求めるため、このページにも `viewportResize` の行を加えました。

## 参考

- [BE-0228 — Web device mode (desktop / mobile emulation)](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation-ja.md)
- [BE-0076 — Selectable browser engines & cross-browser compatibility matrix (web backend)](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines-ja.md)
- [Playwright — viewport と device scale factor](https://playwright.dev/python/docs/emulation#viewport)
- [configuration.md](../../docs/reference/config.md)
- [drivers.md](../../docs/internals/drivers.md)
