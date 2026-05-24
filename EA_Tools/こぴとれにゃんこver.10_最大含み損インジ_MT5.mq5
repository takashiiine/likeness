#property copyright "Custom"
#property version   "1.00"
#property strict
#property indicator_chart_window
#property indicator_plots 0

input int  サンプリング間隔秒 = 10;     // 1秒以上
input int  集計日数 = 7;               // 1週間=7
input bool 共通フォルダに保存 = true;   // 複数端末共通で参照する場合はtrue

string g_log_file = "";
string g_report_file = "";
datetime g_last_sample_time = 0;

struct SampleRow
{
   datetime ts;
   double floating_loss;
   double balance;
   double margin_level;
};

struct DailyWorst
{
   string day_key;
   datetime ts;
   double floating_loss;
   double balance;
   double margin_level;
   bool initialized;
};

int FileFlagsBase(const bool for_write)
{
   int flags = FILE_CSV | FILE_ANSI;
   flags |= (for_write ? (FILE_WRITE | FILE_READ) : FILE_READ);
   if(共通フォルダに保存)
      flags |= FILE_COMMON;
   return flags;
}

string BuildLogFileName()
{
   long login = (long)AccountInfoInteger(ACCOUNT_LOGIN);
   return "MaxFloatingLossLog_" + (string)login + ".csv";
}

string BuildReportFileName()
{
   long login = (long)AccountInfoInteger(ACCOUNT_LOGIN);
   return "MaxFloatingLossWeeklyReport_" + (string)login + ".csv";
}

bool EnsureLogHeader(const int handle)
{
   if(FileSize(handle) > 0)
      return true;

   FileWrite(handle, "timestamp", "floating_loss", "balance", "margin_level");
   FileFlush(handle);
   return true;
}

bool AppendCurrentSample()
{
   datetime now_time = TimeCurrent();
   if(now_time <= 0)
      return false;

   if(now_time == g_last_sample_time)
      return true;

   double profit = AccountInfoDouble(ACCOUNT_PROFIT);
   double floating_loss = MathMin(0.0, profit);
   double balance = AccountInfoDouble(ACCOUNT_BALANCE);
   double margin_level = AccountInfoDouble(ACCOUNT_MARGIN_LEVEL);
   if(!MathIsValidNumber(margin_level) || margin_level <= 0.0)
      margin_level = -1.0;

   int handle = FileOpen(g_log_file, FileFlagsBase(true), ',');
   if(handle == INVALID_HANDLE)
   {
      Print("ログファイルを開けません: ", g_log_file, " err=", GetLastError());
      return false;
   }

   EnsureLogHeader(handle);
   FileSeek(handle, 0, SEEK_END);
   FileWrite(handle,
             (string)now_time,
             DoubleToString(floating_loss, 2),
             DoubleToString(balance, 2),
             DoubleToString(margin_level, 2));
   FileFlush(handle);
   FileClose(handle);

   g_last_sample_time = now_time;
   return true;
}

bool LoadRecentSamples(SampleRow &rows[], int &count)
{
   count = 0;
   ArrayResize(rows, 0);

   int handle = FileOpen(g_log_file, FileFlagsBase(false), ',');
   if(handle == INVALID_HANDLE)
      return false;

   datetime cutoff = TimeCurrent() - (datetime)(MathMax(1, 集計日数) * 86400);

   while(!FileIsEnding(handle))
   {
      string ts_s = FileReadString(handle);
      if(ts_s == "")
         break;

      string loss_s = FileReadString(handle);
      string bal_s = FileReadString(handle);
      string ml_s = FileReadString(handle);

      if(ts_s == "timestamp")
         continue;

      datetime ts = (datetime)StringToInteger(ts_s);
      if(ts < cutoff)
         continue;

      SampleRow row;
      row.ts = ts;
      row.floating_loss = StringToDouble(loss_s);
      row.balance = StringToDouble(bal_s);
      row.margin_level = StringToDouble(ml_s);

      int new_size = count + 1;
      ArrayResize(rows, new_size);
      rows[count] = row;
      count++;
   }

   FileClose(handle);
   return true;
}

int FindDailyIndex(const DailyWorst &daily[], const int daily_count, const string day_key)
{
   for(int i = 0; i < daily_count; i++)
   {
      if(daily[i].day_key == day_key)
         return i;
   }
   return -1;
}

void BuildDailyWorst(const SampleRow &rows[], const int row_count, DailyWorst &daily[], int &daily_count)
{
   daily_count = 0;
   ArrayResize(daily, 0);

   for(int i = 0; i < row_count; i++)
   {
      string day_key = TimeToString(rows[i].ts, TIME_DATE);
      int idx = FindDailyIndex(daily, daily_count, day_key);
      if(idx < 0)
      {
         int new_size = daily_count + 1;
         ArrayResize(daily, new_size);
         idx = daily_count;
         daily_count++;

         daily[idx].day_key = day_key;
         daily[idx].ts = rows[i].ts;
         daily[idx].floating_loss = rows[i].floating_loss;
         daily[idx].balance = rows[i].balance;
         daily[idx].margin_level = rows[i].margin_level;
         daily[idx].initialized = true;
         continue;
      }

      // 値がより小さい(より悪い含み損)サンプルを採用
      if(rows[i].floating_loss < daily[idx].floating_loss)
      {
         daily[idx].ts = rows[i].ts;
         daily[idx].floating_loss = rows[i].floating_loss;
         daily[idx].balance = rows[i].balance;
         daily[idx].margin_level = rows[i].margin_level;
      }
   }
}

void SortDailyAscending(DailyWorst &daily[], const int daily_count)
{
   for(int i = 0; i < daily_count - 1; i++)
   {
      for(int j = i + 1; j < daily_count; j++)
      {
         if(daily[j].ts < daily[i].ts)
         {
            DailyWorst tmp = daily[i];
            daily[i] = daily[j];
            daily[j] = tmp;
         }
      }
   }
}

void SaveWeeklyReport(const DailyWorst &daily[], const int daily_count)
{
   int handle = FileOpen(g_report_file, FileFlagsBase(true), ',');
   if(handle == INVALID_HANDLE)
   {
      Print("レポートファイルを開けません: ", g_report_file, " err=", GetLastError());
      return;
   }

   FileWrite(handle, "date", "time", "max_floating_loss", "balance", "margin_level");
   for(int i = 0; i < daily_count; i++)
   {
      string date_s = TimeToString(daily[i].ts, TIME_DATE);
      string time_s = TimeToString(daily[i].ts, TIME_MINUTES | TIME_SECONDS);
      string ml_s = (daily[i].margin_level > 0.0 ? DoubleToString(daily[i].margin_level, 2) : "N/A");

      FileWrite(handle,
                date_s,
                time_s,
                DoubleToString(daily[i].floating_loss, 2),
                DoubleToString(daily[i].balance, 2),
                ml_s);
   }

   FileFlush(handle);
   FileClose(handle);
}

string BuildPanelText(const DailyWorst &daily[], const int daily_count)
{
   string text = "最大含み損レポート（過去" + (string)MathMax(1, 集計日数) + "日）\n";
   text += "日付 | 時刻 | 最大含み損額 | 残高 | 証拠金維持率\n";

   if(daily_count == 0)
   {
      text += "データ不足（このインジ起動後のサンプルから集計）";
      return text;
   }

   for(int i = 0; i < daily_count; i++)
   {
      string date_s = TimeToString(daily[i].ts, TIME_DATE);
      string time_s = TimeToString(daily[i].ts, TIME_MINUTES);
      string loss_s = DoubleToString(daily[i].floating_loss, 2);
      string bal_s = DoubleToString(daily[i].balance, 2);
      string ml_s = (daily[i].margin_level > 0.0 ? DoubleToString(daily[i].margin_level, 2) + "%" : "N/A");

      text += date_s + " | " + time_s + " | " + loss_s + " | " + bal_s + " | " + ml_s + "\n";
   }

   return text;
}

void UpdateWeeklyView()
{
   SampleRow rows[];
   int row_count = 0;
   LoadRecentSamples(rows, row_count);

   DailyWorst daily[];
   int daily_count = 0;
   BuildDailyWorst(rows, row_count, daily, daily_count);
   SortDailyAscending(daily, daily_count);
   SaveWeeklyReport(daily, daily_count);

   Comment(BuildPanelText(daily, daily_count));
}

int OnInit()
{
   g_log_file = BuildLogFileName();
   g_report_file = BuildReportFileName();

   int interval = MathMax(1, サンプリング間隔秒);
   EventSetTimer(interval);
   AppendCurrentSample();
   UpdateWeeklyView();
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   EventKillTimer();
   Comment("");
}

int OnCalculate(const int rates_total,
                const int prev_calculated,
                const datetime &time[],
                const double &open[],
                const double &high[],
                const double &low[],
                const double &close[],
                const long &tick_volume[],
                const long &volume[],
                const int &spread[])
{
   return(rates_total);
}

void OnTimer()
{
   AppendCurrentSample();
   UpdateWeeklyView();
}
