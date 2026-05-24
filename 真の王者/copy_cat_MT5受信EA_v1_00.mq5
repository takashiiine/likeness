// copy_cat (こぴーねこ) - latest copy bridge EA
// Handoff: 1min loss-cut, CD=0, skip source lot > 0.03

#property copyright "copy_cat / こぴーねこ"
#property version   "1.00"
#property strict

#include <Trade/Trade.mqh>

enum ENUM_LOT_MODE
{
   LOT_MODE_PERCENT = 0,    // 受信ロット = 送信ロット * (ロットパーセント/100)
   LOT_MODE_MULTIPLIER = 1, // 受信ロット = 送信ロット * ロット倍率
   LOT_MODE_FIXED = 2       // 受信ロット = 固定ロット
};

input string チャンネル名 = "copy_cat_xm_xs_01";
input int    更新間隔秒 = 1;
input int    スリッページポイント = 30;
input long   受信マジック番号 = 1200;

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
input double コピー元含み損損切額 = 0.0; // 例: 5000 (通貨単位)
input int    損切後の受信停止分 = 60;   // 分単位。0で停止なし
input bool   時間損切を有効 = true;
input int    時間損切分 = 1; // 含み損のままこの時間を超えたら損切
input bool   時間損切後_同方向全決済まで受信停止 = false; // Handoff: false=損切後即再コピー
input bool   コピー元ロット上限を有効 = true;
input double コピー元ロット上限 = 0.03; // 送信側ロット。超過分は新規コピーしない

input bool   通貨ペア名変換 = true;
input string 通貨ペアマッピング = "GOLD=XAUUSDs;XAUUSD=XAUUSDs";

CTrade g_trade;
string g_file_name = "";
string g_risk_file_name = "";
string g_comment_prefix = "CC5|";
datetime g_entry_block_until = 0;
string g_pause_gv_key = "";
string g_timecut_wait_buy_gv_key = "";
string g_timecut_wait_sell_gv_key = "";
datetime g_last_block_notice = 0;
datetime g_last_timecut_wait_notice = 0;
bool g_wait_source_buy_after_timecut = false;
bool g_wait_source_sell_after_timecut = false;
string g_btn_sell = "copy_cat_btn_sell";
string g_btn_buy = "copy_cat_btn_buy";
string g_btn_all = "copy_cat_btn_all";
string g_timecut_blocked_keys[];

struct SourcePos
{
   long sender_login;
   ulong sender_ticket;
   long source_time_msc;
   string source_symbol;
   string target_symbol;
   ENUM_POSITION_TYPE type;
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
   long login = (long)AccountInfoInteger(ACCOUNT_LOGIN);
   return "CC5_PAUSE_" + チャンネル名 + "_" + (string)login;
}

string BuildTimeCutWaitBuyGVKey()
{
   long login = (long)AccountInfoInteger(ACCOUNT_LOGIN);
   return "CC5_TIMECUT_WAIT_BUY_" + チャンネル名 + "_" + (string)login;
}

string BuildTimeCutWaitSellGVKey()
{
   long login = (long)AccountInfoInteger(ACCOUNT_LOGIN);
   return "CC5_TIMECUT_WAIT_SELL_" + チャンネル名 + "_" + (string)login;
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

      int v = (int)StringToInteger(token);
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
      if(items[i].type == POSITION_TYPE_BUY)
      {
         int n1 = long_count + 1;
         ArrayResize(long_indices, n1);
         long_indices[long_count] = i;
         long_count++;
      }
      else if(items[i].type == POSITION_TYPE_SELL)
      {
         int n2 = short_count + 1;
         ArrayResize(short_indices, n2);
         short_indices[short_count] = i;
         short_count++;
      }
   }

   SortIndexByOpenOrder(items, long_indices, long_count);
   SortIndexByOpenOrder(items, short_indices, short_count);

   for(int i = 0; i < long_count; i++)
   {
      int rank = i + 1; // 1番目始まり
      if(ContainsIndex(long_skip, long_skip_count, rank))
      {
         int idx = long_indices[i];
         keep[idx] = false;
         Print("Long skip matched. rank=", rank, " key=", items[idx].key, " symbol=", items[idx].source_symbol);
      }
   }

   for(int i = 0; i < short_count; i++)
   {
      int rank = i + 1; // 1番目始まり
      if(ContainsIndex(short_skip, short_skip_count, rank))
      {
         int idx = short_indices[i];
         keep[idx] = false;
         Print("Short skip matched. rank=", rank, " key=", items[idx].key, " symbol=", items[idx].source_symbol);
      }
   }

   SourcePos filtered[];
   int filtered_count = 0;
   ArrayResize(filtered, 0);
   for(int i = 0; i < count; i++)
   {
      if(!keep[i])
         continue;

      int new_size = filtered_count + 1;
      ArrayResize(filtered, new_size);
      filtered[filtered_count] = items[i];
      filtered_count++;
   }

   ArrayResize(items, filtered_count);
   for(int i = 0; i < filtered_count; i++)
      items[i] = filtered[i];
   count = filtered_count;
}

string BuildKey(const long sender_login, const ulong sender_ticket)
{
   return (string)sender_login + "|" + (string)sender_ticket;
}

string BuildComment(const string key)
{
   return g_comment_prefix + key;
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
   datetime now_time = TimeCurrent();
   return (g_entry_block_until > now_time);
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

ENUM_POSITION_TYPE GetSourceTypeFromLocal(const ENUM_POSITION_TYPE local_type)
{
   if(!逆方向コピー)
      return local_type;
   return (local_type == POSITION_TYPE_BUY ? POSITION_TYPE_SELL : POSITION_TYPE_BUY);
}

void ActivateTimeCutWaitSide(const ENUM_POSITION_TYPE source_type)
{
   if(!時間損切後_同方向全決済まで受信停止)
      return;

   if(source_type == POSITION_TYPE_BUY)
   {
      if(g_wait_source_buy_after_timecut)
         return;
      SaveTimeCutWaitSideState(g_timecut_wait_buy_gv_key, g_wait_source_buy_after_timecut, true);
      Print("Time loss-cut wait activated for BUY. New BUY entries paused until source BUY side is flat.");
      return;
   }

   if(source_type == POSITION_TYPE_SELL)
   {
      if(g_wait_source_sell_after_timecut)
         return;
      SaveTimeCutWaitSideState(g_timecut_wait_sell_gv_key, g_wait_source_sell_after_timecut, true);
      Print("Time loss-cut wait activated for SELL. New SELL entries paused until source SELL side is flat.");
   }
}

bool IsSourceSideEntryBlocked(const ENUM_POSITION_TYPE source_type)
{
   if(!時間損切後_同方向全決済まで受信停止)
      return false;
   if(source_type == POSITION_TYPE_BUY)
      return g_wait_source_buy_after_timecut;
   if(source_type == POSITION_TYPE_SELL)
      return g_wait_source_sell_after_timecut;
   return false;
}

bool IsWaitingAnySourceSideAfterTimeCut()
{
   return (時間損切後_同方向全決済まで受信停止 &&
           (g_wait_source_buy_after_timecut || g_wait_source_sell_after_timecut));
}

int CountSourceSideOpen(const SourcePos &items[], const int count, const ENUM_POSITION_TYPE source_type)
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

   if(g_wait_source_buy_after_timecut && CountSourceSideOpen(items, count, POSITION_TYPE_BUY) == 0)
   {
      SaveTimeCutWaitSideState(g_timecut_wait_buy_gv_key, g_wait_source_buy_after_timecut, false);
      Print("Source BUY side is flat. BUY entry receive resumed.");
   }

   if(g_wait_source_sell_after_timecut && CountSourceSideOpen(items, count, POSITION_TYPE_SELL) == 0)
   {
      SaveTimeCutWaitSideState(g_timecut_wait_sell_gv_key, g_wait_source_sell_after_timecut, false);
      Print("Source SELL side is flat. SELL entry receive resumed.");
   }
}

bool IsManagedCopiedPositionByTicket(const ulong ticket)
{
   if(ticket == 0 || !PositionSelectByTicket(ticket))
      return false;

   if((long)PositionGetInteger(POSITION_MAGIC) != 受信マジック番号)
      return false;

   string comment = PositionGetString(POSITION_COMMENT);
   return (StringFind(comment, g_comment_prefix, 0) == 0);
}

void CreateControlButton(const string name, const string text, const int x, const int y, const color bg)
{
   if(ObjectFind(0, name) >= 0)
      ObjectDelete(0, name);

   if(!ObjectCreate(0, name, OBJ_BUTTON, 0, 0, 0))
      return;

   ObjectSetInteger(0, name, OBJPROP_CORNER, CORNER_LEFT_LOWER);
   ObjectSetInteger(0, name, OBJPROP_XDISTANCE, x);
   ObjectSetInteger(0, name, OBJPROP_YDISTANCE, y);
   ObjectSetInteger(0, name, OBJPROP_XSIZE, 60);
   ObjectSetInteger(0, name, OBJPROP_YSIZE, 22);
   ObjectSetInteger(0, name, OBJPROP_BGCOLOR, bg);
   ObjectSetInteger(0, name, OBJPROP_COLOR, clrWhite);
   ObjectSetInteger(0, name, OBJPROP_BORDER_COLOR, clrBlack);
   ObjectSetInteger(0, name, OBJPROP_FONTSIZE, 9);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
   ObjectSetString(0, name, OBJPROP_TEXT, text);
}

void CreateControlButtons()
{
   // bottom-left: sell / buy / all
   CreateControlButton(g_btn_sell, "sell", 8, 70, clrCrimson);
   CreateControlButton(g_btn_buy,  "buy",  72, 70, clrDodgerBlue);
   CreateControlButton(g_btn_all,  "all", 136, 70, clrOrangeRed);
}

void DeleteControlButtons()
{
   ObjectDelete(0, g_btn_sell);
   ObjectDelete(0, g_btn_buy);
   ObjectDelete(0, g_btn_all);
}

int CloseCopiedPositionsByType(const ENUM_POSITION_TYPE target_type, const bool use_type_filter)
{
   int closed = 0;
   int total = PositionsTotal();
   for(int i = total - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || !PositionSelectByTicket(ticket))
         continue;

      string comment = PositionGetString(POSITION_COMMENT);
      if(StringFind(comment, g_comment_prefix, 0) != 0)
         continue;
      if(!IsManagedCopiedPositionByTicket(ticket))
         continue;

      if(use_type_filter)
      {
         ENUM_POSITION_TYPE pos_type = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
         if(pos_type != target_type)
            continue;
      }

      if(g_trade.PositionClose(ticket))
         closed++;
      else
         Print("Manual close failed ticket=", ticket, " retcode=", g_trade.ResultRetcode(), " ", g_trade.ResultRetcodeDescription());
   }
   return closed;
}

void CloseAllCopiedPositions()
{
   int total = PositionsTotal();
   for(int i = total - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || !PositionSelectByTicket(ticket))
         continue;

      string comment = PositionGetString(POSITION_COMMENT);
      if(StringFind(comment, g_comment_prefix, 0) != 0)
         continue;
      if(!IsManagedCopiedPositionByTicket(ticket))
         continue;

      if(!g_trade.PositionClose(ticket))
         Print("Risk close failed ticket=", ticket, " retcode=", g_trade.ResultRetcode(), " ", g_trade.ResultRetcodeDescription());
   }
}

bool ReadSourceRisk(double &floating_profit, long &sender_login)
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

      sender_login = (long)StringToInteger(login_s);
      floating_profit = StringToDouble(floating_s);
      FileClose(handle);
      return true;
   }

   FileClose(handle);
   return false;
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
   int total = PositionsTotal();
   for(int i = total - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || !PositionSelectByTicket(ticket))
         continue;
      if(!IsManagedCopiedPositionByTicket(ticket))
         continue;

      string comment = PositionGetString(POSITION_COMMENT);
      string key = ExtractKeyFromComment(comment);
      if(key == "")
         continue;
      if(IsTimeCutBlockedKey(key))
         continue;

      datetime open_time = (datetime)PositionGetInteger(POSITION_TIME);
      int held_sec = (int)(now_time - open_time);
      if(held_sec < hold_sec_limit)
         continue;

      double profit = PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);
      if(profit >= 0.0)
         continue;

      if(g_trade.PositionClose(ticket))
      {
         AddTimeCutBlockedKey(key);
         ENUM_POSITION_TYPE source_type = GetSourceTypeFromLocal((ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE));
         ActivateTimeCutWaitSide(source_type);
         Print("Time loss-cut closed key=", key, " ticket=", ticket,
               " held_sec=", held_sec, " profit=", DoubleToString(profit, 2));
      }
      else
      {
         Print("Time loss-cut close failed ticket=", ticket, " retcode=", g_trade.ResultRetcode(), " ", g_trade.ResultRetcodeDescription());
      }
   }
}

void ApplySourceLossGuard()
{
   if(!含み損損切を有効 || コピー元含み損損切額 <= 0.0)
      return;

   double floating_profit = 0.0;
   long sender_login = 0;
   if(!ReadSourceRisk(floating_profit, sender_login))
      return;

   double threshold = -MathAbs(コピー元含み損損切額);
   if(floating_profit > threshold)
      return;

   datetime now_time = TimeCurrent();
   bool already_blocked = IsEntryBlockedNow();
   if(!already_blocked)
   {
      CloseAllCopiedPositions();
      datetime block_until = now_time + (datetime)(MathMax(0, 損切後の受信停止分) * 60);
      SavePauseState(block_until);
      Print("Source floating loss guard triggered. sender=", sender_login,
            " floating=", DoubleToString(floating_profit, 2),
            " threshold=", DoubleToString(threshold, 2),
            " block_until=", TimeToString(block_until, TIME_DATE | TIME_SECONDS));
   }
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
   double min_lot = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MIN);
   double max_lot = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MAX);
   double step = SymbolInfoDouble(symbol, SYMBOL_VOLUME_STEP);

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

bool OpenTargetPosition(const SourcePos &src)
{
   if(!SymbolSelect(src.target_symbol, true))
   {
      Print("Failed to select symbol: ", src.target_symbol);
      return false;
   }

   ENUM_POSITION_TYPE open_type = src.type;
   if(逆方向コピー)
      open_type = (src.type == POSITION_TYPE_BUY ? POSITION_TYPE_SELL : POSITION_TYPE_BUY);

   string comment = BuildComment(src.key);
   double sl = (SLTPをコピー ? src.sl : 0.0);
   double tp = (SLTPをコピー ? src.tp : 0.0);
   bool ok = false;

   if(open_type == POSITION_TYPE_BUY)
      ok = g_trade.Buy(src.target_volume, src.target_symbol, 0.0, sl, tp, comment);
   else
      ok = g_trade.Sell(src.target_volume, src.target_symbol, 0.0, sl, tp, comment);

   if(!ok)
   {
      Print("Open failed key=", src.key, " symbol=", src.target_symbol, " retcode=", g_trade.ResultRetcode(), " ", g_trade.ResultRetcodeDescription());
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

int FindLocalPositionIndex(const string comment, const string symbol, const ENUM_POSITION_TYPE type, ulong &ticket_out)
{
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || !PositionSelectByTicket(ticket))
         continue;

      string pos_comment = PositionGetString(POSITION_COMMENT);
      if(pos_comment != comment)
         continue;

      string pos_symbol = PositionGetString(POSITION_SYMBOL);
      if(pos_symbol != symbol)
         continue;

      ENUM_POSITION_TYPE pos_type = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
      if(pos_type != type)
         continue;

      if((long)PositionGetInteger(POSITION_MAGIC) != 受信マジック番号)
         continue;

      ticket_out = ticket;
      return i;
   }

   ticket_out = 0;
   return -1;
}

bool LoadSource(SourcePos &items[], int &count)
{
   count = 0;
   ArrayResize(items, 0);

   int handle = FileOpen(g_file_name, FILE_READ | FILE_CSV | FILE_COMMON | FILE_ANSI, ',');
   if(handle == INVALID_HANDLE)
   {
      int err = GetLastError();
      if(err != 5004) // file not found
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
      FileReadString(handle); // price_open (reserved)
      string sl_s = FileReadString(handle);
      string tp_s = FileReadString(handle);
      string time_msc_s = FileReadString(handle);
      FileReadString(handle); // magic (reserved)

      if(sender_login_s == "sender_login")
         continue;

      if(sender_login_s == "" || sender_ticket_s == "" || symbol == "")
         continue;

      SourcePos p;
      p.sender_login = (long)StringToInteger(sender_login_s);
      p.sender_ticket = (ulong)StringToInteger(sender_ticket_s);
      p.source_time_msc = (long)StringToInteger(time_msc_s);
      p.source_symbol = symbol;
      p.target_symbol = MapSymbol(symbol);
      p.type = (ENUM_POSITION_TYPE)StringToInteger(type_s);
      p.source_volume = StringToDouble(volume_s);
      p.sl = StringToDouble(sl_s);
      p.tp = StringToDouble(tp_s);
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

      if(p.type != POSITION_TYPE_BUY && p.type != POSITION_TYPE_SELL)
         continue;

      int new_size = count + 1;
      ArrayResize(items, new_size);
      items[count] = p;
      count++;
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

      ENUM_POSITION_TYPE target_type = src.type;
      if(逆方向コピー)
         target_type = (src.type == POSITION_TYPE_BUY ? POSITION_TYPE_SELL : POSITION_TYPE_BUY);

      string comment = BuildComment(src.key);
      ulong local_ticket = 0;
      FindLocalPositionIndex(comment, src.target_symbol, target_type, local_ticket);

      if(IsSourceSideEntryBlocked(src.type) && local_ticket == 0)
         continue;

      if(local_ticket == 0)
      {
         OpenTargetPosition(src);
         continue;
      }

      if(!PositionSelectByTicket(local_ticket))
         continue;

      double local_volume = PositionGetDouble(POSITION_VOLUME);
      double local_sl = PositionGetDouble(POSITION_SL);
      double local_tp = PositionGetDouble(POSITION_TP);
      double point = SymbolInfoDouble(src.target_symbol, SYMBOL_POINT);
      if(point <= 0.0)
         point = 0.00001;

      bool volume_diff = (MathAbs(local_volume - src.target_volume) > 1e-8);
      if(volume_diff && ロット差で再建て)
      {
         if(g_trade.PositionClose(local_ticket))
            OpenTargetPosition(src);
         continue;
      }

      if(SLTPをコピー)
      {
         bool need_modify = (MathAbs(local_sl - src.sl) > point || MathAbs(local_tp - src.tp) > point);
         if(need_modify)
            g_trade.PositionModify(local_ticket, src.sl, src.tp);
      }
   }
}

void SyncClose(const SourcePos &items[], const int count)
{
   if(!決済同期)
      return;

   int total = PositionsTotal();
   for(int i = total - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || !PositionSelectByTicket(ticket))
         continue;

      string comment = PositionGetString(POSITION_COMMENT);
      if(StringFind(comment, g_comment_prefix, 0) != 0)
         continue;
      if(!IsManagedCopiedPositionByTicket(ticket))
         continue;

      string key = StringSubstr(comment, StringLen(g_comment_prefix));
      if(!SourceContainsKey(items, count, key))
      {
         if(!g_trade.PositionClose(ticket))
            Print("Close sync failed ticket=", ticket, " retcode=", g_trade.ResultRetcode(), " ", g_trade.ResultRetcodeDescription());
      }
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

   g_trade.SetExpertMagicNumber((ulong)受信マジック番号);
   g_trade.SetDeviationInPoints(スリッページポイント);
   CreateControlButtons();
   EventSetTimer(interval);
   Print("copy_cat MT5 receiver (こぴーねこ) initialized. Channel=", チャンネル名);
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   EventKillTimer();
   DeleteControlButtons();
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

   if(IsWaitingAnySourceSideAfterTimeCut())
   {
      datetime now_time = TimeCurrent();
      if(now_time - g_last_timecut_wait_notice >= 30)
      {
         Print("Side wait active. wait_buy=", g_wait_source_buy_after_timecut,
               " wait_sell=", g_wait_source_sell_after_timecut,
               " source_buy_open=", CountSourceSideOpen(items, count, POSITION_TYPE_BUY),
               " source_sell_open=", CountSourceSideOpen(items, count, POSITION_TYPE_SELL));
         g_last_timecut_wait_notice = now_time;
      }
   }

   SyncClose(items, count);
}

void OnChartEvent(const int id, const long &lparam, const double &dparam, const string &sparam)
{
   if(id != CHARTEVENT_OBJECT_CLICK)
      return;

   if(sparam == g_btn_sell)
   {
      int n = CloseCopiedPositionsByType(POSITION_TYPE_SELL, true);
      Print("Manual button sell pressed. closed=", n);
      return;
   }

   if(sparam == g_btn_buy)
   {
      int n = CloseCopiedPositionsByType(POSITION_TYPE_BUY, true);
      Print("Manual button buy pressed. closed=", n);
      return;
   }

   if(sparam == g_btn_all)
   {
      int n = CloseCopiedPositionsByType(POSITION_TYPE_BUY, false);
      Print("Manual button all pressed. closed=", n, ". EA will stop itself.");
      // MT5の仕様上、端末全体のAlgo TradingボタンはEAから直接OFFできないため、
      // 当EA自体を停止して以降の自動売買を止める。
      ExpertRemove();
      return;
   }
}
