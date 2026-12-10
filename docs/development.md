# Development Notes

## 正式リリースの順序

PoENavi本体の正式リリースは、必ず次の順序で行います。

1. リリース対象の変更、`APP_VERSION`、リリースノートを同じbranchで確定する。
2. `main`向けPull Requestを作成し、Security ScanとWindows Build Verificationを完走させる。
3. squashやrebaseではなくmerge commitで`main`へ統合する。
4. リリース対象commitが`origin/main`の祖先であることを確認する。
5. そのcommitへ`vX.Y.Z`タグを作成してpushする。
6. Release Workflow完了後、タグが`main`の祖先であること、公開assetのSHA-256とGitHub digestが一致することを再確認する。

長期開発branch上のcommitへ直接リリースタグを付けてはいけません。Release
Workflowも、タグのcommitが`main`から到達できない場合は成果物生成前に停止します。
高精度OCRパックは専用の手動Workflowと`ndlocr-pack-*`タグで管理し、この本体
リリース手順とは分離します。
WebView2認証検索ヘルパーも専用の手動Workflowと`webview2-helper-*`タグで管理し、
本体リリースとは分離します。専用パックは既存Releaseを上書きせず、ZIPとSHA-256を
Pre-releaseとして公開します。

## Windowsビルド・OCR検証の入口

- `build_exe.bat`: 通常の正式配布用`PoENavi.zip`を作る標準入口。
- `build_diagnostic_exe.bat`: エクスペディションOCRの詳細診断を有効にした保守用ZIPを作る。
- `tools/diagnostics/RUN_DESECRATION_WINDOWS_OCR_TEST.cmd`: 保存済み実画像をWindows OCR単体へ通す
  開発者向け回帰確認。正式ZIPは作らない。

Mac正本からSMB変更不可スナップショットを経由するWindows実機引き渡しツールは、
公開製品ソースではなく運用環境側で管理します。

過去のWindows OCR＋NDLOCR Fusion検証と常駐RAMスパイクは、本体実装とWindows実測が完了したため
削除した。検証結果は`docs/poetore-ndlocr-resident-integration-plan.md`に保存している。

## 開発用のユーザーデータ保存先

通常起動では、設定ファイルは `%APPDATA%\PoENavi\config.json` に保存されます。

config.json の構造変更・移行処理・設定保存まわりを検証するときは、普段使いの設定を汚さないように `run_dev.bat` から起動してください。

`run_dev.bat` は `%LOCALAPPDATA%\PoENavi\DevRuntime` に開発確認専用の
Python仮想環境を作り、`requirements.txt`の内容が変わった時だけ依存関係を更新します。
アプリは必ずこの隔離環境のPythonから起動するため、通常利用しているPython環境を変更しません。
初回起動または依存更新時は、導入完了まで起動画面を閉じずに待ってください。

また、起動中だけ以下を設定します。

```bat
POENAVI_USER_DATA_DIR=%~dp0.dev-user-data
```

この場合、開発用の設定はアプリフォルダ内の `.dev-user-data\config.json` に保存されます。
Windows全体の環境変数として `POENAVI_USER_DATA_DIR` を恒久追加する必要はありません。

## PoE2 Act 2の分岐ガイド

ケス・マストドン・タイタンの各終端ガイドは、専用の永続フラグを増やさず、
既存の`zone_visit_counts`にある3終端エリアの訪問状況から次の案内先を導出します。
各zone直下の`act2_route_guides`へ、`keth`、`mastodon`、`titan`、`onward`のうち
その終端から到達し得る3キーを差分保存し、未設定項目は`default`ガイドを継承します。

`run_dev.bat`で起動した設定画面の「エリア情報」では、埋葬された神殿、骨の穴、
タイタンの洞窟の行にだけ「分岐ガイド」ボタンが表示されます。各ボタンの3タブから、
本文、要約、みにナビ本文、読み上げ文を編集できます。


## 配布用の初期設定テンプレート

初回起動時の設定テンプレートは `default_config.json` です。
初期ホットキーや初期表示設定の正本はこのファイルです。配布前に初期設定を変えたい場合は、このファイルを編集してください。
コード内に初期設定辞書は持たない方針です。`default_config.json` が無い/壊れている場合は起動時に明確なエラーになります。

`build_exe.bat` は `default_config.json` をexe配布フォルダに同梱します。
一方、ユーザーごとの実設定は `%APPDATA%\PoENavi\config.json` に作成・保存されます。

旧バージョン互換のため、アプリ本体フォルダ直下に `config.json` が残っていて、かつ `%APPDATA%\PoENavi\config.json` がまだ無い場合だけ、その旧 `config.json` を移行します。
新規配布物には `config.json` を同梱しません。

## ぽえとれTradeデータ更新

新リーグや公式Tradeデータ変更時は、個別生成器を直接反映する前に総合入口を使います。

```bash
# 読み取り専用監査
python scripts/update_poetore_trade_data.py

# 最新データから隔離候補とJSON／Markdownレポートを生成
python scripts/update_poetore_trade_data.py --refresh

# 必要に応じて代表12 fixtureを公式Trade検索APIへ実送信
python scripts/update_poetore_trade_data.py --refresh --verify-api

# レビュー済みmanifestと候補だけを正本へ原子的に反映
python scripts/update_poetore_trade_data.py \
  --apply build/poetore-update-candidate/manifest.json
```

`--refresh`は正本を変更しません。`--apply`はレビュー時点の正本または候補のSHA-256が
変わっていれば停止し、複数ファイルの置換途中に失敗した場合は全正本を復元します。
Awakenedが取得不能な場合は`--official-mods-only`を付け、既存のAwakened由来派生情報を
保持したまま、公式Trade・RePoE・PoENavi独自台帳だけで監査・候補生成できます。

詳細は`docs/poetore-league-data-update-plan.md`を参照してください。
