#property copyright "Custom"
#property version   "2.00"
#property strict

// Zero-base standalone EA modeled from 097/098 behavior:
// - Side-based basket management
// - Fibonacci-like lot ladder averaging
// - Trend-biased side lock
// - Weekly time window control (new entries only)

enum ENUM_SIDE
{
   SIDE_BUY = 0,
   SIDE_SELL = 1
};

input string ea_name = "Original_Engine_MT4_v2_00";
input int    timeframe_signal = PERIOD_M1;

input bool   kai_enable = true;
input bool   uri_enable = true;
input bool   kai_chumon_stop = false;
input bool   uri_chumon_stop = false;

input string lot_ladder = "0.01,0.02,0.03,0.05,0.08,0.13,0.21,0.34,0.55,0.89,1.44,2.33";
input int    max_nanpin_kazu = 13;
input int    nanpin_kankaku_point = 250;
input double overflow_lot_bai = 1.30;

input double kai_basket_rikaku_yen = 300.0;
input double uri_basket_rikaku_yen = 300.0;
input double kai_basket_songiri_yen = 120000.0;
input double uri_basket_songiri_yen = 120000.0;
input int    songiri_cooldown_min = 10;
input int    side_lock_min = 10;

input int    max_spread_point = 120;
input int    slippage_point = 30;
input bool   entry_newbar_only = false;
input bool   shoki_ryodate = true;
input bool   shoki_single_on_trend = true;

input int    trend_ema_fast = 20;
input int    trend_ema_slow = 60;
input int    trend_lock_gap_point = 80;
input int    trend_single_gap_point = 100;

input int    rsi_period = 14;
input int    rsi_kai_max = 48;
input int    rsi_uri_min = 52;
input int    pullback_point = 60;

input bool   shuyoubi_timefilter = true;
input bool   getsuyobi = true;
input string getsu_kai_start = "0:00";
input string getsu_kai_end = "24:00";
input string getsu_uri_start = "0:00";
input string getsu_uri_end = "24:00";
input bool   kayobi = true;
input string ka_kai_start = "0:00";
input string ka_kai_end = "24:00";
input string ka_uri_start = "0:00";
input string ka_uri_end = "24:00";
input bool   suiyobi = true;
input string sui_kai_start = "0:00";
input string sui_kai_end = "24:00";
input string sui_uri_start = "0:00";
input string sui_uri_end = "24:00";
input bool   mokuyobi = true;
input string moku_kai_start = "0:00";
input string moku_kai_end = "24:00";
input string moku_uri_start = "0:00";
input string moku_uri_end = "24:00";
input bool   kinyobi = true;
input string kin_kai_start = "0:00";
input string kin_kai_end = "24:00";
input string kin_uri_start = "0:00";
input string kin_uri_end = "24:00";
input bool   doyobi = false;
input string do_kai_start = "0:00";
input string do_kai_end = "24:00";
input string do_uri_start = "0:00";
input string do_uri_end = "24:00";
input bool   nichiyobi = false;
input string nichi_kai_start = "0:00";
input string nichi_kai_end = "24:00";
input string nichi_uri_start = "0:00";
input string nichi_uri_end = "24:00";

input int    magic_kai = 22001;
input int    magic_uri = 22002;
input string order_comment = "ORGv2";

datetime g_last_bar_time = 0;
datetime g_lock_kai_until = 0;
datetime g_lock_uri_until = 0;
datetime g_cooldown_until = 0;

double g_lot_steps[];
int g_lot_steps_count = 0;

double NormalizeLot(double lot)
{
   double min_lot = MarketInfo(Symbol(), MODE_MINLOT);
   double max_lot = MarketInfo(Symbol(), MODE_MAXLOT);
   double step = MarketInfo(Symbol(), MODE_LOTSTEP);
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
   int hh = StrToInteger(hs);
   int mm = StrToInteger(ms);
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

bool IsEntryTimeAllowed(const int type)
{
   if(!shuyoubi_timefilter)
      return true;

   datetime now_t = TimeCurrent();
   int wday = TimeDayOfWeek(now_t);
   int now_min = TimeHour(now_t) * 60 + TimeMinute(now_t);

   bool enabled;
   string kai_start, kai_end, uri_start, uri_end;
   GetWeekRule(wday, enabled, kai_start, kai_end, uri_start, uri_end);
   if(!enabled)
      return false;

   if(type == OP_BUY)
      return IsInTimeRange(kai_start, kai_end, now_min);
   if(type == OP_SELL)
      return IsInTimeRange(uri_start, uri_end, now_min);
   return true;
}

bool IsNewBar()
{
   datetime t = iTime(Symbol(), timeframe_signal, 0);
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

double GetTrendGapPoint()
{
   if(trend_ema_fast <= 1 || trend_ema_slow <= trend_ema_fast)
      return 0.0;
   double point = MarketInfo(Symbol(), MODE_POINT);
   if(point <= 0.0) point = 0.01;
   double ema_f = iMA(Symbol(), timeframe_signal, trend_ema_fast, 0, MODE_EMA, PRICE_CLOSE, 1);
   double ema_s = iMA(Symbol(), timeframe_signal, trend_ema_slow, 0, MODE_EMA, PRICE_CLOSE, 1);
   return (ema_f - ema_s) / point;
}

void LockSide(const int type, const int minutes)
{
   if(minutes <= 0)
      return;
   datetime until = TimeCurrent() + minutes * 60;
   if(type == OP_BUY)
   {
      if(until > g_lock_kai_until)
         g_lock_kai_until = until;
   }
   else if(type == OP_SELL)
   {
      if(until > g_lock_uri_until)
         g_lock_uri_until = until;
   }
}

bool IsSideLocked(const int type)
{
   datetime now_t = TimeCurrent();
   if(type == OP_BUY)  return (now_t < g_lock_kai_until);
   if(type == OP_SELL) return (now_t < g_lock_uri_until);
   return false;
}

void UpdateTrendLock(bool new_bar)
{
   if(!new_bar)
      return;

   double gap = GetTrendGapPoint();
   if(MathAbs(gap) < trend_lock_gap_point)
      return;

   if(gap > 0)
      LockSide(OP_SELL, side_lock_min);
   else
      LockSide(OP_BUY, side_lock_min);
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
      double x = StrToDouble(Trim(items[i]));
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

int CountBasket(const int type, const int magic, double &profit_sum, double &latest_open, datetime &latest_time)
{
   profit_sum = 0.0;
   latest_open = 0.0;
   latest_time = 0;
   int count = 0;

   int total = OrdersTotal();
   for(int i = 0; i < total; i++)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES))
         continue;
      if(OrderSymbol() != Symbol())
         continue;
      if(OrderMagicNumber() != magic)
         continue;
      if(OrderType() != type)
         continue;

      count++;
      profit_sum += OrderProfit() + OrderSwap() + OrderCommission();
      if(OrderOpenTime() >= latest_time)
      {
         latest_time = OrderOpenTime();
         latest_open = OrderOpenPrice();
      }
   }
   return count;
}

bool OpenOrder(const int type, const int magic, const double lot)
{
   double xlot = NormalizeLot(lot);
   if(xlot <= 0.0)
      return false;

   RefreshRates();
   double price = (type == OP_BUY ? Ask : Bid);
   int ticket = OrderSend(Symbol(), type, xlot, price, slippage_point, 0, 0, order_comment, magic, 0, clrNONE);
   if(ticket < 0)
   {
      Print("OpenOrder failed. type=", type, " lot=", DoubleToString(xlot, 2), " err=", GetLastError());
      return false;
   }
   return true;
}

int CloseBasket(const int type, const int magic)
{
   int closed = 0;
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES))
         continue;
      if(OrderSymbol() != Symbol())
         continue;
      if(OrderMagicNumber() != magic)
         continue;
      if(OrderType() != type)
         continue;

      RefreshRates();
      double price = (type == OP_BUY ? Bid : Ask);
      if(OrderClose(OrderTicket(), OrderLots(), price, slippage_point, clrNONE))
         closed++;
   }
   return closed;
}

bool EntrySignalKai()
{
   double rsi = iRSI(Symbol(), timeframe_signal, rsi_period, PRICE_CLOSE, 1);
   double ema_f = iMA(Symbol(), timeframe_signal, trend_ema_fast, 0, MODE_EMA, PRICE_CLOSE, 1);
   double close1 = iClose(Symbol(), timeframe_signal, 1);
   double point = MarketInfo(Symbol(), MODE_POINT);
   if(point <= 0.0) point = 0.01;

   bool pullback = (close1 <= ema_f - pullback_point * point);
   return (rsi <= rsi_kai_max || pullback);
}

bool EntrySignalUri()
{
   double rsi = iRSI(Symbol(), timeframe_signal, rsi_period, PRICE_CLOSE, 1);
   double ema_f = iMA(Symbol(), timeframe_signal, trend_ema_fast, 0, MODE_EMA, PRICE_CLOSE, 1);
   double close1 = iClose(Symbol(), timeframe_signal, 1);
   double point = MarketInfo(Symbol(), MODE_POINT);
   if(point <= 0.0) point = 0.01;

   bool pullback = (close1 >= ema_f + pullback_point * point);
   return (rsi >= rsi_uri_min || pullback);
}

void ManageSide(const int type, const int magic, const bool side_enable, const bool side_stop, const double tp_yen, const double sl_yen)
{
   double basket_profit, latest_open;
   datetime latest_time;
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

   double point = MarketInfo(Symbol(), MODE_POINT);
   if(point <= 0.0) point = 0.01;
   double dist = nanpin_kankaku_point * point;
   RefreshRates();

   bool adverse = false;
   if(type == OP_BUY)
      adverse = (Bid <= latest_open - dist);
   else
      adverse = (Ask >= latest_open + dist);

   if(adverse)
   {
      double lot = GetNextLotByCount(count);
      OpenOrder(type, magic, lot);
   }
}

void TrySeedAndReentry(bool new_bar)
{
   UpdateTrendLock(new_bar);

   if(entry_newbar_only && !new_bar)
      return;
   if(TimeCurrent() < g_cooldown_until)
      return;

   double point = MarketInfo(Symbol(), MODE_POINT);
   if(point <= 0.0) point = 0.01;
   double spread = (Ask - Bid) / point;
   if(spread > max_spread_point)
      return;

   double p1, p2, op1, op2;
   datetime t1, t2;
   int kai_count = CountBasket(OP_BUY, magic_kai, p1, op1, t1);
   int uri_count = CountBasket(OP_SELL, magic_uri, p2, op2, t2);

   bool kai_allowed = (kai_enable && !kai_chumon_stop && !IsSideLocked(OP_BUY) && IsEntryTimeAllowed(OP_BUY));
   bool uri_allowed = (uri_enable && !uri_chumon_stop && !IsSideLocked(OP_SELL) && IsEntryTimeAllowed(OP_SELL));

   if(kai_count == 0 && uri_count == 0)
   {
      double gap = GetTrendGapPoint();
      if(shoki_single_on_trend && MathAbs(gap) >= trend_single_gap_point)
      {
         if(gap > 0 && kai_allowed)
            OpenOrder(OP_BUY, magic_kai, GetNextLotByCount(0));
         else if(gap < 0 && uri_allowed)
            OpenOrder(OP_SELL, magic_uri, GetNextLotByCount(0));
         return;
      }

      if(shoki_ryodate)
      {
         if(kai_allowed) OpenOrder(OP_BUY, magic_kai, GetNextLotByCount(0));
         if(uri_allowed) OpenOrder(OP_SELL, magic_uri, GetNextLotByCount(0));
         return;
      }
   }

   if(kai_count == 0 && kai_allowed && EntrySignalKai())
      OpenOrder(OP_BUY, magic_kai, GetNextLotByCount(0));
   if(uri_count == 0 && uri_allowed && EntrySignalUri())
      OpenOrder(OP_SELL, magic_uri, GetNextLotByCount(0));
}

int OnInit()
{
   if(!ParseLotLadder())
   {
      Print("lot_ladder parse failed: ", lot_ladder);
      return(INIT_PARAMETERS_INCORRECT);
   }

   Print(ea_name, " initialized on ", Symbol(), " lot_steps=", g_lot_steps_count);
   return(INIT_SUCCEEDED);
}

void OnTick()
{
   bool new_bar = IsNewBar();

   ManageSide(OP_BUY, magic_kai, kai_enable, kai_chumon_stop, kai_basket_rikaku_yen, kai_basket_songiri_yen);
   ManageSide(OP_SELL, magic_uri, uri_enable, uri_chumon_stop, uri_basket_rikaku_yen, uri_basket_songiri_yen);
   TrySeedAndReentry(new_bar);
}

