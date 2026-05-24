# XAUUSD ヒストリカルデータ

シミュレーション強化用のゴールド価格データ置き場。

## フォルダ構成

```
Data/XAUUSD/
├── README.md           ← このファイル
├── yahoo/              ← 自動取得（Yahoo GC=F）
├── dukascopy/          ← 自動取得（XAU/USD M1・約1年）
│   ├── chunks/         … 月次チャンク（再開可能）
│   ├── XAUUSD_M1_merged.csv
│   └── meta.json
├── mt4/                ← マージ済みM1のコピー + MT4手動エクスポート
└── histdata/           ← HistData.com から手動DLしたZIP/CSV
```

## 全部自動（推奨・ワンコマンド）

```powershell
cd C:\Users\start\Desktop\likeness
python scripts/run_full_pipeline.py
```

データ取得のみ:

```powershell
python scripts/download_all_market_data.py --data-only
```

- Yahoo: 1d×2y, 1h×1y, 5m×60d, 1m×7d
- Dukascopy: **XAU/USD M1 × 約1年** → `dukascopy/XAUUSD_M1_merged.csv`
- **M1経路シミュ** → `Docs/999_m1_path_comparison.md`
- 月次チャンク保存のため中断しても `--skip-download` で再開可

個別実行:

```powershell
python scripts/download_xauusd_history.py
python scripts/download_dukascopy_m1.py --years 1
```

## 1年M1の手動取得（ブローカー完全一致が必要な場合）

### 方法A: MT4/MT5 からエクスポート（最も正確）

1. XM 等の **GOLD/XAUUSD チャート**を開く
2. `EA_Tools/こぴとれにゃんこver.10_XAUUSD履歴エクスポート_MT4.mq4` をチャートにドラッグ
3. 出力: MT4 の `MQL4/Files/` → ここにコピー:

   `Data/XAUUSD/mt4/XAUUSD_M1_YYYYMMDD_YYYYMMDD.csv`

4. 形式: `datetime,open,high,low,close,volume`

### 方法B: HistData.com（無料・M1）

1. https://www.histdata.com/ → XAU/USD → **1 Minute Bar**
2. 月単位ZIPを12ヶ月分ダウンロード
3. `Data/XAUUSD/histdata/` に展開

### 方法C: Dukascopy（無料・高品質）

- https://www.dukascopy.com/swiss/english/marketwatch/historical/
- ティック/M1を期間指定で取得 → `histdata/` または `mt4/` に配置

## シミュ用途の目安

| データ | 用途 |
|---|---|
| 1m × 1年 | 1分/30秒損切、秒級暴落の経路再現（**必須級**） |
| 5m × 60日 | 中程度の精度 |
| 1h × 1年 | レジーム分析、日次ボラ、暴落日検出 |
| 日足 × 2年 | 長期トレンド、月次検証 |

## 注意

- `GC=F`（Yahoo）と XM の `GOLD` は数ドル差がありうる
- 999.htm の取引再現には **XM口座からのM1エクスポート**が最も信頼できる
- 大容量CSVは Git に入れない（`.gitignore` 済み）
