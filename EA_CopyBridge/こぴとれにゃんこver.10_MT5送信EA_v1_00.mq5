#property copyright "Custom"
#property version   "1.00"
#property strict

input string チャンネル名 = "likeness_mt5";
input int    更新間隔秒 = 1;
input long   送信マジック番号 = 0;   // 0 = 全マジック番号
input bool   手動注文を含む = true;   // true でマジック0を含む

string g_file_name = "";

string BuildFileName()
{
   return "LikenessMT5_" + チャンネル名 + ".csv";
}

bool ShouldExportPosition()
{
   long magic = (long)PositionGetInteger(POSITION_MAGIC);
   if(送信マジック番号 > 0 && magic != 送信マジック番号)
      return false;

   if(!手動注文を含む && magic == 0)
      return false;

   ENUM_POSITION_TYPE type = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
   if(type != POSITION_TYPE_BUY && type != POSITION_TYPE_SELL)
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
      if(ticket == 0 || !PositionSelectByTicket(ticket))
         continue;

      if(!ShouldExportPosition())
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

int OnInit()
{
   g_file_name = BuildFileName();
   int interval = (更新間隔秒 < 1 ? 1 : 更新間隔秒);

   EventSetTimer(interval);
   WriteSnapshot();
   Print("Original_Likeness_MT5 initialized. Channel=", チャンネル名);
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   EventKillTimer();
}

void OnTimer()
{
   WriteSnapshot();
}
