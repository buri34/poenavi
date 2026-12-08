# PoE2 Market 取引操作監査

確認日: 2026-12-02

> **2026-12-02 方針変更:** 認証済みtokenと`POST /api/trade2/whisper`を使う直接移動は、
> 公開版へ搭載しない。本文の直接移動部分は、見送り判断前に確認した技術経路の履歴であり、
> 現行の採用方針ではない。理由、代替動作、再検討条件は
> [`poetore-poe2-hideout-travel-decision.md`](poetore-poe2-hideout-travel-decision.md)を参照する。

## 確認済み

- Trade2の対面トレード結果は`listing.whisper`に公式生成済みの取引文面を返す。
- インスタントバイアウト結果は`listing.fee`を返すが、未ログイン取得では`listing.whisper`と`hideout_token`を返さない。
- 認証済みセッションで`POST /api/trade2/search/poe2/{league}`を行い、そのquery IDを`realm=poe2`付きでfetchする。結果の`listing.hideout_token`（現行差異として`whisper_token`も受理）を同じブラウザセッションから`POST /api/trade2/whisper`へ送ると、ゲーム内の売り手の隠れ家へ移動できる。
- POSTには`POESESSID`とCloudflareセッション、`X-Requested-With: XMLHttpRequest`が必要。ゲームへ同じアカウントでログインしている必要がある。
- 公式Trade2画面はログインを要求する。
- 公式Developer API Referenceに、Whisper送信または隠れ家移動の書き込みAPIは掲載されていない。
- 公式Developer Docsは、API ReferenceまたはData Exportsにない内部Web APIをサポート対象外とし、そのエンドポイントのリバースエンジニアリングは利用規約7iに反すると明記している。

## 見送り前に検討・実装した方針（履歴）

- 対面トレードは`listing.whisper`を加工せずクリップボードへコピーし、ゲーム内への貼り付けと送信は利用者が手動で行う。
- インスタントバイアウトは、Market画面内へ公式サイトを表示するEE2型の内蔵ブラウザでログインし、結果カードの`隠れ家に移動する`を手動クリックした時だけ実行する。
- クリック1回につき同じ条件を認証済みセッションで再検索し、そのquery IDで対象出品のtokenを取得して、移動POSTを1回だけ送る。検索結果一覧側も同じ`poe2`検索パスとrealmを使う。未ログイン検索のquery IDは認証済みfetchへ流用しない。自動発火、自動再試行、複数出品への連続発火は行わない。
- `POESESSID`がない状態のfetchはHTTP成功でもtokenを返さないため、出品消滅とは判定せず公式ログイン画面へ戻す。Cookie値自体は設定・ログ・結果モデルへコピーしない。
- 認証CookieはQt WebEngineの専用プロファイルへ保持し、PoENaviの設定値、ログ、検索結果モデルへコピーしない。
- 公式サイト表示と移動操作は同じQt WebEngineプロファイルを使う。Qt内の同一ブラウザセッションで完結するため、EE2のElectron `net.request`で必要な`Partitioned`属性除去はPoENaviでは行わない。
- 公式サイト画面の`ページ更新`はCookieと保留操作を維持したまま現在ページだけを再読込する。読込完了では移動を自動実行せず、`ログイン後に移動を実行`の明示操作を待つ。
- ログイン切れ、token欠落、ゲーム未起動、売却済み、429は個別の状態として表示する。

## 未確認

- 公式サイトが将来、OAuthで利用できる取引操作APIを公開するか。
- 特定出品を直接選択した状態で開く、公式に保証されたURL形式。

## 根拠

- <https://www.pathofexile.com/developer/docs/index#policy>
- <https://www.pathofexile.com/developer/docs/index#resources>
- <https://www.pathofexile.com/developer/docs/reference>
- <https://www.pathofexile.com/developer/docs/authorization#scopes>
- <https://github.com/Shazambom/shazam-poe2-dashboard/blob/2108827e90311f4b82cfde7194ff8979b5d806fb/desktop/src/trade/engine.js>
- <https://github.com/Shazambom/shazam-poe2-dashboard/blob/2108827e90311f4b82cfde7194ff8979b5d806fb/desktop/src/trade/proxy.js>
- <https://github.com/Kvan7/Exiled-Exchange-2/blob/cca30662bf31eaf38bd711e2ec1a6b899a06c40e/main/src/proxy.ts>
- <https://github.com/Kvan7/Exiled-Exchange-2/blob/cca30662bf31eaf38bd711e2ec1a6b899a06c40e/renderer/src/web/price-check/PriceCheckWindow.vue>
