[English](BE-0591-ios-device-log-noise-scope.md) · **日本語**

# BE-0591 — iOS のデバイスログから Bajutsu 自身のクエリ出力を除く

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0591](BE-0591-ios-device-log-noise-scope-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装中** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0591%22) |
| 実装 PR | [#3266](https://github.com/bajutsu-e2e/bajutsu/pull/3266) |
| トピック | プラットフォーム対応 |
| 関連 | [BE-0424](../BE-0424-app-crash-diagnostics/BE-0424-app-crash-diagnostics-ja.md), [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario-ja.md), [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md), [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark-ja.md) |
<!-- /BE-METADATA -->

## はじめに

iOS Simulator のシナリオ単位の `deviceLog` インターバルは、Simulator 全体の info レベルのログを `device.log` に流し込みます。そのファイルの行の 3 分の 2 は、Bajutsu 自身が生む出力です。XCTest のアクセシビリティクエリのトレースで、ランナーのクエリに応じて書き出されます。書くのは主にアプリのプロセスで、残りは SpringBoard と `testmanagerd` です。本項目では、iOS の捕捉がデフォルトでこの 1 分類だけを除き、ほかのプロセスはすべて残します。

先に計測したのは、元の問いが「捕捉を小さくすれば実行時間が目に見えて減るか」だったからです。結果は、減る量が小さいというものでした。秘密情報のマスク処理に使う時間は 1 MB あたり約 40 ms で、停止経路の約 60 ms はほぼ安全確認に使われています。捕捉を対象アプリだけに絞るとバイト数はもっと減りますが、障害の調査者が必要とする SpringBoard とライフサイクル系のデーモンも落ちます。そのため本項目は、含める側ではなく除く側で絞り、時間の削減は約束せず上限として述べます。

## 動機

showcase の 11 シナリオの実行（iPhone 17 Pro、iOS 27.3）では、全体 94 秒のうち 56 秒がシナリオ間でした。ドライバー側の時間は [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) と [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario-ja.md) がすでに追跡しています。本項目が問うのは、境界の時間のうち `deviceLog` の捕捉が占める分と、捕捉を絞れば縮むかどうかです。問いは捕捉の中身であり、開始のタイミングではありません。動画とログの同時開始は別の項目（プルリクエスト [#3099](https://github.com/bajutsu-e2e/bajutsu/pull/3099)）が扱います。

### 計測した内容

計測には 3 つを使いました。実行 `20261215-123334` の 11 個の `device.log`、リースした新しい Simulator、`start_device_log` と `Interval.stop` の本番コードです。実行全体は新たにトレースしていません。ログストリームのコストはシナリオに依存しないため、リースした端末で本番の関数を直接呼べば切り分けられます。

| 量 | 結果 |
|---|---|
| シナリオごとの `device.log` のサイズ | 0.39–3.97 MB、合計 15.4 MB と 124,845 行 |
| `scrub_reserved`のマスク処理 | 約 40 ms/MB、シナリオごとに 18–158 ms、11 個で 0.63 秒 |
| ファイルの読み込み | シナリオごとに 2 ms 未満 |
| 開始時の最初の 1 バイトまで | 中央値 0.29–0.75 秒、外れ値は最大 2 秒 |
| 停止：シグナルから終了まで | 約 15 ms |
| 停止：`lsof` の孤児確認 | 中央値 40–60 ms、停止の 80％ |

開始時間は predicate にほとんど左右されません。10 回の開始を交互に 2 周した結果、絞らないストリームの中央値は 0.62 秒と 0.74 秒で、predicate 付きの 2 本は 0.29–0.52 秒でした。1 つの群の内側のばらつき（0.29–2.0 秒）が群間の差より大きいため、本項目は開始時間の短縮を主張しません。

### ログの中身

各行を書いたプロセスに帰属させ、継続行は直前の行に含めました。11 個のファイル全体の内訳は次のとおりです。

| 出どころ | 行 | バイト |
|---|---|---|
| アプリのプロセス、XCTest のクエリトレース（`com.apple.dt.xctest`、カテゴリ `Default`） | 50.6％ | 31.9％ |
| アプリのプロセス、それ以外 | 7.6％ | 11.2％ |
| SpringBoard、それ以外 | 3.6％ | 4.7％ |
| `testmanagerd`、同じトレース | 8.5％ | 6.4％ |
| SpringBoard、同じトレース | 7.7％ | 12.7％ |
| `testmanagerd`、それ以外 | 2.8％ | 4.0％ |
| `runningboardd`、`ReportCrash` などのライフサイクル系 | 1.3％ | 1.9％ |
| そのほかのシステムプロセス | 17.9％ | 27.2％ |

支配的なのはクエリトレースで、書くプロセスは 3 つあります。ランナーがクエリを発行するたびに、アプリのプロセスが、要求の受信、クエリの評価、ルート要素のスナップショット取得を書き出します。同じクエリは、アクションログとドライバー呼び出しトレース（[BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario-ja.md)）にも記録されます。つまりログは、実行がすでにより扱いやすい形で持つ情報を繰り返しています。

### ファイルの読み手

- レポートは、Device Log パネルに最後の 2,000 行を表示する。計測した実行では、その 54％ がアプリのプロセスのクエリトレースで、アプリのそれ以外の行は 3.7％ だった。
- serve の証跡ビューは、ファイルへのリンクを張る。
- `bajutsu triage` は、マニフェストの証跡の種別を読み、`device.log` は開かない。
- クラッシュ診断（[BE-0424](../BE-0424-app-crash-diagnostics/BE-0424-app-crash-diagnostics-ja.md)）は、iOS のクラッシュをこのログではなく `.ips` レポートから取る。
- タッチモニターは独立した `log stream` を持ち、`device.log` を読まない。

残る読み手は、障害を調べる人間です。忠実度が設計を縛るのは、この読み手のためです。

### 確認できる成果

本項目が出荷されると、showcase のシナリオの `device.log` は約 51％小さくなります（除外する分類を、書く 3 つのプロセスすべてで測った割合です）。レポートの末尾 2,000 行の表示では、アプリとシステム由来の行の割合が増えます。1 つの deviceLog シナリオで減る時間は、マスク処理の約 0.08 秒が上限です。本項目の価値は、証跡が読みやすくなることと成果物が小さくなることにあります。時間の削減は小さな副産物であり、56 秒の境界を縮める手段ではありません。

## 詳細設計

設計は 3 つの単位から成り、互いに重なりません。

1. **Simulator のストリームのデフォルト predicate。** `--log-predicate` が空のとき、iOS の捕捉は、リストの後に示す predicate を渡す。定数は `device_log_cmd` の隣に置く。この predicate は、どのプロセスのその組も除く。このコマンドを使うのは Simulator の経路だけなので、Android と web には影響しない。predicate が指すのはアプリではなくドライバーの仕組みであり、アプリ非依存の原則は守られる。`log stream` がこの predicate を受け付けることは、リースした端末で確認した。除外する割合は記録済みのログから出したもので、単位 3 が実際の実行で確かめる。
2. **明示した predicate は優先される。** 空でない `--log-predicate` は、そのまま使う。同名の CI 入力も同じである。完全なログがほしい調査者は `TRUEPREDICATE` を渡す。設定キーとモードは増えない。
3. **計測とドキュメント。** [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark-ja.md) のベンチマークで、交互の 30 回以上の実行を使って計測をやり直す。トレース付きの showcase 実行で削減したバイト数を記録し、証跡ガイド、捕捉を説明するリファレンス、`TRUEPREDICATE` を説明する [CI ガイド](../../docs/guides/ci.md)を更新する。

デフォルトの predicate は次のとおりです。

```text
NOT (subsystem == "com.apple.dt.xctest" AND category == "Default")
```

### 調査者が失うもの

単位 1 が取り除くのは、アプリのプロセスが書く XCTest のアクセシビリティクエリのトレースです。ランナーがどのクエリを発行して何に一致したかを知りたい読み手は、アクションログとドライバー呼び出しトレースを読みます。XCTest のフレームワーク自体をデバッグする読み手は、`TRUEPREDICATE` を渡します。SpringBoard と `testmanagerd` が失うのも、この分類の行だけです。SpringBoard のそれ以外の行（権限とシステムのアラート）、`runningboardd`（終了の理由）、アプリとフレームワークの行、そのほかのデーモンはすべて残ります。

### 用語

新しい用語はありません。デバイスログと証跡インターバルは、用語集の定義のまま使います。

## 検討した代替案

- **デフォルトでアプリのプロセスに絞る。** 行の約 58％、バイトの約 43％ が残る。クエリトレースはアプリのプロセスが書くので、これも残る。一方で SpringBoard（バイトの 17％）とライフサイクル系のデーモンが落ちる。アプリが消えた理由を説明するアラートと終了理由の行は、そこにある。削減できる量は、この損失に見合わない。
- **オプトインの `capture.deviceLog` モード。** シナリオあたり最大でも約 0.08 秒を減らすために設定項目が増え、利用者の全員がそれを知って選ぶ必要がある。
- **正常停止のあとの `lsof` 孤児確認を省く。** 確認の費用は 40–60 ms である。コードは意図して、停止のたびにこれを実行している。ゲストの最初の出力は、`simctl` がシグナルを転送できる状態にあることを保証せず、転送したかどうかはあとからホストに判別できない。次のシナリオに書き込み続けるストリームが漏れる危険に、この削減は見合わない。
- **read-and-rewrite の代わりにマスク処理をストリームで行う。** 読み込みは 2 ms 未満で、マスク処理の時間はパターンで決まり、I/O では決まらない。ストリーム化しても計測できる削減は出ない。
- **時間の面では小さすぎるとして却下する。** 時間だけなら際どい判断である。削減は、シナリオあたり約 5 秒の境界に対して、シナリオあたり最大 0.08 秒のマスク処理にとどまる。それでも項目を残すのは、証跡がよくなり、変更が小さく局所的だからである。
- **`targets.<name>` に対象ごとの predicate を置く。** 除外する分類はアプリではなくドライバーに由来する。対象ごとのデフォルトにすると、同じ文字列を全対象で繰り返す。さらに必要な対象は、`--log-predicate` で指定できる。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位 1：Simulator のストリームのデフォルト predicate
- [x] 単位 2：明示した predicate はデフォルトを置き換える
- [ ] 単位 3：計測とドキュメント

ログ：

- 2026-12-21：単位 1 と 2 を、単位 3 のドキュメント部分とともに実装しました（[#3266](https://github.com/bajutsu-e2e/bajutsu/pull/3266)）。単位 3 の
  計測には Simulator が必要なため、未完了のままです。

## 参考

- [BE-0424](../BE-0424-app-crash-diagnostics/BE-0424-app-crash-diagnostics-ja.md)：アプリのクラッシュ診断。このログではなく `.ips` レポートを読む。
- [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario-ja.md)：ランナーのクエリをすでに記録しているドライバー呼び出しトレース。
- [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning-ja.md) と [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark-ja.md)：レイテンシの計測と、単位 3 が再利用するベンチマーク。
- プルリクエスト [#3099](https://github.com/bajutsu-e2e/bajutsu/pull/3099)：動画とログの同時開始。捕捉の開始時刻を扱う。
