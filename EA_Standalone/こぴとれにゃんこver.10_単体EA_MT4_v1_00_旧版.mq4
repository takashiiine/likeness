#property copyright "Custom"
#property version   "1.00"
#property strict

// Standalone strategy EA (no copy bridge).
// Designed as a data-informed baseline for GOLD M1 behavior.

input bool   buy_enable = true;
input bool   sell_enable = true;

input double kihon_lot = 0.01;
input double nanpin_bai = 1.00;
input int    max_nanpin_kazu = 6;
input int    nanpin_kankaku_point = 250; // points

input double basket_rikaku_yen = 250.0;   // close side basket when >= this profit
input double basket_songiri_yen = 3000.0; // close side basket when <= -this loss
input int    songiri_cooldown_min = 10;   // block new entries after basket stop

input int    max_spread_point = 120;
input int    slippage_point = 30;
input bool   entry_newbar_only = false;
input bool   shoki_entry_imusignal = true; // if both sides are flat, allow immediate entry
input bool   side_lock_enable = true;
input int    side_lock_min = 10; // lock duration minutes
input bool   trend_lock_enable = true;
input int    trend_ema_fast = 20;
input int    trend_ema_slow = 60;
input int    trend_lock_gap_point = 80; // lock opposite side if EMA gap exceeds this

input int    rsi_period = 14;
input int    bb_period = 20;
input double bb_dev = 2.0;
input bool   use_bb_filter = false;
input int    rsi_buy_max = 48;
input int    rsi_sell_min = 52;

input int    magic_buy = 21001;
input int    magic_sell = 21002;
input string order_comment = "ORGv1";

datetime g_last_bar_time = 0;
datetime g_block_new_until = 0;
datetime g_lock_buy_until = 0;
datetime g_lock_sell_until = 0;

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

   double k = MathFloor((x + 1e-12) / step);
   x = k * step;
   if(x < min_lot)
      return 0.0;

   int digits = (int)MathCeil(-MathLog10(step));
   if(digits < 0) digits = 0;
   if(digits > 8) digits = 8;
   return NormalizeDouble(x, digits);
}

bool IsNewBar()
{
   datetime t = iTime(Symbol(), PERIOD_M1, 0);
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

int CountBasket(const int type, const int magic, double &lots, double &profit, double &last_open_price, datetime &last_open_time)
{
   lots = 0.0;
   profit = 0.0;
   last_open_price = 0.0;
   last_open_time = 0;

   int cnt = 0;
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

      cnt++;
      lots += OrderLots();
      profit += (OrderProfit() + OrderSwap() + OrderCommission());

      if(OrderOpenTime() >= last_open_time)
      {
         last_open_time = OrderOpenTime();
         last_open_price = OrderOpenPrice();
      }
   }
   return cnt;
}

bool OpenByType(const int type, const int magic, const double lot)
{
   double xlot = NormalizeLot(lot);
   if(xlot <= 0.0)
      return false;

   RefreshRates();
   double price = (type == OP_BUY ? Ask : Bid);
   int ticket = OrderSend(Symbol(), type, xlot, price, slippage_point, 0, 0, order_comment, magic, 0, clrNONE);
   if(ticket < 0)
   {
      Print("Open failed type=", type, " lot=", DoubleToString(xlot, 2), " err=", GetLastError());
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

void LockSide(const int type, const int minutes)
{
   if(!side_lock_enable || minutes <= 0)
      return;

   datetime until = TimeCurrent() + minutes * 60;
   if(type == OP_BUY)
   {
      if(until > g_lock_buy_until)
         g_lock_buy_until = until;
   }
   else if(type == OP_SELL)
   {
      if(until > g_lock_sell_until)
         g_lock_sell_until = until;
   }
}

bool IsSideLocked(const int type)
{
   if(!side_lock_enable)
      return false;

   datetime now_t = TimeCurrent();
   if(type == OP_BUY)
      return (now_t < g_lock_buy_until);
   if(type == OP_SELL)
      return (now_t < g_lock_sell_until);
   return false;
}

void UpdateTrendLock(const bool new_bar)
{
   if(!side_lock_enable || !trend_lock_enable || !new_bar)
      return;
   if(trend_ema_fast <= 1 || trend_ema_slow <= trend_ema_fast)
      return;

   double ema_fast = iMA(Symbol(), PERIOD_M1, trend_ema_fast, 0, MODE_EMA, PRICE_CLOSE, 1);
   double ema_slow = iMA(Symbol(), PERIOD_M1, trend_ema_slow, 0, MODE_EMA, PRICE_CLOSE, 1);
   double point = MarketInfo(Symbol(), MODE_POINT);
   if(point <= 0.0) point = 0.01;

   double gap_point = MathAbs(ema_fast - ema_slow) / point;
   if(gap_point < trend_lock_gap_point)
      return;

   // up trend -> lock sell, down trend -> lock buy
   if(ema_fast > ema_slow)
      LockSide(OP_SELL, side_lock_min);
   else if(ema_fast < ema_slow)
      LockSide(OP_BUY, side_lock_min);
}

bool EntrySignalBuy()
{
   double rsi = iRSI(Symbol(), PERIOD_M1, rsi_period, PRICE_CLOSE, 1);
   if(!use_bb_filter)
      return (rsi <= rsi_buy_max);

   double bb_lower = iBands(Symbol(), PERIOD_M1, bb_period, bb_dev, 0, PRICE_CLOSE, MODE_LOWER, 1);
   double close1 = iClose(Symbol(), PERIOD_M1, 1);
   return (rsi <= rsi_buy_max && close1 <= bb_lower);
}

bool EntrySignalSell()
{
   double rsi = iRSI(Symbol(), PERIOD_M1, rsi_period, PRICE_CLOSE, 1);
   if(!use_bb_filter)
      return (rsi >= rsi_sell_min);

   double bb_upper = iBands(Symbol(), PERIOD_M1, bb_period, bb_dev, 0, PRICE_CLOSE, MODE_UPPER, 1);
   double close1 = iClose(Symbol(), PERIOD_M1, 1);
   return (rsi >= rsi_sell_min && close1 >= bb_upper);
}

void ManageSide(const int type, const int magic, const bool side_enable)
{
   double lots, profit, last_open_price;
   datetime last_open_time;
   int count = CountBasket(type, magic, lots, profit, last_open_price, last_open_time);

   if(count <= 0)
      return;

   if(profit >= basket_rikaku_yen)
   {
      CloseBasket(type, magic);
      return;
   }

   if(profit <= -MathAbs(basket_songiri_yen))
   {
      CloseBasket(type, magic);
      g_block_new_until = TimeCurrent() + songiri_cooldown_min * 60;
      // after basket stop, keep that side paused to avoid immediate re-entry.
      LockSide(type, side_lock_min);
      return;
   }

   if(count >= max_nanpin_kazu)
      return;

   if(!side_enable)
      return;
   if(IsSideLocked(type))
      return;

   RefreshRates();
   double point = MarketInfo(Symbol(), MODE_POINT);
   if(point <= 0.0) point = 0.01;
   double dist = nanpin_kankaku_point * point;

   bool adverse = false;
   if(type == OP_BUY)
      adverse = (Bid <= last_open_price - dist);
   else
      adverse = (Ask >= last_open_price + dist);

   if(adverse)
   {
      double lot = kihon_lot * MathPow(nanpin_bai, count);
      OpenByType(type, magic, lot);
   }
}

void TryNewEntries(const bool new_bar)
{
   UpdateTrendLock(new_bar);

   if(TimeCurrent() < g_block_new_until)
      return;
   if(entry_newbar_only && !new_bar)
      return;

   double spread = (Ask - Bid) / MarketInfo(Symbol(), MODE_POINT);
   if(spread > max_spread_point)
      return;

   double lots_buy, profit_buy, last_buy_price;
   datetime last_buy_time;
   int buy_count = CountBasket(OP_BUY, magic_buy, lots_buy, profit_buy, last_buy_price, last_buy_time);

   double lots_sell, profit_sell, last_sell_price;
   datetime last_sell_time;
   int sell_count = CountBasket(OP_SELL, magic_sell, lots_sell, profit_sell, last_sell_price, last_sell_time);

   if(shoki_entry_imusignal && buy_count == 0 && sell_count == 0)
   {
      if(buy_enable && !IsSideLocked(OP_BUY))
         OpenByType(OP_BUY, magic_buy, kihon_lot);
      if(sell_enable && !IsSideLocked(OP_SELL))
         OpenByType(OP_SELL, magic_sell, kihon_lot);
      return;
   }

   if(buy_enable && buy_count == 0 && !IsSideLocked(OP_BUY) && EntrySignalBuy())
      OpenByType(OP_BUY, magic_buy, kihon_lot);

   if(sell_enable && sell_count == 0 && !IsSideLocked(OP_SELL) && EntrySignalSell())
      OpenByType(OP_SELL, magic_sell, kihon_lot);
}

int OnInit()
{
   Print("Original_Engine_MT4_v1_00 initialized on ", Symbol());
   return(INIT_SUCCEEDED);
}

void OnTick()
{
   bool new_bar = IsNewBar();

   ManageSide(OP_BUY, magic_buy, buy_enable);
   ManageSide(OP_SELL, magic_sell, sell_enable);
   TryNewEntries(new_bar);
}
