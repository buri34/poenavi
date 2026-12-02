# PoE2 Market 取引操作監査

確認日: 2026-12-02

## 確認済み

- Trade2の対面トレード結果は`listing.whisper`に公式生成済みの取引文面を返す。
- インスタントバイアウト結果は`listing.fee`を返すが、未ログイン取得では`listing.whisper`と`hideout_token`を返さない。
- 公式Trade2画面はログインを要求する。
- 公式Developer API Referenceに、Whisper送信または隠れ家移動の書き込みAPIは掲載されていない。
- 公式Developer Docsは、API ReferenceまたはData Exportsにない内部Web APIをサポート対象外とし、そのエンドポイントのリバースエンジニアリングは利用規約7iに反すると明記している。

## 実装方針

- 対面トレードは`listing.whisper`を加工せずクリップボードへコピーし、ゲーム内への貼り付けと送信は利用者が手動で行う。
- インスタントバイアウトは公式Trade2結果ページを既定ブラウザで開き、ログインと「隠れ家に移動する」操作を公式サイトへ委ねる。
- PoENaviは`POESESSID`、ブラウザCookie、`hideout_token`を取得・保存・送信しない。

## 未確認

- 公式サイトが将来、OAuthで利用できる取引操作APIを公開するか。
- 特定出品を直接選択した状態で開く、公式に保証されたURL形式。

## 根拠

- <https://www.pathofexile.com/developer/docs/index#policy>
- <https://www.pathofexile.com/developer/docs/index#resources>
- <https://www.pathofexile.com/developer/docs/reference>
- <https://www.pathofexile.com/developer/docs/authorization#scopes>
