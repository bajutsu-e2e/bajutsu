[English](BE-0600-windows-host.md) · **日本語**

# BE-0600 — Windows で Bajutsu を動かす

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0600](BE-0600-windows-host-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0600%22) |
| 実装 PR | [#3289](https://github.com/bajutsu-e2e/bajutsu/pull/3289) |
| トピック | プラットフォーム対応 |
<!-- /BE-METADATA -->

## はじめに

Windows マシンで Bajutsu を動かす経路を2つ用意します。Windows に組み込まれた Linux 環境である
Windows Subsystem for Linux (WSL2) では、Linux で動く機能がすべて動きます。ネイティブ Windows では、web と Android の
`bajutsu run` が動きます。サーバー、ワーカー、フックのコマンドは、ネイティブ Windows では WSL2 を
案内して実行を拒否します。どちらの経路も GitHub Actions で動かすので、手元に Windows がなくても
壊れたことに気付けます。

## 動機

Bajutsu が操作する3つのプラットフォームのうち、web と Android は Mac を必要としません。この2つを
テストするチームは、Windows でも作業します。しかし本項目の前は、すべてのコマンドが Windows での
読み込み時に止まっていました。CLI が `pty` と `curses` を読み込み、Windows の Python はどちらも
同梱しないからです。共通のコードは、どちらのモジュールも必要としていませんでした。

Windows の利用者がどの経路を選べばよいかも、書かれていませんでした。ドキュメントは、web と Android の
バックエンドがどの OS でも動くと述べていました。Windows で動く検証はなかったので、この記述が
成り立たなくなっても気付けませんでした。

成果は Actions の画面で確かめられます。`E2E (windows)` ワークフローで、ネイティブ Windows の web と
Android の実行が成功します。WSL2 の中でも同じ2つの実行が成功します。

## 詳細設計

### 2つの経路

| 機能 | WSL2 | ネイティブ Windows |
|---|---|---|
| web と Android の `run` | Linux と同じ | 対応 |
| `serve`、`worker` | Linux と同じ | 終了コード2で拒否 |
| `hooks` のコマンド | Linux と同じ | デバイスを使う前に拒否 |
| iOS Simulator | Mac が必要 | Mac が必要 |

拒否する機能は POSIX の仕組みに依存しています。サーバーはファイルの所有者を確認します。ワーカーと
フックは、プロセスグループを使ってコマンドを止めます。部分的に移植すると、止められないプロセスを
起動するおそれがあります。早い段階で拒否するほうが安全です。

### 単位 1：ネイティブ Windows で起動する

XCUITest のタッチ監視は、端末を開く箇所で `pty` を読み込みます。`repl` コマンドは `curses` の画面を
使うときに読み込み、Windows では1行ずつの入力に切り替えます。標準出力と標準エラー出力は UTF-8 に
切り替えます。切り替えないと、パイプに流した `bajutsu --help` が文字コードのエラーで終わります。

### 単位 2：ネイティブ Windows で子プロセスを止める

Windows は子プロセスへ `SIGINT` を送れません。そこで画面録画は、手元の `adb` プロセスを終了させて
止めます。デバイス上のファイルは、`adb` 経由の既存の割り込みが完成させます。Windows には
プロセスグループがありません。`bajutsu mcp` から始めた実行が期限を過ぎると、`taskkill` でプロセスツリー
ごと終わらせます。
`adb`、Git、`claude` CLI の出力は、コードページによらず UTF-8 として読みます。

`adb` 経由の割り込みは、すでに仕上げに入った録画には送りません。Android の `screenrecord` は停止の
信号を1回だけ処理し、2回目で異常終了します。遅いデバイスでは、このとき再生できないファイルが残って
いました。WSL2 の試作で見つかり、Linux と macOS も同じ競合を抱えていました。

### 単位 3：WSL2 が必要な機能を拒否する

ホストの判定と案内文は、`bajutsu/common/native_windows.py` の1か所にまとめます。`serve` と `worker` は
ほかの処理より先に判定します。ターゲットかシナリオがフックのコマンドを宣言していれば、実行はデバイスを
確保する前に判定します。

### 単位 4：両方の経路を Actions で確かめる

1つのワークフローに5つのジョブを置きます。デモは1つのスクリプトで、Git Bash と Ubuntu の両方から動かします。

| ジョブ | プルリクエストで動く条件 | 確認すること |
|---|---|---|
| `native-web` | Python コアか web デモの変更 | パイプに流したヘルプ、web シナリオ、`doctor`、`serve` の拒否 |
| `native-android` | Windows 固有のコードの変更 | APK のビルド、エミュレータの起動、2つのシナリオ、録画 |
| `wsl-web` | Windows 固有のコードの変更 | WSL2 の中で、パイプに流したヘルプと web シナリオ |
| `wsl-android` | Windows 固有のコードの変更 | WSL2 の中で `native-android` と同じ内容 |
| `setup-script` | Windows 固有のコードの変更 | 両方の経路での単位 6、Windows 側から開く web UI |

どのジョブも、毎晩と手動の起動でも動きます。ワークフローは参考の信号であり、必須の検査ではありません。
GitHub が提供する Windows ランナーは、どちらのエミュレータでもハードウェア支援を使えます。
試作の実行で確認しました。

### 単位 5：経路を文書にする

新しいページ `docs/start/windows.md` は、入門のチュートリアルです。それぞれの経路について、
まっさらなマシンから最初の `PASS` までを案内します。`.gitattributes` の規則は、
シェルスクリプトの改行を LF に保ちます。この規則がないと、Git for Windows で取得したスクリプトが
WSL2 の中で動きません。

### 単位 6：1つのコマンドで準備する

`scripts/setup_windows.ps1` は、何もないマシンから `PASS` とレポートの表示まで進めます。何も指定しなければ
ネイティブ Windows を準備します。`-Route wsl` を付けると WSL2 を準備します。

- `winget` で Git と uv を入れるか、`wsl --install` で Ubuntu を入れる。
- Bajutsu を取得し、Chromium を入れ、web のデモを実行する。
- 足りないものだけを入れる。再起動のあとに再び実行すると、止まったところから続く。
- Android は含めない。Android SDK は大きく、ライセンスへの同意を人に求めるからである。

### 対象外

GitHub のランナーは、机の上の PC と同じではありません。スリープ、ファイアウォール製品、Home 版の
Windows、USB でつないだ端末は確かめていません。物理マシンでの確認は別の作業として残し、本項目の
完了条件には含めません。`wsl --install` が求めることのある再起動と、Ubuntu の利用者の作成も同じ扱いです。

ネイティブ Windows での `record`、`crawl`、`audit`、`mcp` は、どのジョブも動かしていません。

### 用語集

- **ネイティブ Windows**：WSL2 の外で、Windows そのものの上で Bajutsu を動かす形態。項目の置き場所は
  `docs/reference/glossary-drivers-platforms.md`

## 検討した代替案

| 代替案 | 採らない理由 |
|---|---|
| WSL2 だけに対応する | 作業はもっとも少ない。ただし WSL2 を禁じる職場の利用者が使えない。`run` の修正は小さい。 |
| 全機能をネイティブに移植する | `serve`、`worker`、フックに、プロセス、ロック、所有者の新しい実装が要る。WSL2 なら変更なしで動く。 |
| サーバーを別に置き、Windows はブラウザだけにする | 今でも使え、今後も使える。ただし別のマシンが要るので、自分の PC で動かす要望に応えない。 |
| Docker イメージを配る | Windows では結局 WSL2 が要る。エミュレータと `/dev/kvm` の間に層も増える。 |
| エミュレータは Windows、Bajutsu は WSL2 で動かす | 2つのネットワークをまたぐ `adb` とポートの転送が要る。WSL2 内のエミュレータなら不要である。 |

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解（作業の単位ごとに 1 つ）に対応し、ログには変更内容と時期（古い順）を PR へのリンクと
> ともに記録します。

- [x] 単位 1 — ネイティブ Windows で起動する。
- [x] 単位 2 — ネイティブ Windows で子プロセスを止める。
- [x] 単位 3 — WSL2 が必要な機能を拒否する。
- [x] 単位 4 — 両方の経路を Actions で確かめる。
- [x] 単位 5 — 経路を文書にする。
- [x] 単位 6 — 1つのコマンドで準備する。

ログ：2026-12-22、6つの単位を本提案と同時に実装した。

## 参考

- [BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs-ja.md)：Windows の `run` を同じプロセスで動かす経路
- [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability-ja.md)：ワーカーが報告する OS
- [Issue #3287](https://github.com/bajutsu-e2e/bajutsu/issues/3287)：起動時の読み込みの失敗
- [Issue #3288](https://github.com/bajutsu-e2e/bajutsu/issues/3288)：止められない Android の録画
- [Microsoft：WSL の詳細設定](https://learn.microsoft.com/windows/wsl/wsl-config)
