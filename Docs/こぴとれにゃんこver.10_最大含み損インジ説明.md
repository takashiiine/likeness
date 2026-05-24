# MaxFloatingLoss_Week_MT5

`MaxFloatingLoss_Week_MT5.mq5` は、口座の含み損を定期サンプリングし、過去N日（初期値7日）の「日次最大含み損」を表示・保存するMT5インジケーターです。

## 取得項目

- 日付
- 時刻
- 最大含み損額（その日のサンプル中で最もマイナス）
- その時の残高
- その時の証拠金維持率

## 保存先

- ログ: `MaxFloatingLossLog_<口座番号>.csv`
- 集計レポート: `MaxFloatingLossWeeklyReport_<口座番号>.csv`

`共通フォルダに保存=true` の場合、`Terminal\Common\Files` に保存されます。

## 注意

- このインジケーターは「起動後に記録したサンプル」から集計します。
- そのため、起動前の1週間データは自動復元できません。
- 最初はデータ不足表示になり、時間経過で埋まります。
