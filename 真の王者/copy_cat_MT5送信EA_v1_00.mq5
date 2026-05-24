// copy_cat (こぴーねこ) - latest copy bridge EA
// Handoff: 1min loss-cut, CD=0, skip source lot > 0.03

#property copyright "copy_cat / こぴーねこ"
#property version   "1.00"
#property strict

input string チャンネル名 = "copy_cat_xm_xs_01";
input int    更新間隔秒 = 1;
input long   送信マジック番号 = 0;   // 0 = 全マジック番号
input bool   手動注文を含む = true;   // true でマジック0を含む
input bool   時間帯スキップを有効 = false;
input string スキップ時間帯 = "22:00-22:59"; // 例: 22:00-22:59;03:00-03:29

string g_file_name = "";
string g_risk_file_name = "";
int g_start_minutes[];
int g_end_minutes[];
int g_window_count = 0;

string BuildFileName()
{
   return "LikenessMT5_" + チャンネル名 + ".csv";
}

string BuildRiskFileName()
{
   return "LikenessMT5_" + チャンネル名 + "_risk.csv";
}

string Trim(const string src)
{
   string s = src;
   StringTrimLeft(s);
   StringTrimRight(s);
   return s;
}

bool ParseHm(const string hm, int &minutes_out)
{
   string parts[];
   int n = StringSplit(hm, ':', parts);
   if(n != 2)
      return false;

   int h = (int)StringToInteger(Trim(parts[0]));
   int m = (int)StringToInteger(Trim(parts[1]));
   if(h < 0 || h > 23 || m < 0 || m > 59)
      return false;

   minutes_out = h * 60 + m;
   return true;
}

void ParseSkipWindows()
{
   g_window_count = 0;
   ArrayResize(g_start_minutes, 0);
   ArrayResize(g_end_minutes, 0);

   if(!時間帯スキップを有効)
      return;

   string src = Trim(スキップ時間帯);
   if(src == "")
      return;

   string windows[];
   int total = StringSplit(src, ';', windows);
   for(int i = 0; i < total; i++)
   {
      string w = Trim(windows[i]);
      if(w == "")
         continue;

      string lr[];
      int k = StringSplit(w, '-', lr);
      if(k != 2)
         continue;

      int st = -1, ed = -1;
      if(!ParseHm(Trim(lr[0]), st) || !ParseHm(Trim(lr[1]), ed))
         continue;

      int new_size = g_window_count + 1;
      ArrayResize(g_start_minutes, new_size);
      ArrayResize(g_end_minutes, new_size);
      g_start_minutes[g_window_count] = st;
      g_end_minutes[g_window_count] = ed;
      g_window_count++;
   }

   Print("Skip windows parsed: ", g_window_count, " -> ", スキップ時間帯);
}

bool IsInSkipWindow(const datetime t)
{
   if(!時間帯スキップを有効 || g_window_count <= 0)
      return false;

   MqlDateTime dt;
   TimeToStruct(t, dt);
   int minute_of_day = dt.hour * 60 + dt.min;
   for(int i = 0; i < g_window_count; i++)
   {
      int st = g_start_minutes[i];
      int ed = g_end_minutes[i];

      if(st <= ed)
      {
         if(minute_of_day >= st && minute_of_day <= ed)
            return true;
      }
      else
      {
         if(minute_of_day >= st || minute_of_day <= ed)
            return true;
      }
   }

   return false;
}

bool ShouldExportPosition(const ulong ticket)
{
   if(ticket == 0 || !PositionSelectByTicket(ticket))
      return false;

   long magic = (long)PositionGetInteger(POSITION_MAGIC);
   if(送信マジック番号 > 0 && magic != 送信マジック番号)
      return false;

   if(!手動注文を含む && magic == 0)
      return false;

   ENUM_POSITION_TYPE type = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
   if(type != POSITION_TYPE_BUY && type != POSITION_TYPE_SELL)
      return false;

   datetime open_time = (datetime)PositionGetInteger(POSITION_TIME);
   if(IsInSkipWindow(open_time))
      return false;

   return true;
}

bool WriteSnapshot()
{
   string tmp_file = g_file_name + ".tmp";
   int handle = FileOpen(tmp_file, FILE_WRITE | FILE_CSV | FILE_COMMON | FILE_ANSI, ',');
   if(handle == INVALID_HANDLE)
   {
      Print("Failed to open snapshot file: ", tmp_file, " err=", GetLastError());
      return false;
   }

   FileWrite(handle,
             "sender_login",
             "sender_ticket",
             "symbol",
             "type",
             "volume",
             "price_open",
             "sl",
             "tp",
             "time_msc",
             "magic");

   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
   {
      ulong ticket = PositionGetTicket(i);
      if(!ShouldExportPosition(ticket))
         continue;

      long login = (long)AccountInfoInteger(ACCOUNT_LOGIN);
      string symbol = PositionGetString(POSITION_SYMBOL);
      long type = (long)PositionGetInteger(POSITION_TYPE);
      double volume = PositionGetDouble(POSITION_VOLUME);
      double price_open = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl = PositionGetDouble(POSITION_SL);
      double tp = PositionGetDouble(POSITION_TP);
      long time_msc = (long)PositionGetInteger(POSITION_TIME_MSC);
      long magic = (long)PositionGetInteger(POSITION_MAGIC);

      FileWrite(handle,
                login,
                (long)ticket,
                symbol,
                type,
                DoubleToString(volume, 8),
                DoubleToString(price_open, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)),
                DoubleToString(sl, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)),
                DoubleToString(tp, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)),
                time_msc,
                magic);
   }

   FileFlush(handle);
   FileClose(handle);

   FileDelete(g_file_name, FILE_COMMON);
   if(!FileMove(tmp_file, FILE_COMMON, g_file_name, FILE_COMMON))
   {
      Print("Failed to move snapshot file into place. err=", GetLastError());
      return false;
   }

   return true;
}

bool WriteRiskSnapshot()
{
   int handle = FileOpen(g_risk_file_name, FILE_WRITE | FILE_CSV | FILE_COMMON | FILE_ANSI, ',');
   if(handle == INVALID_HANDLE)
   {
      Print("Failed to open risk file: ", g_risk_file_name, " err=", GetLastError());
      return false;
   }

   long login = (long)AccountInfoInteger(ACCOUNT_LOGIN);
   double floating = 0.0;
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || !PositionSelectByTicket(ticket))
         continue;
      floating += PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);
   }

   double balance = AccountInfoDouble(ACCOUNT_BALANCE);
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   double margin_level = AccountInfoDouble(ACCOUNT_MARGIN_LEVEL);
   if(!MathIsValidNumber(margin_level) || margin_level <= 0.0)
      margin_level = -1.0;

   FileWrite(handle, "timestamp", "sender_login", "floating_profit", "balance", "equity", "margin_level");
   FileWrite(handle,
             (string)TimeCurrent(),
             login,
             DoubleToString(floating, 2),
             DoubleToString(balance, 2),
             DoubleToString(equity, 2),
             DoubleToString(margin_level, 2));
   FileFlush(handle);
   FileClose(handle);
   return true;
}

int OnInit()
{
   g_file_name = BuildFileName();
   g_risk_file_name = BuildRiskFileName();
   ParseSkipWindows();
   int interval = (更新間隔秒 < 1 ? 1 : 更新間隔秒);

   EventSetTimer(interval);
   WriteSnapshot();
   WriteRiskSnapshot();
   Print("copy_cat MT5 sender (こぴーねこ) initialized. Channel=", チャンネル名);
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   EventKillTimer();
}

void OnTimer()
{
   WriteSnapshot();
   WriteRiskSnapshot();
}
