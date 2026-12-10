[English](BE-0376-degraded-device-quarantine-on-ordinary-failure.md) · **日本語**

# BE-0376 — キャプチャが止まったデバイスを、シナリオ自身のアサーションで失敗した場合にも隔離する

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0376](BE-0376-degraded-device-quarantine-on-ordinary-failure-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **却下** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0376") |
| トピック | Platform support |
| 関連 | [BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md)、[BE-0353](../BE-0353-xcuitest-adb-crash-retry-device-recovery/BE-0353-xcuitest-adb-crash-retry-device-recovery-ja.md)、[BE-0344](../BE-0344-xcuitest-device-recovery/BE-0344-xcuitest-device-recovery-ja.md) |
| 無効化 | [BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result-ja.md) |
<!-- /BE-METADATA -->

## はじめに

> **却下。隔離は CI では発火せず、ローカルでの効果も費用に見合いません。**
> `ios-e2e.yml` のジョブはすべて具体的な `--udid` を固定し、交換の段は `--udid booted` を要求します。予定している変更のどれを入れても、この設計は発火しません。そのため保留ではなく却下とします。CI で効かせるには、要求をプール経由で回す別の設計が必要です。下の Unit 2（結びつきの記録）は、赤い結果に停止の合図を記録する [BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result-ja.md) へ移します。

実行のパイプラインには、erase では回復しないところまで劣化した iOS Simulator から、シナリオを別のデバイスへ移す仕組みがあります。次の起動時に交換用のデバイスを要求する形で、[BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) が入れたものです。この昇格はクラッシュのハンドラの内部、`run_one` の `except BackendCrashError`（`bajutsu/runner/pipeline.py:452`）だけに置かれています。到達できるのは、試行が**クラッシュした**シナリオに限られます。

respawn 後の試行が最後まで走り、通常のアサーションで失敗したシナリオを考えます。このシナリオは、昇格に到達しません。昇格の条件となる合図が立っていても、結果は変わりません。合図とは、動画の録画で開始を確認できなかったという事実です。劣化したデバイスはそのままプールへ戻り、その実行の後続シナリオはすべてそのデバイスを借ります。

本提案は、通常の失敗の経路でも同じ合図を読み、その場でデバイスを隔離します。再実行は行わず、どのシナリオの判定も変えません。失敗したシナリオは失敗のままです。合図が決めるのは、後続のシナリオに**デバイス**を使わせ続けるかどうかだけです。

## 動機

劣化したデバイスは、いつもクラッシュという形で自分を明かすわけではありません。プルリクエスト [#1556](https://github.com/bajutsu-e2e/bajutsu/pull/1556) の `actuation (xcuitest)` ジョブに、その一部始終が記録されています。最初のシナリオは `GET /screenshot` のハングに2度当たりました。チャネルの fast-fail とパイプラインの respawn は、設計どおりに働きました。そのうえで、respawn 後の試行は普通に走り、待機で失敗しました。

```
step 1 (for_each): step 3 (wait): wait timeout: for {'id': ['horse.title', 'horse_title']} (20.0s)
```

健全なホストなら1秒足らずで終わる push 遷移に対して、20秒は長すぎます。同じジョブのログには、その理由が10本のシナリオすべてについて1回ずつ残っています。

```
recordVideo produced no new bytes in runs/.../scenario.mp4 within 20.0s
```

この警告は、証跡レイヤーがすでに記録している動画開始の確認です。[BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) は、まさにこの劣化を名指す合図として、この警告をリースに載せました。キャプチャのサービスが出力していないということは、デバイスが描画もしていないということです。合図は最初から最後まで立っていました。それでもパイプラインはデバイスを交換せず、2本目から10本目までのシナリオはそのデバイスの上で走りました。

交換されなかった理由は2つあり、本提案が扱うのはそのうち1つだけです。このレーンは udid を**固定**して走ります。`ios-e2e.yml` が `boot-simulator` の作った具体的な UUID を渡し、`.github/actions/bajutsu-e2e` がそれを `--udid <uuid>` として転送します。そのため `device_replacement_supported`（`bajutsu/backends.py`。`udid_spec == "booted"` を要求します）は `False` を返し、`can_replace` は実行を通じて `False` でした。

最初のシナリオは、合図が立った状態で実際に2度クラッシュしています。クラッシュのハンドラは `bajutsu/runner/pipeline.py:484` の `lz.video_start_stalled()` に到達しました。それでも昇格できなかったのは、後の失敗の形ではなく、udid の固定が理由です。はっきり書くと、この記録されたレーンでは、[BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) の段も本提案の新しいチェックも発火しえません。どちらも同じ判定の内側にあるからです。

したがってこの事例が示すのは、劣化の種類とその損失です。本項目が埋める隙間そのものは示していません。その隙間に到達するのは、udid を**固定しない**実行、つまり `--udid booted` です。`_resolve_lanes` は `--udid booted` を、1台のデバイスを1つの worker が使うプールに解決します。開発者の Mac はこの形を取ります。[BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) が対処を後続のリースへ委ねる論拠も、この形に依拠しています。そこでは、クラッシュのあと respawn した試行が通常のアサーションで失敗すると、劣化したデバイスがプールに残ります。立っている合図は、誰にも読まれません。

actuation レーン自身も恩恵を受けられるようにすべきでしょうか。udid を固定せずに走らせる方法と、デバイス1台の不変条件を担っている `booted` の制限を見直す方法があります。この設計上の問いは、本項目では決めません。*検討した代替案* を参照してください。

ここから2つの損失が生じます。本提案は、この2つを別々に扱います。

- **後続のシナリオがすべて、すでに劣化していると分かっているデバイスを引き継ぐ。** 1台の不調なデバイスが、ジョブ全体にわたる信頼できない結果の連なりに変わるのは、これが原因です。本提案が直すのは、こちらの損失です。
- **実行の判定がシナリオを責める。** `horse.title` の待機タイムアウトは、アプリまたはシナリオの欠陥として読めます。デバイスが描画していなかったという証拠は同じログの中にありますが、両者を結ぶものがありません。本提案は、こちらについては両者の結びつきを記録するにとどめます。これは意図した限定です。インフラ側の合図を根拠に赤い判定を緑へ変えることは、本提案が決してしてはならない唯一のことだからです（*遵守する原則* を参照）。

## 詳細設計

### 現在は読まれずに捨てられている合図

`Lease.video_start_stalled()`（`bajutsu/runner/pool.py:290`）は、そのリースの動画録画が開始を確認できたかどうかを、リースごとにすでに報告しています。`run_one` がこの合図を読むのは1箇所だけです。クラッシュのハンドラの内部で、強制 erase よりも交換の段を選ぶ場所です（`bajutsu/runner/pipeline.py:484`）。通常の経路、つまり `return self._run_on_lease(lz, handler, i, s, sid)`（`bajutsu/runner/pipeline.py:451`）は、この合図を参照せずにシナリオの `RunResult` を返します。

変更は、通常の経路でも合図を参照することです。結果を受け取り、シナリオが**成功しなかった**うえで合図が立っているときに、クラッシュのハンドラが要求したはずの交換を同じように要求します。結果はそのまま返します。

この条件は、クラッシュのハンドラがすでに計算している `can_replace` の判定（`bajutsu/runner/pipeline.py:360`）の内側に置きます。オペレータの `--no-erase`、シナリオの `reinstall: overwrite`、そして `device_replacement_supported`（`bajutsu/backends.py`）が定める udid 固定の実行と `appPath` の除外は、そのまま適用されます。この判定は呼び出し側が行います。除外はすべて設定だけで決まる形になっており、環境側が要求を再検査しなくて済むようにしてあるからです。この判定はデバイス1台のプールも保証します。後続のリースへ届く救済策を、その実行で唯一のデバイスへ着地させるのは、この保証です。

### 再試行ではなく隔離

要求はリース自身の `request_device_replacement`（`bajutsu/runner/types.py:73`。環境側のメソッドとの配線は `bajutsu/runner/pool.py:520`）を通します。[BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) がすでに作った仕組みです。要求はその場では何も実行せず、記録だけを残します。応じるのは**次の**起動です。劣化したデバイスをシャットダウンし、交換用のデバイスを作り、プールが保持しているものを新しい udid で付け直します。

失敗したシナリオについては、何も変わりません。走ったデバイスも、証跡も、判定もそのままです。変わるのは、そのあとのシナリオがどのデバイスを借りるかだけです。

対処が後続のリースへ着地するので、本提案は約束ではなく構造として判定から独立します。この合図から再実行へ至る経路が存在しないため、合図を上げたシナリオの成否が変わる経路も存在しません。

### 失敗した判定を条件に含める理由

引き金は合図だけではありません。シナリオが失敗していることも条件です。成功したシナリオは、動画がどうであれ、自動操作の経路が機能したことの証拠です。その下でデバイスを交換すると、うまくいっている実行にデバイスを1台費やすことになります。両方を求めることで、デバイスの新規作成は、すでにうまくいっていない実行に限られます。同じ抑制は、過去の2項目にも見られます。

- [BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) は、一度きりのクラッシュに対して erase の段を先に置きます。
- [BE-0344](../BE-0344-xcuitest-device-recovery/BE-0344-xcuitest-device-recovery-ja.md) は、`bajutsu-recovered-*` デバイスが開発者の Mac に残す痕跡を検討しています。

同じ理由で、許容量にも上限が要ります。ただし、[BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) のシナリオ単位の許容量が抑えるのは、1本のシナリオが作れる台数だけです。その下でも、慢性的に止まるホストは失敗したシナリオごとに1台ずつ作ります。Unit 0 では、次の2点を決めます。

- シナリオ単位の上限で実際に足りるのか、この経路には実行単位の上限が要るのか
- この呼び出し箇所が、クラッシュのハンドラ自身の `replaced` の許容量を消費するのか

許容量を共有すれば、同じシナリオでクラッシュがすでに昇格していた場合に、隔離は何もしなくなります。共有しなければ、1本のシナリオが2台のデバイスを作れることになります。

### Unit 0 が先に確かめること

`_run_on_lease` は、自身の `finally` でリースを解放します。その `RunResult` が `run_one` に戻る時点では、リースがすでに解放されている場合があります。`request_device_replacement()` は、リースの背後でプールが保持する環境にフラグを立てます。

解放の後に出す要求は、`Lease` がもともと想定している呼び出し方です。プール側には、クラッシュ再試行が両方の呼び出しをリースの解放後に読むことと、ウォームな環境が要求を次の起動まで運ぶことが記録されています（`bajutsu/runner/pool.py:516`）。この経路で異なるのは間隔です。次の起動は後続のシナリオのものなので、[BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) が要求の取りこぼしとして受け入れている退去の窓が開く時間も長くなります。退去の窓とは、`end_lease` の失敗と、次のシナリオによる actuator の切り替えです。

要求がこの間隔を実際に生き延びるかを、Unit 0 がレーン上で確かめます。許容量の問いも決めます。どちらの答えも、Units 1 と 2 の実装より先に出します。

### 作業分解

相互に排他的で網羅的（Mutually Exclusive, Collectively Exhaustive、`MECE`）な作業の単位は次のとおりです。

0. **スパイク。** `_run_on_lease` がリースを解放したあとに出した交換の要求が、シナリオ間の間隔を越えて次の起動まで生き延びるかを、レーン上で確認します。この経路が消費する許容量（[BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) のシナリオ単位のものか、実行単位の上限か）も決めます。どちらの知見も上の *詳細設計* に記録します。Units 1 と 2 をブロックします。
1. **隔離。** `run_one` の通常の失敗の経路で `video_start_stalled()` を読み、シナリオが成功しなかった、かつ `can_replace` が成り立つときに交換を要求します。上限は Unit 0 の決定に従います。再実行はせず、判定も変えません。
2. **結びつきの記録。** 失敗したシナリオ自身の診断に、立っていた合図を出します。結果を読む人は、無関係に見える2つのログ行を自分で突き合わせなくても、デバイスが疑わしい理由を見られます。
3. **テスト。** パイプラインのテストを分岐ごとに1つずつ用意します。
   - 合図が立った状態で失敗したシナリオは、交換を要求する。
   - 同じ合図でも成功したシナリオは、要求しない。
   - 合図のない失敗は、要求しない。
   - 失敗したシナリオの判定は、どちらの場合もまったく同一である。この回帰テストが、判定への中立性を固定します。
4. **ドキュメント。** [`docs/architecture.md`](../../docs/internals/architecture.md) と [`docs/run-loop.md`](../../docs/internals/run-pipeline.md)、およびその `docs/ja/` 側を更新します。どちらのページも現在は、合図をクラッシュ再試行の段の選択としてだけ記述しています。更新では、この合図が通常の失敗でもデバイスを隔離すること、シナリオの再実行も判定の変更も行わないことを明記します。[BE-0113](../BE-0113-design-doc-realignment/BE-0113-design-doc-realignment-ja.md) の規範に従い、Unit 1 と同じ変更で入れます。

### 遵守する原則

- **AI は判定しない。** 合図は動画の録画について記録された事実であり、それを読むのは決定的なコードです。この値を作る経路と読む経路のどちらにも、モデルの呼び出しは入りません。
- **決定性を最優先する。** 本設計を形作った軸が、この原則です。ここで赤い判定が緑になることはありません。何も再実行せず、失敗したシナリオの結果はそのまま返します。合図が決めるのは、後続のシナリオがどのデバイスを借りるかだけです。これは判定ではなく、割り当ての決定です。
- **アプリに依存しない。** 条件が読むのはパイプライン自身のリース単位の合図であり、アプリごとの分岐はありません。交換に応じられないバックエンドは影響を受けません。`device_replacement_supported` が除外する経路が対象で、現状は Simulator の XCUITest 以外のすべてです。

## 検討した代替案

- **失敗したシナリオを交換用デバイスで再実行する。** 誤った判定を記録するだけでなく実際に正す変更は、これです。本提案が拒否するのも、これです。自身のアサーションで失敗したシナリオは、正直な判定を出しています。インフラ側の合図がたまたま立っていたことを理由に再実行するのは、赤から緑への経路であり、[`DESIGN.md`](../../docs/concepts.md) の決定性の原則が禁じるものです。しかも、本当に不安定なアプリを、ツールがそれを暴くべきまさにその場所で覆い隠します。保留ではなく、意図して外します。
- **判定にかかわらず、合図が立っていれば隔離する。** 記述は単純になります。成功したシナリオの最中に劣化して、次のシナリオだけを傷つけるデバイスも捕まえられます。デバイス作成の費用のため却下します。慢性的に止まるホストでは、毎シナリオ後の交換になってしまいます。また、成功したシナリオは、自動操作の経路がまだ機能している証拠でもあります。成功したシナリオの下で合図が立つことは稀だと Unit 0 の実測が示した場合は、再考する価値があります。
- **再試行の通常の失敗をクラッシュとして扱い、既存のハンドラに昇格させる。** 昇格をそのまま再利用でき、新しい呼び出し箇所も要りません。ハンドラが前提としている区別を壊すため、却下します。`BackendCrashError` は「リースが死んでおり、シナリオは判定を得られなかった」を意味します。待機のタイムアウトは「シナリオが走って答えを出した」を意味します。両者をひとまとめにすると、通常の失敗がすべてクラッシュ回復を通り、正直に失敗したシナリオを再実行することになります。これは最初の代替案に、別の道から行き着いたものです。
- **待機のタイムアウトを延ばして、遅いデバイスでも成功させる。** 失敗した20秒の待機は、1秒足らずの遷移に対してすでに十分な長さです。これ以上長くしても、得られるのは情報ではなく沈黙です。[BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) と [BE-0344](../BE-0344-xcuitest-device-recovery/BE-0344-xcuitest-device-recovery-ja.md) は、どちらも自身の予算について同じ取引を実測しました。待機を延ばすと、本提案が対処しようとしている劣化も隠してしまいます。
- **actuation レーンの udid 固定をやめる、あるいは `device_replacement_supported` を `booted` の外へ広げて、CI でも効くようにする。** udid を固定した実行では、本提案のチェックも [BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) 自身の段も発火しません。現状の `ios-e2e.yml` のジョブは、すべて固定です。この劣化を露出させたレーン自身が、どちらの仕組みからも助けを受けられないレーンだということです。ここでは結論を出さず、開いたままとします。どちらの道も荷重を負っているからです。
  - `--udid` は、オペレータが意図したデバイスを指します。
  - `booted` の制限は、デバイス1台のプールを保証します。この保証が、**後続の**リースで実施する対処を、要求を出したデバイスへ着地させます（`bajutsu/backends.py`）。

  制限を広げるなら、要求をプール経由で回す設計が必要です。これは独立した項目を立てるべき話です。
- **同じ隔離を Android エミュレータへ広げる。** adb バックエンドも動画の開始は確認しています。`start_screenrecord` がデバイス側のプロセスを待つため、リースは合図を報告できます。欠けているのは、対処の側です。エミュレータや実機は外部で起動されるため、`request_device_replacement` はそこでは何も行いません（`bajutsu/platform_lifecycle/environments/android.py`）。[BE-0353](../BE-0353-xcuitest-adb-crash-retry-device-recovery/BE-0353-xcuitest-adb-crash-retry-device-recovery-ja.md) がエミュレータのプロセス再起動を先送りしたときのままです。

## 進捗

> 開発の進行に合わせて常に最新の状態に保ってください。チェックリストは *詳細設計* の MECE な
> 作業分解(作業の単位ごとに 1 つ)に対応し、ログには変更内容と時期(古い順)を PR へのリンクと
> ともに記録します。

- [ ] Unit 0 — スパイク: 解放後に出した交換の要求はシナリオ間の間隔を生き延びるか、この経路はどの許容量を消費するか
- [ ] Unit 1 — 通常の失敗の経路での隔離
- [ ] Unit 2 — 失敗したシナリオの診断への、結びつきの記録
- [ ] Unit 3 — テスト(判定への中立性の回帰テストを含む)
- [ ] Unit 4 — ドキュメント(`architecture.md`、`run-loop.md` とその `ja` 側)

2026-11-27 の記録です。作業の単位を始める前に却下しました。`ios-e2e.yml` のジョブはすべて `--udid` を固定するため、CI では隔離が発火しません。`--udid booted` の実行が届くのは開発者の Mac だけで、スパイクと台数の上限の費用に見合いません。Unit 2 は [BE-0520](../BE-0520-stalled-video-note-on-red-result/BE-0520-stalled-video-note-on-red-result-ja.md) へ移します。

## 参考

- [BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) —
  ハングの fast-fail と、本提案が2つ目の経路から到達しようとしているデバイス交換の段
- [BE-0353](../BE-0353-xcuitest-adb-crash-retry-device-recovery/BE-0353-xcuitest-adb-crash-retry-device-recovery-ja.md) —
  本提案が隣に並ぶ、クラッシュ再試行時のデバイス回復
- [BE-0344](../BE-0344-xcuitest-device-recovery/BE-0344-xcuitest-device-recovery-ja.md) —
  交換が再利用するデバイス作成の仕組みと、作成したデバイスが残す痕跡についての検討
- [`bajutsu/runner/pipeline.py`](../../bajutsu/common/runner/pipeline.py) — `run_one` のクラッシュ回復の
  ループ、その `except BackendCrashError` での昇格、そして本提案がチェックを足す通常の return
- [`bajutsu/runner/pool.py`](../../bajutsu/common/runner/pool.py) — `Lease.video_start_stalled()` と、
  交換に追随した環境へ向けて、プールが行う付け替え
- [プルリクエスト #1556 の `actuation (xcuitest)`](https://github.com/bajutsu-e2e/bajutsu/actions/runs/31559685322/job/93999696836) —
  本提案が対象としている、記録された発生事例
