# PoE2 Market 取引操作監査

確認日: 2026-12-02

## 確認済み

- Trade2の対面トレード結果は`listing.whisper`に公式生成済みの取引文面を返す。
- インスタントバイアウト結果は`listing.fee`を返すが、未ログイン取得では`listing.whisper`と`hideout_token`を返さない。
- 認証済みfetch結果の`listing.hideout_token`を、同じブラウザセッションから`POST /api/trade2/whisper`へ送ると、ゲーム内の売り手の隠れ家へ移動できる。
- POSTには`POESESSID`とCloudflareセッション、`X-Requested-With: XMLHttpRequest`が必要。ゲームへ同じアカウントでログインしている必要がある。
- 公式Trade2画面はログインを要求する。
- 公式Developer API Referenceに、Whisper送信または隠れ家移動の書き込みAPIは掲載されていない。
- 公式Developer Docsは、API ReferenceまたはData Exportsにない内部Web APIをサポート対象外とし、そのエンドポイントのリバースエンジニアリングは利用規約7iに反すると明記している。

## 実装方針

- 対面トレードは`listing.whisper`を加工せずクリップボードへコピーし、ゲーム内への貼り付けと送信は利用者が手動で行う。
- インスタントバイアウトは、PoENavi内の公式サイト用Qt WebEngineプロファイルへログインし、結果カードの`隠れ家に移動する`を手動クリックした時だけ実行する。
- クリック1回につき対象出品のtokenを再取得し、移動POSTを1回だけ送る。自動発火、自動再試行、複数出品への連続発火は行わない。
- 認証CookieはQt WebEngineの専用プロファイルへ保持し、PoENaviの設定値、ログ、検索結果モデルへコピーしない。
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
