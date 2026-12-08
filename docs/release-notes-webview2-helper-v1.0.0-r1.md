# ［内部コンポーネント］PoENavi WebView2認証検索ヘルパー 1.0.0-r1

**これはPoENavi本体ではありません。通常はPoENaviが必要時に取得するため、手動ダウンロードは不要です。**

PoE2の認証済み価格検索で、公式Path of Exileサイトへのログインと読み取り専用の価格検索に使用する
Windows x64向けWebView2ヘルパーです。

このパックには次が含まれます。

- WebView2を利用する自己完結型の認証検索ヘルパー
- .NET 8ランタイム
- Microsoft WebView2 SDKの必要ファイル
- .NETランタイムおよびWebView2 SDKのライセンス

PoENaviは、利用者が初回案内を確認して「ログインして有効にする」を押した場合にだけ取得します。
SHA-256とZIPの安全性を検証してからユーザーデータ領域へ導入し、以後のPoENavi更新でも再利用します。

ログインセッションはWebView2の専用ローカルプロファイルとヘルパーのメモリ内だけで扱い、
PoENaviの設定・ログ・一時ファイルへ保存しません。認証済み価格検索の通信先は公式Path of Exileサイトに限定します。

Microsoft Edge WebView2 Runtimeはこのパックに含まれません。Windowsに導入済みのRuntimeを使用します。
