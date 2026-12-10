[English](BE-0374-device-timeout-crash-retry-policy.md) · **日本語**

# BE-0374 — クラッシュ再試行のデバイス準備がタイムアウトしたら、応答しないデバイスへ再試行せずシナリオを失敗させる

<!-- BE-METADATA -->
| 項目 | 値 |
|---|---|
| 提案 | [BE-0374](BE-0374-device-timeout-crash-retry-policy-ja.md) |
| 提案者 | [@0x0c](https://github.com/0x0c) |
| 状態 | **実装済み** |
| トラッキング Issue | [検索](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0374") |
| 実装 PR | [#1910](https://github.com/bajutsu-e2e/bajutsu/pull/1910) |
| トピック | Platform support |
| 関連 | [BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md), [BE-0353](../BE-0353-xcuitest-adb-crash-retry-device-recovery/BE-0353-xcuitest-adb-crash-retry-device-recovery-ja.md), [BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md), [BE-0344](../BE-0344-xcuitest-device-recovery/BE-0344-xcuitest-device-recovery-ja.md), [BE-0260](../BE-0260-cli-bringup-consolidation/BE-0260-cli-bringup-consolidation-ja.md) |
<!-- /BE-METADATA -->

## はじめに

Bajutsu の実行パイプラインは、シナリオの途中で起きたバックエンドのクラッシュを、判定ではなく基盤の障害
として扱います。パイプラインは、死んだリースを破棄します。リースとは、準備済みの1台のデバイスと、その
上の runner のプロセスを、パイプラインが押さえている状態です。新しいデバイスをリースし、シナリオ全体を
再実行します。再試行の回数と実時間の予算が、その繰り返しを縛ります。

[BE-0353](../BE-0353-xcuitest-adb-crash-retry-device-recovery/BE-0353-xcuitest-adb-crash-retry-device-recovery-ja.md)
以降は、再試行がデバイスの修復も強制するようになりました。シナリオが `preconditions.erase: true` を
宣言したときにだけ得られる修復です。iOS シミュレータのバックエンドでは、`simctl shutdown`、`erase`、
`boot` を実行し、テスト対象のアプリを入れ直します。

この準備そのものが失敗することもあります。そのときパイプラインは*降格*で応えます。デバイスの障害を
捕まえ、erase を強制せずに同じデバイスをもう一度リースし、シナリオを走らせます。降格が守っているのは
実行全体です。障害をそのまま通せば、再試行のループを抜け、すべてのシナリオを打ち切って、すでに得られた
判定まで捨ててしまいます。

[BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md) は、一度きりの
`simctl` の呼び出しすべてに期限を与えます。応答しなくなった CoreSimulator（シミュレータのデバイスを
所有する macOS のサービス）は、`simctl.DeviceTimeout` という名前のついた例外を投げます。継続的
インテグレーション（CI）のジョブ自身の `timeout-minutes` がジョブを打ち切るまで、止まったままには
なりません。

しかし降格の分岐は、この新しい型を他のデバイス障害と区別していません。`shutdown` に一度も応えなかった
デバイスが、拒否という形で応えたデバイスのために書かれた条件のまま、再試行されます。

本項目は、降格の分岐に欠けているその区別を入れます。クラッシュ再試行のデバイス準備がタイムアウトしたら、
降格せずに、そのシナリオ1つを名前のついた失敗で終わらせます。あわせて実行に印を残し、以降のシナリオが
同じ応答しないホストへ自分の試行を費やさないようにします。

実行全体ではなくシナリオを終わらせることに、意味があります。すでに得られた判定がすべて残るからであり、
それこそ降格がもともと守ろうとしていた性質だからです。

この区別を立てるには、プラットフォームに依らない障害の名前が必要です。パイプラインはバックエンドから
独立しています。捕まえる例外に名前を付けるために、iOS のバックエンドのモジュールを import するわけには
いきません。

## 動機

降格の理由は、特定の障害についての主張です。
[BE-0353](../BE-0353-xcuitest-adb-crash-retry-device-recovery/BE-0353-xcuitest-adb-crash-retry-device-recovery-ja.md)
は、それをはっきり書いています。「この試行が当たった障害は、実行全体の問題ではなくこの試行の問題に
とどまる」。

`erase` を拒否したデバイスは、応えています。その拒否は、1台のデバイスの1つの操作についての証拠です。
シナリオは、erase の強制が入る前に受け取っていたはずの素の再起動を受ける値打ちがあります。

一度も応えないデバイスは、操作について何の証拠も出していません。出しているのは、あらゆる操作の背後に
あるサービスが応答をやめたという証拠だけです。その証拠の上で再試行することは、タイムアウトが否定した
当のことを前提に置く行いです。

2つの障害を同じに扱うと、2つの費用が生じます。深刻なのは2つ目です。

1つ目は、実時間の浪費です。降格されたリースは、同じホストの同じ `simctl` の面へ入り直します。自分の
期限を使い切ってから、同じように失敗します。最初の期限がすでに確かめたことを、もう1つの期限を丸ごと
払って学び直すことになります。

2つ目の費用は、その2度目の失敗が何をするかです。降格されたリースは、強制した erase を落とします。それは、
XCUITest の環境がデバイスをコールドに準備せず、暖まったまま常駐している runner を再利用する条件の1つ
です。

ただし、その再利用の経路は `simctl` と無縁ではありません。`simctl` を避けるのは、健全性の確認だけです。
`_healthy_resident_driver()` は、`poll()` と、runner 自身のチャネル越しの期限つきの `/health` の問い合わせ
にすぎません。その先の `_resume_warm` は、`_prepare_simulator(cold=False)` の次の処理を実行します。

- アンインストール、インストール、権限の書き込み
- `terminate`、`launch`、`openurl`

いずれも、[BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md) が縛る
`simctl` の呼び出しです。

したがって降格されたリースの行き着く先は2つあり、本項目はそのどちらよりも優れています。

- **これらの呼び出しでもホストが応答しない場合。** 2度目のタイムアウトは、`run_one` と `run_all` の
  あいだで誰も捕まえない `device_errors.DeviceError` です。実行は打ち切られ、得られた判定はすべて失われ
  ます。降格が避けようとしている当の費用を、期限1つ分あとで払うことになります。
- **ホストが応える場合。** シナリオは最後まで走ります。そして、`shutdown` に応えられなかった直後の
  ホストで作られた `ok` か失敗を報告します。判定はその事実を示さず、レポートにも残りません。

第2の大原則である決定論優先は、2つ目の行き先を許しません。曖昧な結果は、機械がたまたま倒れた方向へ
落ち着くのではなく、失敗するからです。

そのシナリオ1つを失敗させるだけでは、足りません。応答しなくなった CoreSimulator は、ホストの性質で
あって、たまたま出会ったシナリオの性質ではないからです。以降のシナリオは、それぞれ自分の最初の
クラッシュに達し、自分の erase を強制し、同じサービスに対して自分の期限を費やします。

実行パイプラインには、この形の問題のための仕組みがすでにあります。実行全体の復旧予算が拘束条件となって
シナリオが失敗したとします。以降のシナリオをリースの前に失敗させる印が立ちます。デバイスが復旧していない
という本物の証拠だからです。戻ってこなかった `simctl` の呼び出しは、同じ種類の証拠を、より早く、より
直接に与えます。

パイプラインから見える場所に障害の名前を置くことは、細部ではなく前提です。`bajutsu/runner/pipeline.py`
は、第3の大原則によりバックエンドから独立しています。プラットフォームはバックエンドの1つであり、決定論的な
中核は対象が変わっても変わりません。パイプラインが捕まえるのは、
[BE-0260](../BE-0260-cli-bringup-consolidation/BE-0260-cli-bringup-consolidation-ja.md) がこの目的の
ために加えた共通の基底、`bajutsu/device_errors.DeviceError` です。`bajutsu/simctl.py` を import
することはありません。

ところが [BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md) が導入する
タイムアウトの型は、iOS のバックエンドのモジュールにあります。パイプラインには、その分離を壊さずに
「この障害はタイムアウトか」と問う手立てがありません。

Android のバックエンドにも、同じ形が控えています。`bajutsu/adb.py` は、iOS のものと並んで自前の
`adb.DeviceError` を投げます。パイプラインがタイムアウトに対して覚えたふるまいは、adb の呼び出しが自前の
期限を持った日に、Android のエミュレータへそのまま効くべきです。

## 詳細設計

作業は3つの単位に分かれます。単位2は単位1に、単位3は単位2に依存します。

1. **デバイスのタイムアウトに、プラットフォームに依らない名前を与える。** `bajutsu/device_errors.py` に、
   `DeviceError` の派生として `DeviceTimeout` を加えます。各バックエンドが、デバイスの操作の失敗ではなく
   期限の超過に対して投げるものとして、記述します。

   そのうえで `simctl.DeviceTimeout` に、中立な型を第2の基底として与えます。`simctl.DeviceError` は
   第1の基底に残します。iOS のタイムアウトは、今日と同じ型のままです。`simctl.DeviceError` であり、
   それを通じて `device_errors.DeviceError` でもあります。そこに、プラットフォームに依らない名前が加わり
   ます。

   基底を置き換えるのではなく足すからこそ、既存の処理はすべてそのまま動きます。
   [BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md) が個別に検討
   した3つの群も同じです。

   - `subprocess.CalledProcessError` だけを鍵にしているため、タイムアウトをそのまま通す意図的な抑制
   - タイムアウトを、文書化された代替の値へたたみ込む best-effort な読み取り
   - すべてのシナリオが成功した実行が判定を報告できるように、タイムアウトを警告として吸収する teardown
     の防護

   `bajutsu/adb.py` には、本項目では手を入れません。Android には、配置すべきタイムアウトの型がありません。
   `_real_run` は `subprocess.run` に `timeout` を渡しておらず、今日はどの adb の呼び出しもタイムアウトを
   投げられないからです。

   adb の面を縛る作業は、[BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md)
   の Android 側の対応物です。独自に計測した期限と、失敗を抑制している呼び出し箇所の洗い出しを伴う、
   独立した項目を必要とします（*検討した代替案*を参照）。

   生成元が1つのままここで中立な型を定めておくことが、のちの項目の継ぎ目になります。のちの項目は、その
   下に `adb.DeviceTimeout` を加え、パイプラインを変えずに本項目の方針を引き継げます。

2. **タイムアウトした準備を降格させず、シナリオを失敗させる。** `bajutsu/runner/pipeline.py` の
   `_ScenarioRunner.run_one` は、erase を強制したリースの周りで `device_errors.DeviceError` を捕まえて、
   素の再起動へ降格します。この処理を分けます。

   - `device_errors.DeviceTimeout` は、降格のリースをしません。
   - それ以外のデバイス障害は、今日と同じく降格します。拒否の側については、何も変わっていないからです。

   シナリオの失敗は、再試行のループを抜けて、`ok=False` の `RunResult` を返す形にします。失敗の文面は
   タイムアウトを名指しします。これは、シナリオが成功しないままクラッシュからの復旧が終わったときに、
   `run_one` がすでに組み立てている形です。

   タイムアウトを `run_one` の外へ伝播させてはいけません。`run_one` と `run_all` のあいだに
   `device_errors.DeviceError` を捕まえる処理はないため、伝播は実行全体を打ち切ります。すでに成功した
   シナリオの判定を、すべて捨てることになります。それは
   [BE-0353](../BE-0353-xcuitest-adb-crash-retry-device-recovery/BE-0353-xcuitest-adb-crash-retry-device-recovery-ja.md)
   が払うことを拒んだ費用そのものであり、降格が存在する理由でもあります。伝播させる案は、*検討した代替案*
   で単独に扱います。

   ループがすでに行っている記帳は、そのまま残します。

   - シナリオ自身の復旧時間は、再試行のループを囲む `finally` で計上されます。
   - 進捗のコールバックが、失敗を作業者へ報告します。
   - ループを早く抜ける return は、その両方を迂回せず、必ず通します。

   そのコールバックの文面は、今日は固定の文（`(backend crashed mid-run)`）です。タイムアウトの分岐は、
   失敗の文面だけでなく、そこでも自前の文面を必要とします。

   失敗の文面には、コマンドと超えた期限を含めます。どちらも、`bajutsu/simctl.py` の実行補助関数が投げる
   例外がすでに運んでいます。レポートを読んだ作業者は、シナリオが理由の説明されない失敗をしたのではなく、
   ホストが応答しなくなったのだと知ることができます。

   この分岐は、エスカレーションされたリースも対象にします。それは意図したふるまいです。
   [BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md)
   は、繰り返しクラッシュした再試行を、強制した erase の上へエスカレーションさせます。行き先は、プールが
   作成または複製する交換用のデバイスです。そうした試行も、強制した erase を載せたまま同じ処理に届きます。

   戻ってこない `simctl create` や `clone` は、戻ってこない `shutdown` と同じ応答しない状態です。同じ扱いを
   受けます。シナリオは失敗し、実行に印が立ちます。その呼び出しからの `DeviceError` は、今日どおり降格
   します。検証では、erase を強制した場合から一般化できると仮定せず、エスカレーションされたリースを独立
   した場合として覆います。

3. **準備がタイムアウトしたら実行に印を立てる。** `bajutsu/runner/recovery.py` の
   `RunCrashRecoveryBudget` には、すでに印があります。`bajutsu/runner/pipeline.py` は、リースの前にそれを
   読んでいます。

   - `mark_given_up()` は、この実行で復旧を諦めたことを記録します。
   - `given_up()` は、以降のシナリオを最初のリースの前に失敗させます。復旧していないと示したデバイスに
     対して、最初のコールドな起動を丸ごと払わせることはしません。

   単位2のタイムアウトの分岐から、この印を立てます。応答しない状態は一度だけ確定します。残りのシナリオが
   それぞれに見つけ直すことはありません。

   タイムアウトでは、印を無条件に立てます。実行全体の予算が拘束条件だったときにだけ印を立てる経路とは
   異なります。予算は計測であり、遅いながらも成功した復旧でも越えうるため、その経路には条件が要ります。
   戻ってこなかった `simctl` の呼び出しは、遅さの計測ではなく、サービスが応答をやめたという直接の観測
   なので、条件は要りません。

   印の立った実行でシナリオが報告する文面は、今日は予算を名指ししています。しかし、タイムアウトで印が
   立った実行に、予算という原因はありません。`BAJUTSU_RUN_CRASH_RECOVERY_BUDGET` は、未設定でありえます。
   その場合 `run_crash_budget.budget` は `None` であり、リース前の失敗はそれを `:g` で整形します。すると
   `TypeError` が `run_one` の外へ飛び、`run_all` は打ち切られ、実行が得ていた判定はすべて失われます。
   印に原因を持たせることは、文面の問題ではなく正しさの要件です。

   `mark_given_up()` に原因を渡し、印がそれを保持して、`given_up()` を読む側が報告するようにします。
   リース前の失敗は、デバイスの操作がタイムアウトしたのか、実行全体の予算を使い切ったのか、実際に起きた
   ほうを述べます。印を増やさず1つに保つのは、意図的です（*検討した代替案*を参照）。

検証はシミュレータを必要とせず、決定論的なゲートに収まります。パイプラインの既存のテストは、差し替えた
リースの呼び出し可能オブジェクトで `run_one` を動かしています。次の4つの場合を検証します。

- erase を強制した試行で `simctl.DeviceTimeout` を投げるリース。3つを一度に検証します。シナリオが失敗
  すること、降格の2度目のリースが行われないこと、実行全体の印が立つことです。
- 通常の `simctl.DeviceError` を投げるリース。降格が今日どおり起きることを検証します。
- 交換用のデバイスのリースがタイムアウトする、エスカレーションされた試行。同じ3つを検証します。
  [BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md)
  の段のふるまいは、推測ではなく固定されます。
- `BAJUTSU_RUN_CRASH_RECOVERY_BUDGET` が未設定のまま印が立ったあとに走る、2つ目のシナリオ。タイムアウトを
  原因として名指ししたまま、最初のリースの前に失敗することを検証します。今日は `None` の予算を整形して
  しまう場合です。

## 検討した代替案

- **タイムアウトを `run_one` の外へ伝播させ、実行を打ち切る。** 本項目のきっかけになった指摘を、字義
  どおり読んだ案です。降格が誤りなら降格をやめればよい、という形です。伝播が聞こえのうえで何を意味する
  かではなく、実際に何をするかにより却下します。
  - `run_one` と `run_all` のあいだに `device_errors.DeviceError` を捕まえる処理はありません。例外は
    `run_all` を抜け、実行は何も報告しません。
  - 当該のシナリオが失敗として報告されるのではありません。それ以前のすべてのシナリオがすでに得ていた判定
    が、失われます。
  - [BE-0353](../BE-0353-xcuitest-adb-crash-retry-device-recovery/BE-0353-xcuitest-adb-crash-retry-device-recovery-ja.md)
    が検討して拒んだ結末です。タイムアウトだからといって、以前のシナリオの判定が偽になるわけでもあり
    ません。
  - シナリオ1つを失敗させて実行に印を立てる案は、同じだけ大きく速く診断可能な失敗を与えたうえで、
    それらの判定を残します。
- **降格を続け、実行全体の復旧予算に止めさせる。**
  [BE-0353](../BE-0353-xcuitest-adb-crash-retry-device-recovery/BE-0353-xcuitest-adb-crash-retry-device-recovery-ja.md)
  の予算は復旧に費やせる時間を縛るため、応答しないホストもいずれは捕まります。2つの理由で却下します。
  - 予算は既定で未設定であり、導入していないレーンでは何も縛りません。
  - 設定されている場合でも、止まるのは無駄な期限を使い切ったあとです。そのあいだに、暖まった runner の
    再利用の経路が、応答しないホストから判定を公表してしまいます。

  予算が縛るのは、悪い結末をどれだけ被ってよいかです。すでに手にした証拠に基づいて、その結末に入らない
  と決めることとは違います。
- **シナリオの最初の、erase を強制しないリースでのタイムアウトにも同じ方針を適用する。** 応答しない
  ホストは、どのリースが出会っても応答しないため、対称性の上では魅力があります。最初のリース自身の
  `device_errors.DeviceError` は、今日 `run_all` の外へ伝播します。意図的に範囲外とします。
  - それは通常のリースの経路の既存のふるまいです。
    [BE-0353](../BE-0353-xcuitest-adb-crash-retry-device-recovery/BE-0353-xcuitest-adb-crash-retry-device-recovery-ja.md)
    も明示的に触れていません。
  - 変えれば、大きく失敗するという確立した経路を、タイムアウトだけでなくあらゆるデバイス障害について、
    シナリオ単位の失敗へ変えることになります。
  - 本項目の範囲は、erase を強制する再試行が加えた分岐です。そこでは降格が新しく、その根拠がタイムアウト
    を覆っていないことを示せます。

  通常のリースの経路が同じ扱いを求めるかどうかは、別の保証についての別の問いです。
- **本項目で adb の呼び出しも縛り、中立な型を生成元2つで出す。** 別の項目の作業に本項目の名前を着せる
  ことになるため、却下します。`bajutsu/adb.py` はどこにも `timeout` を渡していません。期限を与える作業は
  3つあります。
  - adb のコマンドの面に対して値を選ぶこと
  - 失敗を抑制している呼び出し箇所をすべて洗い出すこと
  - best-effort な読み取りがタイムアウトで何を返すかを決めること

  [BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md) が `simctl` に
  対して行ったことの全体を、コマンドの費用がまだ計測されていないバックエンドで行うことになります。生成元が
  1つの中立な型に費用はかからず、のちの項目が差し込む継ぎ目になります。
- **準備がタイムアウトしたら、実行を諦めずに CoreSimulator を再起動する。** 応答しないサービスが呼び込む
  対処です。そうした段が置かれる先は、
  [BE-0344](../BE-0344-xcuitest-device-recovery/BE-0344-xcuitest-device-recovery-ja.md) の修復のはしごです。
  [BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md) が同じ対処を
  退けたときの理由により、ここでも却下します。これまで見直した失敗のなかに、再起動が狙うサービス水準の
  兆候を示すものはありません。期限のある呼び出しこそが、いずれそれをデータから決めるための前提です。
  本項目は、応答しない状態を、パイプラインが行動の根拠にできる事実にします。それを修復する段は、ここで
  決めたことを見直さずに、あとから加えられます。
- **タイムアウトの印を `RunCrashRecoveryBudget` ではなく新しいオブジェクトで持つ。** 応答しないホストは
  予算の関心事ではありません。`RunCrashRecoveryBudget` も記帳のための名前です。整理としては筋が通ります。
  しかし、その持つ印はすでに記帳ではないため、却下します。`given_up()` が答えるのは「この実行で復旧を
  諦めたか」であり、予算の使い切りは、今日ただ1つの原因にすぎません。オブジェクトを増やせば、次の3つを
  自前で用意することになります。
  - リース前の同じ確認での読み取り
  - `run_all` の並列の経路での排他
  - 失敗の文面での居場所

  すでにある仕組みを3つ複製して、1つのフィールドに値を1つ足すのと同じことを表します。既存の印が記録する
  原因を広げれば、1つの問いに対する答えは1つのまま保てます。

## 進捗

> 作業の進行に合わせて最新の状態に保ってください。チェックリストは*詳細設計*の MECE な作業分解を
> 反映し（作業単位ごとに1つ）、ログには何がいつ変わったかを古い順に記録し、PR へリンクします。

- [x] 単位1：`device_errors.DeviceTimeout` を加える。`simctl.DeviceTimeout` に、`simctl.DeviceError`
      と並ぶ第2の基底としてその中立な型を与える。既存の処理と `bajutsu/adb.py` は変えない。
- [x] 単位2：`run_one` で erase を強制した準備を捕まえる処理を分ける。`device_errors.DeviceTimeout`
      は降格せず、名前のついた失敗と専用の進捗の文面でシナリオを終わらせ、それ以外のデバイス障害は
      今日どおり降格させる。同じ処理に届く [BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) の交換用デバイスのリースも対象に含める。
- [x] 単位3：その分岐から `mark_given_up()` で実行に印を立てる。印に原因を持たせ、未設定の予算を
      整形して `TypeError` を投げる代わりに、印の立った実行のシナリオがタイムアウトを報告するように
      する。

ログ：

- [#1910](https://github.com/bajutsu-e2e/bajutsu/pull/1910)：3つの作業単位を1つの変更で実装しました。
  - `device_errors.DeviceTimeout` を加え、`simctl.DeviceTimeout` に第2の基底としてその中立な型を与え
    ました。[BE-0363](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md) が個別に検討した処理はすべてそのまま一致し続け、
    `bajutsu/common/backend_cli/adb.py` は変えていません。`recovery` の `is_host_fault` は中立な型を
    名指すようになりました。その docstring 自身が、本項目でそうすると約束していたものです。
  - `run_one` で erase を強制した準備を捕まえる処理を分け、タイムアウトは再試行ループを抜けてシナリオを
    失敗させるようにしました。復旧時間を計上する同じ `finally` を通るので、計上は変わりません。失敗の
    文面には、例外が持つコマンドと期限が入り、進捗の表示にも専用の文面を用意しました。それ以外の
    デバイス障害は今日どおり降格します。[BE-0354](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md) の交換用デバイスのリースも同じ分岐が扱い、専用の
    テストで固定しました。
  - 実行全体の印には原因を持たせ、`given_up()` という真偽値の述語を `mark_given_up(cause)` と
    `given_up_cause()` に置き換えました。これにより、印の立った実行のシナリオが未設定の予算を整形して
    `run_all` の外へ `TypeError` を投げる不具合がなくなりました。

## 参考

- [BE-0363 — simctl の呼び出しすべてに期限を設けて応答しない CoreSimulator を名前のついた失敗にする](../BE-0363-simctl-subprocess-timeout/BE-0363-simctl-subprocess-timeout-ja.md)
  ：本項目がパイプラインに行動させる障害である `simctl.DeviceTimeout` を導入した項目。
- [BE-0353 — バックエンドクラッシュの再試行でデバイス復旧を強制し、run 全体のクラッシュ復旧時間に上限を設ける](../BE-0353-xcuitest-adb-crash-retry-device-recovery/BE-0353-xcuitest-adb-crash-retry-device-recovery-ja.md)
  ：erase を強制する再試行と、その降格の分岐と、本項目が印を再利用する実行全体の予算を加えた項目。
- [BE-0354 — 応答しなくなった XCUITest セッションを速やかに見抜き、再発したクラッシュ再試行ではデバイスを置き換える](../BE-0354-xcuitest-wedge-fastfail-device-replacement/BE-0354-xcuitest-wedge-fastfail-device-replacement-ja.md)
  ：交換用のデバイスのリースが、本項目の分ける処理に届くエスカレーションの段。
- [BE-0344 — XCUITest のコールド起動の再試行のあいだにシミュレータを修復する](../BE-0344-xcuitest-device-recovery/BE-0344-xcuitest-device-recovery-ja.md)
  ：サービス水準の再起動が属することになる修復のはしご。
- [BE-0260 — 重複した CLI コマンドの起動処理を統合し、中立な DeviceError を追加する](../BE-0260-cli-bringup-consolidation/BE-0260-cli-bringup-consolidation-ja.md)
  ：本項目の `DeviceTimeout` が下に置かれる共通の `DeviceError` を加えた項目。
- `bajutsu/device_errors.py`、`bajutsu/simctl.py`、`bajutsu/adb.py`：
  本項目が拡張する障害の型と、意図的に手を入れない Android のモジュール。
- `bajutsu/runner/pipeline.py`、`bajutsu/runner/recovery.py`：本項目が変える、erase を強制した準備の
  処理と実行全体の印。
- `bajutsu/platform_lifecycle/environments/xcuitest.py`：
  降格されたリースが応答しないホストの上で通りうる、暖まった runner の再利用経路。
