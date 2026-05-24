#property copyright "Custom"
#property version   "2.00"
#property strict

enum ENUM_LOT_MODE
{
   LOT_MODE_PERCENT = 0,
   LOT_MODE_MULTIPLIER = 1,
   LOT_MODE_FIXED = 2
};

input string channeru_mei = "likeness_mt45";
input int    koshin_kankaku_sec = 1;
input int    surippeji_points = 30;
input int    jushin_magic = 1200;

input ENUM_LOT_MODE lotto_mode = LOT_MODE_PERCENT;
input double lotto_percent = 100.0;
input double lotto_multiplier = 1.0;
input double lotto_fixed = 0.01;

input bool   gyaku_copy = false;
input bool   sltp_copy = true;
input bool   kessai_douki = true;
input bool   lotto_sa_saitate = true;
input string long_skip_bango = "";   // ex: 3,5
input string short_skip_bango = "";  // ex: 2,4

input bool   source_songiri_enable = false;
input double source_songiri_yen = 0.0; // ex: 5000
input int    saikai_cooldown_min = 10;

input bool   tsuka_pair_henkan_enable = false;
input string tsuka_pair_map = "GOLD=XAUUSD;EURUSD=EURUSDm";

string g_file_name = "";
string g_risk_file_name = "";
string g_comment_prefix = "LK4|";
datetime g_entry_block_until = 0;
string g_pause_gv_key = "";
datetime g_last_block_notice = 0;

struct SourcePos
{
   int sender_login;
   int sender_ticket;
   long source_time_msc;
   string source_symbol;
   string target_symbol;
   int type; // 0=BUY, 1=SELL
   double source_volume;
   double target_volume;
   double sl;
   double tp;
   string key;
};

string BuildFileName()
{
   return "LikenessMT5_" + channeru_mei + ".csv";
}

string BuildRiskFileName()
{
   return "LikenessMT5_" + channeru_mei + "_risk.csv";
}

string BuildPauseGVKey()
{
   return "LK4_PAUSE_" + channeru_mei + "_" + IntegerToString(AccountNumber());
}

string Trim(const string value)
{
   string s = value;
   StringTrimLeft(s);
   StringTrimRight(s);
   return s;
}

int ParseSkipList(const string src, int &values[])
{
   ArrayResize(values, 0);
   string s = Trim(src);
   if(s == "")
      return 0;

   string parts[];
   int total = StringSplit(s, ',', parts);
   int count = 0;
   for(int i = 0; i < total; i++)
   {
      string token = Trim(parts[i]);
      if(token == "")
         continue;

      int v = StrToInteger(token);
      if(v <= 0)
         continue;

      ArrayResize(values, count + 1);
      values[count] = v;
      count++;
   }
   return count;
}

bool ContainsIndex(const int &arr[], const int count, const int target)
{
   for(int i = 0; i < count; i++)
   {
      if(arr[i] == target)
         return true;
   }
   return false;
}

bool IsEarlier(const SourcePos &a, const SourcePos &b)
{
   if(a.source_time_msc < b.source_time_msc)
      return true;
   if(a.source_time_msc > b.source_time_msc)
      return false;
   return (a.sender_ticket < b.sender_ticket);
}

void SortIndexByOpenOrder(const SourcePos &items[], int &indices[], const int count)
{
   for(int i = 0; i < count - 1; i++)
   {
      for(int j = i + 1; j < count; j++)
      {
         int li = indices[i];
         int lj = indices[j];
         if(!IsEarlier(items[li], items[lj]))
         {
            int t = indices[i];
            indices[i] = indices[j];
            indices[j] = t;
         }
      }
   }
}

void ApplySideSkipFilter(SourcePos &items[], int &count)
{
   int long_skip[];
   int short_skip[];
   int long_skip_count = ParseSkipList(long_skip_bango, long_skip);
   int short_skip_count = ParseSkipList(short_skip_bango, short_skip);
   if(long_skip_count == 0 && short_skip_count == 0)
      return;

   bool keep[];
   ArrayResize(keep, count);
   for(int i = 0; i < count; i++)
      keep[i] = true;

   int long_indices[];
   int short_indices[];
   int long_count = 0;
   int short_count = 0;

   for(int i = 0; i < count; i++)
   {
      if(items[i].type == 0)
      {
         ArrayResize(long_indices, long_count + 1);
         long_indices[long_count++] = i;
      }
      else if(items[i].type == 1)
      {
         ArrayResize(short_indices, short_count + 1);
         short_indices[short_count++] = i;
      }
   }

   SortIndexByOpenOrder(items, long_indices, long_count);
   SortIndexByOpenOrder(items, short_indices, short_count);

   for(int i = 0; i < long_count; i++)
   {
      int rank = i + 1;
      if(ContainsIndex(long_skip, long_skip_count, rank))
         keep[long_indices[i]] = false;
   }
   for(int i = 0; i < short_count; i++)
   {
      int rank = i + 1;
      if(ContainsIndex(short_skip, short_skip_count, rank))
         keep[short_indices[i]] = false;
   }

   SourcePos filtered[];
   int filtered_count = 0;
   ArrayResize(filtered, 0);
   for(int i = 0; i < count; i++)
   {
      if(!keep[i])
         continue;
      ArrayResize(filtered, filtered_count + 1);
      filtered[filtered_count++] = items[i];
   }

   ArrayResize(items, filtered_count);
   for(int i = 0; i < filtered_count; i++)
      items[i] = filtered[i];
   count = filtered_count;
}

string BuildKey(const int sender_login, const int sender_ticket)
{
   return IntegerToString(sender_login) + "|" + IntegerToString(sender_ticket);
}

string BuildComment(const string key)
{
   return g_comment_prefix + key;
}

void LoadPauseState()
{
   g_entry_block_until = 0;
   if(g_pause_gv_key == "")
      return;
   if(!GlobalVariableCheck(g_pause_gv_key))
      return;

   double v = GlobalVariableGet(g_pause_gv_key);
   if(v > 0.0)
      g_entry_block_until = (datetime)v;
}

void SavePauseState(const datetime until_time)
{
   g_entry_block_until = until_time;
   if(g_pause_gv_key != "")
      GlobalVariableSet(g_pause_gv_key, (double)until_time);
}

bool IsEntryBlockedNow()
{
   return (g_entry_block_until > TimeCurrent());
}

string MapSymbol(const string source_symbol)
{
   if(!tsuka_pair_henkan_enable)
      return source_symbol;

   string pairs[];
   int count = StringSplit(tsuka_pair_map, ';', pairs);
   for(int i = 0; i < count; i++)
   {
      string pair = Trim(pairs[i]);
      if(pair == "")
         continue;

      string kv[];
      int kv_count = StringSplit(pair, '=', kv);
      if(kv_count != 2)
         continue;

      string left = Trim(kv[0]);
      string right = Trim(kv[1]);
      if(left == source_symbol && right != "")
         return right;
   }

   return source_symbol;
}

double NormalizeVolume(const string symbol, const double raw_volume)
{
   double min_lot = MarketInfo(symbol, MODE_MINLOT);
   double max_lot = MarketInfo(symbol, MODE_MAXLOT);
   double step = MarketInfo(symbol, MODE_LOTSTEP);

   if(step <= 0.0 || max_lot <= 0.0)
      return 0.0;

   double volume = raw_volume;
   if(volume > max_lot)
      volume = max_lot;

   double steps = MathFloor((volume + 1e-12) / step);
   volume = steps * step;
   if(volume < min_lot)
      return 0.0;

   int digits = 2;
   if(step > 0.0)
      digits = (int)MathCeil(-MathLog10(step));
   if(digits < 0)
      digits = 0;
   if(digits > 8)
      digits = 8;

   return NormalizeDouble(volume, digits);
}

double CalcTargetVolume(const SourcePos &src)
{
   double raw = 0.0;
   switch(lotto_mode)
   {
      case LOT_MODE_PERCENT:
         raw = src.source_volume * (lotto_percent / 100.0);
         break;
      case LOT_MODE_MULTIPLIER:
         raw = src.source_volume * lotto_multiplier;
         break;
      case LOT_MODE_FIXED:
         raw = lotto_fixed;
         break;
   }
   return NormalizeVolume(src.target_symbol, raw);
}

bool OpenTargetOrder(const SourcePos &src)
{
   int open_type = src.type;
   if(gyaku_copy)
      open_type = (src.type == 0 ? 1 : 0);

   RefreshRates();
   double price = (open_type == 0 ? MarketInfo(src.target_symbol, MODE_ASK) : MarketInfo(src.target_symbol, MODE_BID));
   if(price <= 0.0)
   {
      Print("Invalid price for symbol: ", src.target_symbol);
      return false;
   }

   int digits = (int)MarketInfo(src.target_symbol, MODE_DIGITS);
   double sl = (sltp_copy ? NormalizeDouble(src.sl, digits) : 0.0);
   double tp = (sltp_copy ? NormalizeDouble(src.tp, digits) : 0.0);
   string comment = BuildComment(src.key);

   int ticket = OrderSend(src.target_symbol,
                          (open_type == 0 ? OP_BUY : OP_SELL),
                          src.target_volume,
                          NormalizeDouble(price, digits),
                          surippeji_points,
                          sl,
                          tp,
                          comment,
                          jushin_magic,
                          0,
                          clrNONE);
   if(ticket < 0)
   {
      Print("Open failed key=", src.key, " symbol=", src.target_symbol, " err=", GetLastError());
      return false;
   }
   return true;
}

bool SourceContainsKey(const SourcePos &items[], const int count, const string key)
{
   for(int i = 0; i < count; i++)
   {
      if(items[i].key == key)
         return true;
   }
   return false;
}

int FindLocalOrderTicket(const string comment, const string symbol, const int type)
{
   int total = OrdersTotal();
   for(int i = 0; i < total; i++)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES))
         continue;
      if(OrderType() != OP_BUY && OrderType() != OP_SELL)
         continue;
      if(OrderComment() != comment)
         continue;
      if(OrderSymbol() != symbol)
         continue;
      if(OrderMagicNumber() != jushin_magic)
         continue;
      if((type == 0 && OrderType() != OP_BUY) || (type == 1 && OrderType() != OP_SELL))
         continue;
      return OrderTicket();
   }
   return 0;
}

bool CloseOrderByTicket(const int ticket)
{
   if(!OrderSelect(ticket, SELECT_BY_TICKET))
      return false;
   int type = OrderType();
   if(type != OP_BUY && type != OP_SELL)
      return false;

   RefreshRates();
   double close_price = (type == OP_BUY ? MarketInfo(OrderSymbol(), MODE_BID) : MarketInfo(OrderSymbol(), MODE_ASK));
   return OrderClose(ticket, OrderLots(), close_price, surippeji_points, clrNONE);
}

bool ModifyOrderSLTP(const int ticket, const double sl, const double tp)
{
   if(!OrderSelect(ticket, SELECT_BY_TICKET))
      return false;
   int digits = (int)MarketInfo(OrderSymbol(), MODE_DIGITS);
   double nsl = NormalizeDouble(sl, digits);
   double ntp = NormalizeDouble(tp, digits);
   return OrderModify(ticket, OrderOpenPrice(), nsl, ntp, 0, clrNONE);
}

bool LoadSource(SourcePos &items[], int &count)
{
   count = 0;
   ArrayResize(items, 0);

   int handle = FileOpen(g_file_name, FILE_READ | FILE_CSV | FILE_COMMON | FILE_ANSI, ',');
   if(handle == INVALID_HANDLE)
   {
      int err = GetLastError();
      if(err != 5004)
         Print("Failed to read source file: ", g_file_name, " err=", err);
      return false;
   }

   while(!FileIsEnding(handle))
   {
      string sender_login_s = FileReadString(handle);
      if(FileIsEnding(handle) && sender_login_s == "")
         break;

      string sender_ticket_s = FileReadString(handle);
      string symbol = FileReadString(handle);
      string type_s = FileReadString(handle);
      string volume_s = FileReadString(handle);
      FileReadString(handle); // price_open
      string sl_s = FileReadString(handle);
      string tp_s = FileReadString(handle);
      string time_msc_s = FileReadString(handle);
      FileReadString(handle); // magic

      if(sender_login_s == "sender_login")
         continue;
      if(sender_login_s == "" || sender_ticket_s == "" || symbol == "")
         continue;

      SourcePos p;
      p.sender_login = StrToInteger(sender_login_s);
      p.sender_ticket = StrToInteger(sender_ticket_s);
      p.source_time_msc = StrToInteger(time_msc_s);
      p.source_symbol = symbol;
      p.target_symbol = MapSymbol(symbol);
      p.type = StrToInteger(type_s);
      p.source_volume = StrToDouble(volume_s);
      p.sl = StrToDouble(sl_s);
      p.tp = StrToDouble(tp_s);
      p.key = BuildKey(p.sender_login, p.sender_ticket);
      p.target_volume = CalcTargetVolume(p);

      if(p.target_volume <= 0.0)
      {
         Print("Skipping key=", p.key, " due to lot constraints on symbol ", p.target_symbol);
         continue;
      }
      if(p.type != 0 && p.type != 1)
         continue;

      ArrayResize(items, count + 1);
      items[count++] = p;
   }

   FileClose(handle);
   ApplySideSkipFilter(items, count);
   return true;
}

void SyncOpenAndModify(const SourcePos &items[], const int count)
{
   for(int i = 0; i < count; i++)
   {
      SourcePos src = items[i];
      int target_type = src.type;
      if(gyaku_copy)
         target_type = (src.type == 0 ? 1 : 0);

      string comment = BuildComment(src.key);
      int ticket = FindLocalOrderTicket(comment, src.target_symbol, target_type);
      if(ticket == 0)
      {
         OpenTargetOrder(src);
         continue;
      }

      if(!OrderSelect(ticket, SELECT_BY_TICKET))
         continue;

      double local_lot = OrderLots();
      bool volume_diff = (MathAbs(local_lot - src.target_volume) > 1e-8);
      if(volume_diff && lotto_sa_saitate)
      {
         if(CloseOrderByTicket(ticket))
            OpenTargetOrder(src);
         continue;
      }

      if(sltp_copy)
      {
         double point = MarketInfo(src.target_symbol, MODE_POINT);
         if(point <= 0.0)
            point = 0.00001;
         double local_sl = OrderStopLoss();
         double local_tp = OrderTakeProfit();
         bool need_modify = (MathAbs(local_sl - src.sl) > point || MathAbs(local_tp - src.tp) > point);
         if(need_modify)
            ModifyOrderSLTP(ticket, src.sl, src.tp);
      }
   }
}

void SyncClose(const SourcePos &items[], const int count)
{
   if(!kessai_douki)
      return;

   int total = OrdersTotal();
   for(int i = total - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES))
         continue;
      if(OrderType() != OP_BUY && OrderType() != OP_SELL)
         continue;
      if(OrderMagicNumber() != jushin_magic)
         continue;

      string comment = OrderComment();
      if(StringFind(comment, g_comment_prefix, 0) != 0)
         continue;

      string key = StringSubstr(comment, StringLen(g_comment_prefix));
      if(!SourceContainsKey(items, count, key))
      {
         int tkt = OrderTicket();
         if(!CloseOrderByTicket(tkt))
            Print("Close sync failed ticket=", tkt, " err=", GetLastError());
      }
   }
}

void CloseAllCopiedOrders()
{
   int total = OrdersTotal();
   for(int i = total - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES))
         continue;
      if(OrderType() != OP_BUY && OrderType() != OP_SELL)
         continue;
      if(OrderMagicNumber() != jushin_magic)
         continue;
      if(StringFind(OrderComment(), g_comment_prefix, 0) != 0)
         continue;

      int ticket = OrderTicket();
      if(!CloseOrderByTicket(ticket))
         Print("Songiri close failed ticket=", ticket, " err=", GetLastError());
   }
}

bool ReadSourceRisk(double &floating_profit, int &sender_login)
{
   floating_profit = 0.0;
   sender_login = 0;

   int handle = FileOpen(g_risk_file_name, FILE_READ | FILE_CSV | FILE_COMMON | FILE_ANSI, ',');
   if(handle == INVALID_HANDLE)
      return false;

   while(!FileIsEnding(handle))
   {
      string ts_s = FileReadString(handle);
      if(ts_s == "")
         break;

      string login_s = FileReadString(handle);
      string floating_s = FileReadString(handle);
      FileReadString(handle); // balance
      FileReadString(handle); // equity
      FileReadString(handle); // margin_level

      if(ts_s == "timestamp")
         continue;

      sender_login = StrToInteger(login_s);
      floating_profit = StrToDouble(floating_s);
      FileClose(handle);
      return true;
   }

   FileClose(handle);
   return false;
}

void ApplySourceSongiriGuard()
{
   if(!source_songiri_enable || source_songiri_yen <= 0.0)
      return;

   double floating_profit = 0.0;
   int sender_login = 0;
   if(!ReadSourceRisk(floating_profit, sender_login))
      return;

   double threshold = -MathAbs(source_songiri_yen);
   if(floating_profit > threshold)
      return;

   if(!IsEntryBlockedNow())
   {
      CloseAllCopiedOrders();
      datetime block_until = TimeCurrent() + MathMax(0, saikai_cooldown_min) * 60;
      SavePauseState(block_until);
      Print("Source songiri triggered. sender=", sender_login,
            " floating=", DoubleToString(floating_profit, 2),
            " threshold=", DoubleToString(threshold, 2),
            " block_until=", TimeToString(block_until, TIME_DATE | TIME_SECONDS));
   }
}

int OnInit()
{
   g_file_name = BuildFileName();
   g_risk_file_name = BuildRiskFileName();
   g_pause_gv_key = BuildPauseGVKey();
   LoadPauseState();

   int interval = (koshin_kankaku_sec < 1 ? 1 : koshin_kankaku_sec);
   EventSetTimer(interval);
   Print("Copy_Likeness_MT4_v2_00 initialized. channel=", channeru_mei);
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   EventKillTimer();
}

void OnTimer()
{
   ApplySourceSongiriGuard();

   SourcePos items[];
   int count = 0;
   if(!LoadSource(items, count))
      return;

   if(IsEntryBlockedNow())
   {
      datetime now_time = TimeCurrent();
      if(now_time - g_last_block_notice >= 30)
      {
         Print("Entry paused until ", TimeToString(g_entry_block_until, TIME_DATE | TIME_SECONDS));
         g_last_block_notice = now_time;
      }
   }
   else
   {
      SyncOpenAndModify(items, count);
   }

   SyncClose(items, count);
}
