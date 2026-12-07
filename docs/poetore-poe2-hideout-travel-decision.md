# PoE2 Market 直接隠れ家移動の見送り判断

- 判断日: 2026-12-02
- 判断者: Buri_Isono（PoENavi開発者）
- 状態: **見送り（公開版へ搭載しない）**
- 再確認日: GGGのDeveloper Docs、API Reference、利用規約、OAuth scopeが更新された時、または本機能を再提案する前
- 最終一次資料確認: 2026-12-02

## 結論

PoENaviは、認証済みセッションから`hideout_token`または`whisper_token`を取得し、
`POST /api/trade2/whisper`を送ってゲーム内の売り手の隠れ家へ直接移動する機能を、
公開版へ搭載しない。

既存の価格検索が使う`/api/trade[/2]/search`と`/api/trade[/2]/fetch`も、GGGの公開
API Referenceには掲載されておらず、正式にサポートされたAPIとは確認できない。その既存の
グレーな境界へ、認証済みセッション、非公開token、書き込みPOST、ゲーム内状態変更をさらに
加えると、規約・アカウント・保守上のリスクを強める。この追加リスクを受け入れない。

この判断は、既存の価格検索を正式に許可されたものと認定する判断ではない。既存検索の継続・
置換は別の意思決定として扱い、本記録では直接移動機能だけを見送る。

## 背景

PoE2 Marketのインスタントバイアウト出品では、公式Trade画面に
`隠れ家に移動する`操作がある。PoENavi開発版では、その操作を独自画面から実行するため、
次の経路を実装・検証した。

1. Qt WebEngineまたはWebView2の専用プロファイルで公式サイトへログインする。
2. 同じ認証済みブラウザセッションで`POST /api/trade2/search/poe2/<league>`を行う。
3. 得られたquery IDで対象出品を`realm=poe2`付きでfetchする。
4. `listing.hideout_token`（差異として`whisper_token`）を取得する。
5. 同じセッションから`POST /api/trade2/whisper`を1回送る。
6. ゲーム内キャラクターが売り手の隠れ家へ移動する。

Cookie値やtoken値をPoENaviの設定・ログ・診断へ保存せず、利用者の手動クリック1回につき
POSTを1回だけ送り、自動発火・自動再試行・複数出品への連続実行を行わない安全策も実装した。
これらは認証情報の露出、誤作動、通信量を減らすが、文書外endpointを利用する許可根拠には
ならない。

## GGG公開文書との対応

### 原文に明記されていること

GGG Developer Docsの`Available Resources`には次の記載がある。

> We can only support resources defined in our API Reference or listed in our Data Exports.
>
> Requests for access to any other internal website APIs or in-game resources will be denied.
> It is against our Terms of Use (section 7i) to reverse-engineer endpoints outside of this documentation.

要旨:

- GGGがサポートするresourceはAPI ReferenceまたはData Exports掲載分に限られる。
- その他の内部Website APIやゲーム内resourceへのアクセス要求は拒否される。
- 文書外endpointのreverse engineeringは利用規約7(i)に反する。

2026-12-02時点のAPI ReferenceとOAuth scopeには、Trade検索、listing fetch、Whisper送信、
`hideout_token`、隠れ家移動を第三者アプリ向けに提供するendpointまたはscopeは掲載されて
いない。

Developer DocsのIntroductionには次の記載もある。

> Our website provides a basic set of API endpoints that allow access to various components of Path of Exile.
> This access is almost always a read-only snapshot of data stored on the game servers.

これは、公式APIが基本的にゲームサーバー上の情報を読み取るためのsnapshotであるという
性質の説明であり、すべての書き込みAPIを禁止する条項ではない。実際、API Referenceには
Item Filter作成・更新など、文書化されたPOSTも存在する。

### 包括条項からのPoENavi側の解釈

- `search/fetch`は文書外だが、基本動作は出品情報の読み取りである。
- 直接移動は、公式frontendの認証済み応答から内部tokenを取り出し、文書外の書き込みPOSTを
  再現してゲーム内状態を変更する。
- そのため、通常価格検索よりも7(i)の内部動作・通信手順の解析との距離が近く、7(c)の
  automated softwareに関する判断対象にもなりやすいと評価する。

これはGGGが公表したリスク区分ではなく、確認済みの実装差から行った相対評価である。

### 原文に直接は書かれていないこと

- `/api/trade2/whisper`というpathを第三者アプリが呼ぶことを名指しした禁止文は確認できない。
- POSTであること、または隠れ家移動であることだけを理由に禁止する文は確認できない。
- Awakened PoE Trade、Exiled Exchange 2、PoE Overlay等の第三者ツールに対する個別許可・例外は、
  公開一次資料では確認できない。

したがって「明文で直接移動が禁止されている」とは断定しない。一方、公開された許可根拠が
ない状態で、既存のread-only検索より強い作用を追加しないという製品判断を採る。

## 採用する代替動作

- 対面トレードでは、公式応答の`listing.whisper`をクリップボードへコピーし、ゲーム内への
  貼り付けと送信は利用者が手動で行う。
- インスタントバイアウトでは、公式Trade画面を開く。隠れ家移動は公式画面上の操作を
  利用者自身が実行する。
- PoENaviは`hideout_token`または`whisper_token`を抽出せず、
  `/api/trade2/whisper`を送信しない。
- 直接移動のために`POESESSID`値を読み取り、保存、転送しない。

## リリースと開発版の扱い

- 公開済み`v5.0.0`には、token取得と`POST /api/trade2/whisper`による直接移動は含まれて
  いない。
- 直接移動は`v5.0.0`後の`develop`で実装・実機検証したが、公開版へは搭載しない。
- 2026-12-03、結果カード、認証WebView、WebView2 helper、診断、テストから直接移動経路を
  削除し、インスタントバイアウトを公式画面へ委譲する回帰テストを追加した。
- 同時に追加した任意の認証済み価格検索は、WebView2 helperの許可操作を`search`と`fetch`へ
  限定し、token抽出と`/api/trade2/whisper`を静的検査で禁止している。
- 2026-12-07、隠れ家移動を使えない状態では公式Trade画面に対する独自の条件指定検索の
  価値が小さいと判断し、入口・設定・専用実装を`develop`から一時休止した。休止直前の
  完成状態はローカルブランチ`archive/poe2-market-search-20261207`へ固定している。
- 通常のコピー価格検索、任意の認証済み価格検索、公式Trade画面を開く動作、既存の共有UI
  改善は継続する。既に利用者環境へ保存された`poetore_market_searches_poe2.json`は削除しない。
- Python/Qtの関連回帰テストは通過済み。WebView2 helperのWindows実機ビルドとログイン確認は、
  Windowsミラー作成後の確認項目として残す。

## 再検討できる条件

次のいずれかを一次資料で確認できた場合に限り、改めて設計・規約監査を行う。

1. GGGがTrade action、Whisper、インスタントバイアウト、隠れ家移動の公式APIをAPI Referenceへ掲載する。
2. 対応するpublic OAuth scopeとデスクトップアプリ向け認証方式が公開される。
3. GGGから、PoENaviの具体的な処理経路に対する書面許可を得る。
4. 内部tokenや内部POSTを再現せず、利用者が公式UI上で操作できる保証されたURLまたは埋込方式が公開される。

「別の第三者ツールが実装している」「長期間措置されていない」だけでは再採用の根拠にしない。

## GGG規約更新時の再確認手順

1. 次の公式URLを再取得し、取得日と文書の更新日を記録する。
2. `trade`、`trade2`、`whisper`、`hideout`、`instant buyout`、`scope`を全文検索する。
3. API ReferenceとData Exportsに、対象endpointとrequest/response schemaが掲載されたか確認する。
4. Authorizationのpublic OAuth scope、desktop app要件、User-Agent要件を確認する。
5. macro / overlay rules、Terms 7(c)、7(f)、7(i)の変更を確認する。
6. 各結論を「原文に明記」「包括条項からの解釈」「原文に記載なし」に再分類する。
7. 実装再開前に本文書へ新しい判断日、根拠、決定者、変更履歴を追記する。

## 公式一次資料

- Developer Docs: <https://www.pathofexile.com/developer/docs/index>
- API Reference: <https://www.pathofexile.com/developer/docs/reference>
- Authorization / OAuth scope: <https://www.pathofexile.com/developer/docs/authorization>
- Terms of Use and Privacy Policy: <https://www.pathofexile.com/legal/terms-of-use-and-privacy-policy>

2026-12-02確認時点で、Termsページの表示は`Last Updated: October 2024`。Developer Docsには
文書全体の版番号・更新日は表示されず、内容が予告なく変更され得る旨が記載されている。

## 変更履歴

- 2026-12-02: 開発版の直接移動を公開版へ搭載しないと決定。既存検索も文書外であることを認識した上で、
  認証・内部token・書き込みPOST・ゲーム内状態変更を追加してリスクを強めない方針を記録。
- 2026-12-07: 直接移動を利用できない間、独自の条件指定検索を一時休止。通常価格検索・認証検索・
  保存済み検索データは維持し、完成コードをローカルarchiveブランチへ保管。
