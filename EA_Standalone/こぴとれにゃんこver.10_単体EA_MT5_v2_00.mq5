#property copyright "Custom"
#property version   "2.00"
#property strict

#include <Trade/Trade.mqh>

// MT5 standalone EA port of OriginalEngine v2.00 (MT4).
// Target behavior:
// - Side-based basket management
// - Fibonacci-like lot ladder averaging
// - Trend-biased side lock
// - Weekly time window control (new entries only)

input(name="EA名")                 string          ea_name = "Original_Engine_MT5_v2_00";
input(name="シグナル時間足")       ENUM_TIMEFRAMES timeframe_signal = PERIOD_M1;

input(name="買いを有効")           bool   kai_enable = true;
input(name="売りを有効")           bool   uri_enable = true;
input(name="買い注文を停止")       bool   kai_chumon_stop = false;
input(name="売り注文を停止")       bool   uri_chumon_stop = false;

input(name="ロット段（カンマ区切り）") string lot_ladder = "0.01,0.02,0.03,0.05,0.08,0.13,0.21,0.34,0.55,0.89,1.44,2.33";
input(name="最大ナンピン数")          int    max_nanpin_kazu = 13;
input(name="ナンピン間隔（point）")    int    nanpin_kankaku_point = 250;
input(name="ロット段超過時の倍率")      double overflow_lot_bai = 1.30;

input(name="買いバスケット利確額（円）") double kai_basket_rikaku_yen = 200.0;
input(name="売りバスケット利確額（円）") double uri_basket_rikaku_yen = 200.0;
input(name="買いバスケット損切額（円）") double kai_basket_songiri_yen = 50000.0;
input(name="売りバスケット損切額（円）") double uri_basket_songiri_yen = 50000.0;
input(name="損切後クールダウン（分）")   int    songiri_cooldown_min = 10;
input(name="片側ロック時間（分）")       int    side_lock_min = 10;

input(name="最大スプレッド（point）")   int    max_spread_point = 120;
input(name="許容スリッページ（point）") int    slippage_point = 30;
input(name="新バーでのみ新規")          bool   entry_newbar_only = false;
input(name="初期両建てを許可")          bool   shoki_ryodate = true;
input(name="強トレンド時は片側開始")     bool   shoki_single_on_trend = true;

input(name="トレンドEMA短期")           int    trend_ema_fast = 20;
input(name="トレンドEMA長期")           int    trend_ema_slow = 60;
input(name="片側ロック閾値（point）")   int    trend_lock_gap_point = 80;
input(name="片側開始閾値（point）")     int    trend_single_gap_point = 100;

input(name="RSI期間")                  int    rsi_period = 14;
input(name="買いRSI上限")              int    rsi_kai_max = 48;
input(name="売りRSI下限")              int    rsi_uri_min = 52;
input(name="プルバック閾値（point）")   int    pullback_point = 60;

input(name="曜日時間フィルタを有効")     bool   shuyoubi_timefilter = true;
input(name="月曜日を有効")             bool   getsuyobi = true;
input(name="月曜 買い開始")            string getsu_kai_start = "0:00";
input(name="月曜 買い終了")            string getsu_kai_end = "24:00";
input(name="月曜 売り開始")            string getsu_uri_start = "0:00";
input(name="月曜 売り終了")            string getsu_uri_end = "24:00";
input(name="火曜日を有効")             bool   kayobi = true;
input(name="火曜 買い開始")            string ka_kai_start = "0:00";
input(name="火曜 買い終了")            string ka_kai_end = "24:00";
input(name="火曜 売り開始")            string ka_uri_start = "0:00";
input(name="火曜 売り終了")            string ka_uri_end = "24:00";
input(name="水曜日を有効")             bool   suiyobi = true;
input(name="水曜 買い開始")            string sui_kai_start = "0:00";
input(name="水曜 買い終了")            string sui_kai_end = "24:00";
input(name="水曜 売り開始")            string sui_uri_start = "0:00";
input(name="水曜 売り終了")            string sui_uri_end = "24:00";
input(name="木曜日を有効")             bool   mokuyobi = true;
input(name="木曜 買い開始")            string moku_kai_start = "0:00";
input(name="木曜 買い終了")            string moku_kai_end = "24:00";
input(name="木曜 売り開始")            string moku_uri_start = "0:00";
input(name="木曜 売り終了")            string moku_uri_end = "24:00";
input(name="金曜日を有効")             bool   kinyobi = true;
input(name="金曜 買い開始")            string kin_kai_start = "0:00";
input(name="金曜 買い終了")            string kin_kai_end = "24:00";
input(name="金曜 売り開始")            string kin_uri_start = "0:00";
input(name="金曜 売り終了")            string kin_uri_end = "24:00";
input(name="土曜日を有効")             bool   doyobi = false;
input(name="土曜 買い開始")            string do_kai_start = "0:00";
input(name="土曜 買い終了")            string do_kai_end = "24:00";
input(name="土曜 売り開始")            string do_uri_start = "0:00";
input(name="土曜 売り終了")            string do_uri_end = "24:00";
input(name="日曜日を有効")             bool   nichiyobi = false;
input(name="日曜 買い開始")            string nichi_kai_start = "0:00";
input(name="日曜 買い終了")            string nichi_kai_end = "24:00";
input(name="日曜 売り開始")            string nichi_uri_start = "0:00";
input(name="日曜 売り終了")            string nichi_uri_end = "24:00";

input(name="買いマジック番号")         long   magic_kai = 22001;
input(name="売りマジック番号")         long   magic_uri = 22002;
input(name="注文コメント")             string order_comment = "ORGv2";

datetime g_last_bar_time = 0;
datetime g_lock_kai_until = 0;
datetime g_lock_uri_until = 0;
datetime g_cooldown_until = 0;

double g_lot_steps[];
int    g_lot_steps_count = 0;

int g_rsi_handle = INVALID_HANDLE;
int g_ema_fast_handle = INVALID_HANDLE;
int g_ema_slow_handle = INVALID_HANDLE;

CTrade g_trade;

double NormalizeLot(double lot)
{
   double min_lot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double max_lot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   double step    = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   if(step <= 0.0 || max_lot <= 0.0)
      return 0.0;

   double x = lot;
   if(x > max_lot)
      x = max_lot;

   x = MathFloor((x + 1e-12) / step) * step;
   if(x < min_lot)
      return 0.0;

   int digits = (int)MathRound(-MathLog10(step));
   if(digits < 0) digits = 0;
   if(digits > 8) digits = 8;
   return NormalizeDouble(x, digits);
}

string Trim(const string s)
{
   string x = s;
   StringTrimLeft(x);
   StringTrimRight(x);
   return x;
}

bool ParseTimeHM(const string raw, int &minutes_out)
{
   string t = Trim(raw);
   int p = StringFind(t, ":");
   if(p < 0)
      return false;

   string hs = StringSubstr(t, 0, p);
   string ms = StringSubstr(t, p + 1);
   int hh = (int)StringToInteger(hs);
   int mm = (int)StringToInteger(ms);
   if(hh < 0 || hh > 24 || mm < 0 || mm > 59)
      return false;
   if(hh == 24 && mm != 0)
      return false;

   minutes_out = hh * 60 + mm;
   return true;
}

bool IsInTimeRange(const string start_s, const string end_s, int now_minute)
{
   int s = 0;
   int e = 24 * 60;
   bool ok_s = ParseTimeHM(start_s, s);
   bool ok_e = ParseTimeHM(end_s, e);
   if(!ok_s || !ok_e)
      return true;
   if(s == e)
      return true;

   if(s < e)
      return (now_minute >= s && now_minute < e);
   return (now_minute >= s || now_minute < e);
}

void GetWeekRule(const int wday, bool &enabled, string &kai_start, string &kai_end, string &uri_start, string &uri_end)
{
   enabled = true;
   kai_start = "0:00"; kai_end = "24:00";
   uri_start = "0:00"; uri_end = "24:00";

   if(wday == 0) { enabled = nichiyobi; kai_start = nichi_kai_start; kai_end = nichi_kai_end; uri_start = nichi_uri_start; uri_end = nichi_uri_end; return; }
   if(wday == 1) { enabled = getsuyobi; kai_start = getsu_kai_start; kai_end = getsu_kai_end; uri_start = getsu_uri_start; uri_end = getsu_uri_end; return; }
   if(wday == 2) { enabled = kayobi; kai_start = ka_kai_start; kai_end = ka_kai_end; uri_start = ka_uri_start; uri_end = ka_uri_end; return; }
   if(wday == 3) { enabled = suiyobi; kai_start = sui_kai_start; kai_end = sui_kai_end; uri_start = sui_uri_start; uri_end = sui_uri_end; return; }
   if(wday == 4) { enabled = mokuyobi; kai_start = moku_kai_start; kai_end = moku_kai_end; uri_start = moku_uri_start; uri_end = moku_uri_end; return; }
   if(wday == 5) { enabled = kinyobi; kai_start = kin_kai_start; kai_end = kin_kai_end; uri_start = kin_uri_start; uri_end = kin_uri_end; return; }
   if(wday == 6) { enabled = doyobi; kai_start = do_kai_start; kai_end = do_kai_end; uri_start = do_uri_start; uri_end = do_uri_end; return; }
}

bool IsEntryTimeAllowed(const ENUM_POSITION_TYPE type)
{
   if(!shuyoubi_timefilter)
      return true;

   datetime now_t = TimeCurrent();
   MqlDateTime dt;
   TimeToStruct(now_t, dt);
   int wday = dt.day_of_week;
   int now_min = dt.hour * 60 + dt.min;

   bool enabled;
   string kai_start, kai_end, uri_start, uri_end;
   GetWeekRule(wday, enabled, kai_start, kai_end, uri_start, uri_end);
   if(!enabled)
      return false;

   if(type == POSITION_TYPE_BUY)
      return IsInTimeRange(kai_start, kai_end, now_min);
   if(type == POSITION_TYPE_SELL)
      return IsInTimeRange(uri_start, uri_end, now_min);
   return true;
}

bool IsNewBar()
{
   datetime t = iTime(_Symbol, timeframe_signal, 0);
   if(t <= 0)
      return false;

   if(g_last_bar_time == 0)
   {
      g_last_bar_time = t;
      return false;
   }

   if(t != g_last_bar_time)
   {
      g_last_bar_time = t;
      return true;
   }
   return false;
}

bool ReadOneValue(const int handle, const int shift, double &out_value)
{
   if(handle == INVALID_HANDLE)
      return false;

   double buf[];
   ArraySetAsSeries(buf, true);
   if(CopyBuffer(handle, 0, shift, 1, buf) < 1)
      return false;

   out_value = buf[0];
   return true;
}

double GetTrendGapPoint()
{
   if(trend_ema_fast <= 1 || trend_ema_slow <= trend_ema_fast)
      return 0.0;

   double ema_f = 0.0;
   double ema_s = 0.0;
   if(!ReadOneValue(g_ema_fast_handle, 1, ema_f) || !ReadOneValue(g_ema_slow_handle, 1, ema_s))
      return 0.0;

   double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(point <= 0.0) point = 0.01;
   return (ema_f - ema_s) / point;
}

void LockSide(const ENUM_POSITION_TYPE type, const int minutes)
{
   if(minutes <= 0)
      return;

   datetime until = TimeCurrent() + minutes * 60;
   if(type == POSITION_TYPE_BUY)
   {
      if(until > g_lock_kai_until)
         g_lock_kai_until = until;
   }
   else if(type == POSITION_TYPE_SELL)
   {
      if(until > g_lock_uri_until)
         g_lock_uri_until = until;
   }
}

bool IsSideLocked(const ENUM_POSITION_TYPE type)
{
   datetime now_t = TimeCurrent();
   if(type == POSITION_TYPE_BUY)  return (now_t < g_lock_kai_until);
   if(type == POSITION_TYPE_SELL) return (now_t < g_lock_uri_until);
   return false;
}

void UpdateTrendLock(const bool new_bar)
{
   if(!new_bar)
      return;

   double gap = GetTrendGapPoint();
   if(MathAbs(gap) < trend_lock_gap_point)
      return;

   if(gap > 0)
      LockSide(POSITION_TYPE_SELL, side_lock_min);
   else
      LockSide(POSITION_TYPE_BUY, side_lock_min);
}

bool ParseLotLadder()
{
   ArrayResize(g_lot_steps, 0);
   g_lot_steps_count = 0;

   string items[];
   int n = StringSplit(lot_ladder, ',', items);
   if(n <= 0)
      return false;

   for(int i = 0; i < n; i++)
   {
      double x = StringToDouble(Trim(items[i]));
      if(x <= 0.0)
         continue;
      int idx = ArraySize(g_lot_steps);
      ArrayResize(g_lot_steps, idx + 1);
      g_lot_steps[idx] = NormalizeLot(x);
   }

   g_lot_steps_count = ArraySize(g_lot_steps);
   return (g_lot_steps_count > 0);
}

double GetNextLotByCount(const int count_now)
{
   if(g_lot_steps_count <= 0)
      return 0.0;

   if(count_now < g_lot_steps_count)
      return NormalizeLot(g_lot_steps[count_now]);

   double lot = g_lot_steps[g_lot_steps_count - 1];
   int overflow_n = count_now - g_lot_steps_count + 1;
   for(int i = 0; i < overflow_n; i++)
      lot *= overflow_lot_bai;
   return NormalizeLot(lot);
}

int CountBasket(const ENUM_POSITION_TYPE type, const long magic, double &profit_sum, double &latest_open, datetime &latest_time)
{
   profit_sum = 0.0;
   latest_open = 0.0;
   latest_time = 0;
   int count = 0;

   int total = (int)PositionsTotal();
   for(int i = 0; i < total; i++)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || !PositionSelectByTicket(ticket))
         continue;

      string sym = PositionGetString(POSITION_SYMBOL);
      if(sym != _Symbol)
         continue;
      long mg = PositionGetInteger(POSITION_MAGIC);
      if(mg != magic)
         continue;
      ENUM_POSITION_TYPE pt = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
      if(pt != type)
         continue;

      count++;
      double p = PositionGetDouble(POSITION_PROFIT);
      double s = PositionGetDouble(POSITION_SWAP);
      profit_sum += (p + s);

      datetime tm = (datetime)PositionGetInteger(POSITION_TIME);
      if(tm >= latest_time)
      {
         latest_time = tm;
         latest_open = PositionGetDouble(POSITION_PRICE_OPEN);
      }
   }
   return count;
}

bool OpenOrder(const ENUM_POSITION_TYPE type, const long magic, const double lot)
{
   double xlot = NormalizeLot(lot);
   if(xlot <= 0.0)
      return false;

   g_trade.SetExpertMagicNumber(magic);
   g_trade.SetDeviationInPoints(slippage_point);

   bool ok = false;
   if(type == POSITION_TYPE_BUY)
      ok = g_trade.Buy(xlot, _Symbol, 0.0, 0.0, 0.0, order_comment);
   else if(type == POSITION_TYPE_SELL)
      ok = g_trade.Sell(xlot, _Symbol, 0.0, 0.0, 0.0, order_comment);

   if(!ok)
   {
      Print("OpenOrder failed. type=", type, " lot=", DoubleToString(xlot, 2),
            " retcode=", g_trade.ResultRetcode(), " err=", GetLastError());
      return false;
   }
   return true;
}

int CloseBasket(const ENUM_POSITION_TYPE type, const long magic)
{
   ulong tickets[];
   ArrayResize(tickets, 0);

   int total = (int)PositionsTotal();
   for(int i = 0; i < total; i++)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || !PositionSelectByTicket(ticket))
         continue;

      if(PositionGetString(POSITION_SYMBOL) != _Symbol)
         continue;
      if(PositionGetInteger(POSITION_MAGIC) != magic)
         continue;
      if((ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE) != type)
         continue;

      int idx = ArraySize(tickets);
      ArrayResize(tickets, idx + 1);
      tickets[idx] = ticket;
   }

   int closed = 0;
   g_trade.SetDeviationInPoints(slippage_point);
   for(int j = 0; j < ArraySize(tickets); j++)
   {
      if(g_trade.PositionClose(tickets[j]))
         closed++;
   }
   return closed;
}

bool EntrySignalKai()
{
   double rsi = 0.0;
   double ema_f = 0.0;
   if(!ReadOneValue(g_rsi_handle, 1, rsi) || !ReadOneValue(g_ema_fast_handle, 1, ema_f))
      return false;

   double close1 = iClose(_Symbol, timeframe_signal, 1);
   if(close1 <= 0.0)
      return false;

   double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(point <= 0.0) point = 0.01;

   bool pullback = (close1 <= ema_f - pullback_point * point);
   return (rsi <= rsi_kai_max || pullback);
}

bool EntrySignalUri()
{
   double rsi = 0.0;
   double ema_f = 0.0;
   if(!ReadOneValue(g_rsi_handle, 1, rsi) || !ReadOneValue(g_ema_fast_handle, 1, ema_f))
      return false;

   double close1 = iClose(_Symbol, timeframe_signal, 1);
   if(close1 <= 0.0)
      return false;

   double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(point <= 0.0) point = 0.01;

   bool pullback = (close1 >= ema_f + pullback_point * point);
   return (rsi >= rsi_uri_min || pullback);
}

void ManageSide(const ENUM_POSITION_TYPE type, const long magic, const bool side_enable, const bool side_stop, const double tp_yen, const double sl_yen)
{
   double basket_profit = 0.0;
   double latest_open = 0.0;
   datetime latest_time = 0;
   int count = CountBasket(type, magic, basket_profit, latest_open, latest_time);
   if(count <= 0)
      return;

   if(basket_profit >= tp_yen)
   {
      CloseBasket(type, magic);
      return;
   }
   if(basket_profit <= -MathAbs(sl_yen))
   {
      CloseBasket(type, magic);
      g_cooldown_until = TimeCurrent() + songiri_cooldown_min * 60;
      LockSide(type, side_lock_min);
      return;
   }

   if(count >= max_nanpin_kazu)
      return;
   if(!side_enable || side_stop)
      return;
   if(IsSideLocked(type))
      return;
   if(!IsEntryTimeAllowed(type))
      return;
   if(TimeCurrent() < g_cooldown_until)
      return;

   double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(point <= 0.0) point = 0.01;
   double dist = nanpin_kankaku_point * point;

   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   bool adverse = false;
   if(type == POSITION_TYPE_BUY)
      adverse = (bid <= latest_open - dist);
   else
      adverse = (ask >= latest_open + dist);

   if(adverse)
   {
      double lot = GetNextLotByCount(count);
      OpenOrder(type, magic, lot);
   }
}

void TrySeedAndReentry(const bool new_bar)
{
   UpdateTrendLock(new_bar);

   if(entry_newbar_only && !new_bar)
      return;
   if(TimeCurrent() < g_cooldown_until)
      return;

   double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(point <= 0.0) point = 0.01;
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   double spread = (ask - bid) / point;
   if(spread > max_spread_point)
      return;

   double p1 = 0.0, p2 = 0.0, op1 = 0.0, op2 = 0.0;
   datetime t1 = 0, t2 = 0;
   int kai_count = CountBasket(POSITION_TYPE_BUY, magic_kai, p1, op1, t1);
   int uri_count = CountBasket(POSITION_TYPE_SELL, magic_uri, p2, op2, t2);

   bool kai_allowed = (kai_enable && !kai_chumon_stop && !IsSideLocked(POSITION_TYPE_BUY) && IsEntryTimeAllowed(POSITION_TYPE_BUY));
   bool uri_allowed = (uri_enable && !uri_chumon_stop && !IsSideLocked(POSITION_TYPE_SELL) && IsEntryTimeAllowed(POSITION_TYPE_SELL));

   if(kai_count == 0 && uri_count == 0)
   {
      double gap = GetTrendGapPoint();
      if(shoki_single_on_trend && MathAbs(gap) >= trend_single_gap_point)
      {
         if(gap > 0 && kai_allowed)
            OpenOrder(POSITION_TYPE_BUY, magic_kai, GetNextLotByCount(0));
         else if(gap < 0 && uri_allowed)
            OpenOrder(POSITION_TYPE_SELL, magic_uri, GetNextLotByCount(0));
         return;
      }

      if(shoki_ryodate)
      {
         if(kai_allowed) OpenOrder(POSITION_TYPE_BUY, magic_kai, GetNextLotByCount(0));
         if(uri_allowed) OpenOrder(POSITION_TYPE_SELL, magic_uri, GetNextLotByCount(0));
         return;
      }
   }

   if(kai_count == 0 && kai_allowed && EntrySignalKai())
      OpenOrder(POSITION_TYPE_BUY, magic_kai, GetNextLotByCount(0));
   if(uri_count == 0 && uri_allowed && EntrySignalUri())
      OpenOrder(POSITION_TYPE_SELL, magic_uri, GetNextLotByCount(0));
}

int OnInit()
{
   if(!ParseLotLadder())
   {
      Print("lot_ladder parse failed: ", lot_ladder);
      return(INIT_PARAMETERS_INCORRECT);
   }

   g_rsi_handle = iRSI(_Symbol, timeframe_signal, rsi_period, PRICE_CLOSE);
   g_ema_fast_handle = iMA(_Symbol, timeframe_signal, trend_ema_fast, 0, MODE_EMA, PRICE_CLOSE);
   g_ema_slow_handle = iMA(_Symbol, timeframe_signal, trend_ema_slow, 0, MODE_EMA, PRICE_CLOSE);
   if(g_rsi_handle == INVALID_HANDLE || g_ema_fast_handle == INVALID_HANDLE || g_ema_slow_handle == INVALID_HANDLE)
   {
      Print("indicator handle create failed. err=", GetLastError());
      return(INIT_FAILED);
   }

   Print(ea_name, " initialized on ", _Symbol, " lot_steps=", g_lot_steps_count);
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   if(g_rsi_handle != INVALID_HANDLE)      IndicatorRelease(g_rsi_handle);
   if(g_ema_fast_handle != INVALID_HANDLE) IndicatorRelease(g_ema_fast_handle);
   if(g_ema_slow_handle != INVALID_HANDLE) IndicatorRelease(g_ema_slow_handle);
}

void OnTick()
{
   bool new_bar = IsNewBar();

   ManageSide(POSITION_TYPE_BUY, magic_kai, kai_enable, kai_chumon_stop, kai_basket_rikaku_yen, kai_basket_songiri_yen);
   ManageSide(POSITION_TYPE_SELL, magic_uri, uri_enable, uri_chumon_stop, uri_basket_rikaku_yen, uri_basket_songiri_yen);
   TrySeedAndReentry(new_bar);
}

