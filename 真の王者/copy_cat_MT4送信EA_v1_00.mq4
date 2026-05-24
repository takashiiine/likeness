// copy_cat (こぴーねこ) - latest copy bridge EA
// Handoff: 1min loss-cut, CD=0, skip source lot > 0.03

#property copyright "copy_cat / こぴーねこ"
#property version   "1.00"
#property strict

input string チャンネル名 = "copy_cat_xm_xs_01";
input int    更新間隔秒 = 1;
input int    送信マジック番号 = 0; // 0 = 全マジック番号
input bool   手動注文を含む = true; // true でマジック0を含む
input bool   時間帯スキップを有効 = false;
input string スキップ時間帯 = "03:00-03:29;07:30-08:59"; // 例: 03:00-03:29;12:30-12:59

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

   int h = StrToInteger(Trim(parts[0]));
   int m = StrToInteger(Trim(parts[1]));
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

   int minute_of_day = TimeHour(t) * 60 + TimeMinute(t);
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
         // 日跨ぎ (例: 23:30-01:00)
         if(minute_of_day >= st || minute_of_day <= ed)
            return true;
      }
   }

   return false;
}

bool ShouldExportOrder()
{
   int type = OrderType();
   if(type != OP_BUY && type != OP_SELL)
      return false;

   int magic = OrderMagicNumber();
   if(送信マジック番号 > 0 && magic != 送信マジック番号)
      return false;

   if(!手動注文を含む && magic == 0)
      return false;

   if(IsInSkipWindow(OrderOpenTime()))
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

   int total = OrdersTotal();
   int login = AccountNumber();
   for(int i = 0; i < total; i++)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES))
         continue;

      if(!ShouldExportOrder())
         continue;

      int type = OrderType();
      int mt5_type = (type == OP_BUY ? 0 : 1); // POSITION_TYPE_BUY=0 / SELL=1
      double lots = OrderLots();
      double open_price = OrderOpenPrice();
      double sl = OrderStopLoss();
      double tp = OrderTakeProfit();
      datetime open_time = OrderOpenTime();
      long time_msc = (long)open_time * 1000;
      int magic = OrderMagicNumber();
      string symbol = OrderSymbol();
      int digits = (int)MarketInfo(symbol, MODE_DIGITS);

      FileWrite(handle,
                login,
                OrderTicket(),
                symbol,
                mt5_type,
                DoubleToString(lots, 8),
                DoubleToString(open_price, digits),
                DoubleToString(sl, digits),
                DoubleToString(tp, digits),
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

   int login = AccountNumber();
   double floating = AccountProfit();
   double balance = AccountBalance();
   double equity = AccountEquity();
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
   Print("copy_cat MT4 sender (こぴーねこ) initialized. Channel=", チャンネル名);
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
