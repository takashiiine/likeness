// copy_cat (こぴーねこ) - latest copy bridge EA
// Handoff: 1min loss-cut, CD=0, skip source lot > 0.03

#property copyright "copy_cat / こぴーねこ"
#property version   "1.00"
#property strict

enum ENUM_LOT_MODE
{
   LOT_MODE_PERCENT = 0,    // 受信ロット = 送信ロット * (ロットパーセント/100)
   LOT_MODE_MULTIPLIER = 1, // 受信ロット = 送信ロット * ロット倍率
   LOT_MODE_FIXED = 2       // 受信ロット = 固定ロット
};

input string チャンネル名 = "copy_cat_xm_xs_01";
input int    更新間隔秒 = 1;
input int    スリッページポイント = 30;
input int    受信マジック番号 = 1200;

input ENUM_LOT_MODE ロットモード = LOT_MODE_MULTIPLIER;
input double ロットパーセント = 100.0;
input double ロット倍率 = 1.0;
input double 固定ロット = 0.01;

input bool   逆方向コピー = false;
input bool   SLTPをコピー = false;
input bool   決済同期 = true;
input bool   ロット差で再建て = false;
input string ロングスキップ番号 = ""; // 例: 3,5
input string ショートスキップ番号 = ""; // 例: 2,4
input bool   含み損損切を有効 = false;
input double コピー元含み損損切額 = 0.0; // 例: 5000
input int    損切後の受信停止分 = 60;   // 0で停止なし
input bool   時間損切を有効 = true;
input int    時間損切分 = 1;
input bool   時間損切後_同方向全決済まで受信停止 = false;
input bool   コピー元ロット上限を有効 = true;
input double コピー元ロット上限 = 0.03;

input bool   通貨ペア名変換 = true;
input string 通貨ペアマッピング = "GOLD=XAUUSDs;XAUUSD=XAUUSDs";

string g_file_name = "";
string g_risk_file_name = "";
string g_comment_prefix = "CC4|";
datetime g_entry_block_until = 0;
string g_pause_gv_key = "";
datetime g_last_block_notice = 0;
datetime g_last_timecut_wait_notice = 0;
bool g_wait_source_buy_after_timecut = false;
bool g_wait_source_sell_after_timecut = false;
string g_timecut_wait_buy_gv_key = "";
string g_timecut_wait_sell_gv_key = "";
string g_timecut_blocked_keys[];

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
   return "LikenessMT5_" + チャンネル名 + ".csv";
}

string BuildRiskFileName()
{
   return "LikenessMT5_" + チャンネル名 + "_risk.csv";
}

string BuildPauseGVKey()
{
   return "CC4_PAUSE_" + チャンネル名 + "_" + IntegerToString(AccountNumber());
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

      int new_size = count + 1;
      ArrayResize(values, new_size);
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
   int long_skip_count = ParseSkipList(ロングスキップ番号, long_skip);
   int short_skip_count = ParseSkipList(ショートスキップ番号, short_skip);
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
      {
         int idx = long_indices[i];
         keep[idx] = false;
         Print("Long skip matched. rank=", rank, " key=", items[idx].key);
      }
   }

   for(int i = 0; i < short_count; i++)
   {
      int rank = i + 1;
      if(ContainsIndex(short_skip, short_skip_count, rank))
      {
         int idx = short_indices[i];
         keep[idx] = false;
         Print("Short skip matched. rank=", rank, " key=", items[idx].key);
      }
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

string BuildTimeCutWaitBuyGVKey()
{
   return "CC4_TIMECUT_WAIT_BUY_" + チャンネル名 + "_" + IntegerToString(AccountNumber());
}

string BuildTimeCutWaitSellGVKey()
{
   return "CC4_TIMECUT_WAIT_SELL_" + チャンネル名 + "_" + IntegerToString(AccountNumber());
}

string ExtractKeyFromComment(const string comment)
{
   if(StringFind(comment, g_comment_prefix, 0) != 0)
      return "";
   return StringSubstr(comment, StringLen(g_comment_prefix));
}

bool IsTimeCutBlockedKey(const string key)
{
   if(key == "")
      return false;
   int n = ArraySize(g_timecut_blocked_keys);
   for(int i = 0; i < n; i++)
   {
      if(g_timecut_blocked_keys[i] == key)
         return true;
   }
   return false;
}

void AddTimeCutBlockedKey(const string key)
{
   if(key == "" || IsTimeCutBlockedKey(key))
      return;
   int n = ArraySize(g_timecut_blocked_keys);
   ArrayResize(g_timecut_blocked_keys, n + 1);
   g_timecut_blocked_keys[n] = key;
}

void LoadTimeCutWaitSideState(const string gv_key, bool &flag)
{
   flag = false;
   if(gv_key == "")
      return;
   if(!GlobalVariableCheck(gv_key))
      return;
   flag = (GlobalVariableGet(gv_key) > 0.0);
}

void SaveTimeCutWaitSideState(const string gv_key, bool &flag, const bool waiting)
{
   flag = waiting;
   if(gv_key == "")
      return;
   if(waiting)
      GlobalVariableSet(gv_key, 1.0);
   else
      GlobalVariableDel(gv_key);
}

void LoadTimeCutWaitState()
{
   LoadTimeCutWaitSideState(g_timecut_wait_buy_gv_key, g_wait_source_buy_after_timecut);
   LoadTimeCutWaitSideState(g_timecut_wait_sell_gv_key, g_wait_source_sell_after_timecut);
}

int GetSourceTypeFromLocal(const int local_type)
{
   if(!逆方向コピー)
      return local_type;
   return (local_type == 0 ? 1 : 0);
}

void ActivateTimeCutWaitSide(const int source_type)
{
   if(!時間損切後_同方向全決済まで受信停止)
      return;

   if(source_type == 0)
   {
      if(g_wait_source_buy_after_timecut)
         return;
      SaveTimeCutWaitSideState(g_timecut_wait_buy_gv_key, g_wait_source_buy_after_timecut, true);
      Print("Time loss-cut wait activated for BUY. New BUY entries paused until source BUY side is flat.");
      return;
   }

   if(source_type == 1)
   {
      if(g_wait_source_sell_after_timecut)
         return;
      SaveTimeCutWaitSideState(g_timecut_wait_sell_gv_key, g_wait_source_sell_after_timecut, true);
      Print("Time loss-cut wait activated for SELL. New SELL entries paused until source SELL side is flat.");
   }
}

bool IsSourceSideEntryBlocked(const int source_type)
{
   if(!時間損切後_同方向全決済まで受信停止)
      return false;
   if(source_type == 0)
      return g_wait_source_buy_after_timecut;
   if(source_type == 1)
      return g_wait_source_sell_after_timecut;
   return false;
}

int CountSourceSideOpen(const SourcePos &items[], const int count, const int source_type)
{
   int open_count = 0;
   for(int i = 0; i < count; i++)
   {
      if(items[i].type == source_type)
         open_count++;
   }
   return open_count;
}

void UpdateTimeCutWaitState(const SourcePos &items[], const int count)
{
   if(!時間損切後_同方向全決済まで受信停止)
      return;

   if(g_wait_source_buy_after_timecut && CountSourceSideOpen(items, count, 0) == 0)
   {
      SaveTimeCutWaitSideState(g_timecut_wait_buy_gv_key, g_wait_source_buy_after_timecut, false);
      Print("Source BUY side is flat. BUY entry receive resumed.");
   }

   if(g_wait_source_sell_after_timecut && CountSourceSideOpen(items, count, 1) == 0)
   {
      SaveTimeCutWaitSideState(g_timecut_wait_sell_gv_key, g_wait_source_sell_after_timecut, false);
      Print("Source SELL side is flat. SELL entry receive resumed.");
   }
}

bool IsManagedCopiedOrder(const int ticket)
{
   if(ticket <= 0 || !OrderSelect(ticket, SELECT_BY_TICKET))
      return false;
   if(OrderType() != OP_BUY && OrderType() != OP_SELL)
      return false;
   if(OrderMagicNumber() != 受信マジック番号)
      return false;
   return (StringFind(OrderComment(), g_comment_prefix, 0) == 0);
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
   if(!通貨ペア名変換)
      return source_symbol;

   string pairs[];
   int count = StringSplit(通貨ペアマッピング, ';', pairs);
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
   switch(ロットモード)
   {
      case LOT_MODE_PERCENT:
         raw = src.source_volume * (ロットパーセント / 100.0);
         break;
      case LOT_MODE_MULTIPLIER:
         raw = src.source_volume * ロット倍率;
         break;
      case LOT_MODE_FIXED:
         raw = 固定ロット;
         break;
   }
   return NormalizeVolume(src.target_symbol, raw);
}

bool OpenTargetOrder(const SourcePos &src)
{
   int open_type = src.type;
   if(逆方向コピー)
      open_type = (src.type == 0 ? 1 : 0);

   RefreshRates();
   double price = (open_type == 0 ? MarketInfo(src.target_symbol, MODE_ASK) : MarketInfo(src.target_symbol, MODE_BID));
   if(price <= 0.0)
   {
      Print("Invalid price for symbol: ", src.target_symbol);
      return false;
   }

   int digits = (int)MarketInfo(src.target_symbol, MODE_DIGITS);
   double sl = (SLTPをコピー ? NormalizeDouble(src.sl, digits) : 0.0);
   double tp = (SLTPをコピー ? NormalizeDouble(src.tp, digits) : 0.0);
   string comment = BuildComment(src.key);

   int ticket = OrderSend(src.target_symbol,
                          (open_type == 0 ? OP_BUY : OP_SELL),
                          src.target_volume,
                          NormalizeDouble(price, digits),
                          スリッページポイント,
                          sl,
                          tp,
                          comment,
                          受信マジック番号,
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
      if(OrderMagicNumber() != 受信マジック番号)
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
   return OrderClose(ticket, OrderLots(), close_price, スリッページポイント, clrNONE);
}

void PruneTimeCutBlockedKeys(const SourcePos &items[], const int count)
{
   int n = ArraySize(g_timecut_blocked_keys);
   if(n <= 0)
      return;

   string kept[];
   int kept_count = 0;
   for(int i = 0; i < n; i++)
   {
      string key = g_timecut_blocked_keys[i];
      if(SourceContainsKey(items, count, key))
      {
         ArrayResize(kept, kept_count + 1);
         kept[kept_count] = key;
         kept_count++;
      }
   }

   ArrayResize(g_timecut_blocked_keys, kept_count);
   for(int i = 0; i < kept_count; i++)
      g_timecut_blocked_keys[i] = kept[i];
}

void ApplyTimeLossCut()
{
   if(!時間損切を有効 || 時間損切分 <= 0)
      return;

   datetime now_time = TimeCurrent();
   int hold_sec_limit = 時間損切分 * 60;
   int total = OrdersTotal();
   for(int i = total - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES))
         continue;
      int ticket = OrderTicket();
      if(!IsManagedCopiedOrder(ticket))
         continue;

      string key = ExtractKeyFromComment(OrderComment());
      if(key == "" || IsTimeCutBlockedKey(key))
         continue;

      int held_sec = (int)(now_time - OrderOpenTime());
      if(held_sec < hold_sec_limit)
         continue;

      double profit = OrderProfit() + OrderSwap() + OrderCommission();
      if(profit >= 0.0)
         continue;

      if(CloseOrderByTicket(ticket))
      {
         AddTimeCutBlockedKey(key);
         int source_type = GetSourceTypeFromLocal((OrderType() == OP_BUY ? 0 : 1));
         ActivateTimeCutWaitSide(source_type);
         Print("Time loss-cut closed key=", key, " ticket=", ticket,
               " held_sec=", held_sec, " profit=", DoubleToString(profit, 2));
      }
      else
      {
         Print("Time loss-cut close failed ticket=", ticket, " err=", GetLastError());
      }
   }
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

      if(コピー元ロット上限を有効 && コピー元ロット上限 > 0.0 && p.source_volume > コピー元ロット上限 + 1e-8)
      {
         Print("Skipping key=", p.key, " source lot=", DoubleToString(p.source_volume, 2),
               " exceeds max=", DoubleToString(コピー元ロット上限, 2));
         continue;
      }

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
      if(IsTimeCutBlockedKey(src.key))
         continue;

      int target_type = src.type;
      if(逆方向コピー)
         target_type = (src.type == 0 ? 1 : 0);

      string comment = BuildComment(src.key);
      int ticket = FindLocalOrderTicket(comment, src.target_symbol, target_type);

      if(IsSourceSideEntryBlocked(src.type) && ticket == 0)
         continue;

      if(ticket == 0)
      {
         OpenTargetOrder(src);
         continue;
      }

      if(!OrderSelect(ticket, SELECT_BY_TICKET))
         continue;

      double local_lot = OrderLots();
      bool volume_diff = (MathAbs(local_lot - src.target_volume) > 1e-8);
      if(volume_diff && ロット差で再建て)
      {
         if(CloseOrderByTicket(ticket))
            OpenTargetOrder(src);
         continue;
      }

      if(SLTPをコピー)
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
   if(!決済同期)
      return;

   int total = OrdersTotal();
   for(int i = total - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES))
         continue;
      if(OrderType() != OP_BUY && OrderType() != OP_SELL)
         continue;
      if(OrderMagicNumber() != 受信マジック番号)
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
      if(OrderMagicNumber() != 受信マジック番号)
         continue;
      if(StringFind(OrderComment(), g_comment_prefix, 0) != 0)
         continue;

      int ticket = OrderTicket();
      if(!CloseOrderByTicket(ticket))
         Print("Risk close failed ticket=", ticket, " err=", GetLastError());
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

void ApplySourceLossGuard()
{
   if(!含み損損切を有効 || コピー元含み損損切額 <= 0.0)
      return;

   double floating_profit = 0.0;
   int sender_login = 0;
   if(!ReadSourceRisk(floating_profit, sender_login))
      return;

   double threshold = -MathAbs(コピー元含み損損切額);
   if(floating_profit > threshold)
      return;

   if(!IsEntryBlockedNow())
   {
      CloseAllCopiedOrders();
      datetime block_until = TimeCurrent() + MathMax(0, 損切後の受信停止分) * 60;
      SavePauseState(block_until);
      Print("Source floating loss guard triggered. sender=", sender_login,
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
   g_timecut_wait_buy_gv_key = BuildTimeCutWaitBuyGVKey();
   g_timecut_wait_sell_gv_key = BuildTimeCutWaitSellGVKey();
   LoadPauseState();
   LoadTimeCutWaitState();

   int interval = (更新間隔秒 < 1 ? 1 : 更新間隔秒);
   EventSetTimer(interval);
   Print("copy_cat MT4 receiver (こぴーねこ) initialized. Channel=", チャンネル名);
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   EventKillTimer();
}

void OnTimer()
{
   SourcePos items[];
   int count = 0;
   if(!LoadSource(items, count))
      return;

   PruneTimeCutBlockedKeys(items, count);
   UpdateTimeCutWaitState(items, count);
   ApplySourceLossGuard();
   ApplyTimeLossCut();

   if(IsEntryBlockedNow())
   {
      datetime now_time = TimeCurrent();
      if(now_time - g_last_block_notice >= 30)
      {
         Print("Entry receive paused until ", TimeToString(g_entry_block_until, TIME_DATE | TIME_SECONDS));
         g_last_block_notice = now_time;
      }
   }
   else
   {
      SyncOpenAndModify(items, count);
   }

   SyncClose(items, count);
}
