//+------------------------------------------------------------------+
//| Export XAUUSD M1 history to CSV (MQL4/Files/)                    |
//| Copy output to: likeness/Data/XAUUSD/mt4/                         |
//+------------------------------------------------------------------+
#property script_show_inputs
#property strict

input string シンボル名 = "GOLD";          // XM: GOLD / 他: XAUUSD
input datetime 開始日 = D'2025.05.24';      // 約1年前から
input datetime 終了日 = 0;                   // 0 = 現在
input int    時間足 = PERIOD_M1;             // PERIOD_M1 推奨

string BuildFileName()
{
   datetime end_t = (終了日 <= 0 ? TimeCurrent() : 終了日);
   return StringFormat(
      "XAUUSD_M1_%s_%s.csv",
      TimeToString(開始日, TIME_DATE),
      TimeToString(end_t, TIME_DATE)
   );
}

int OnStart()
{
   if(終了日 > 0 && 終了日 <= 開始日)
   {
      Print("終了日 must be after 開始日");
      return(1);
   }

   datetime end_t = (終了日 <= 0 ? TimeCurrent() : 終了日);
   int total = iBars(シンボル名, 時間足);
   if(total <= 0)
   {
      Print("No bars for symbol=", シンボル名, " tf=", 時間足);
      return(1);
   }

   string fname = BuildFileName();
   int handle = FileOpen(fname, FILE_WRITE | FILE_CSV | FILE_ANSI, ',');
   if(handle == INVALID_HANDLE)
   {
      Print("FileOpen failed err=", GetLastError());
      return(1);
   }

   FileWrite(handle, "datetime", "open", "high", "low", "close", "volume");

   int written = 0;
   for(int i = total - 1; i >= 0; i--)
   {
      datetime t = iTime(シンボル名, 時間足, i);
      if(t < 開始日 || t > end_t)
         continue;

      double o = iOpen(シンボル名, 時間足, i);
      double h = iHigh(シンボル名, 時間足, i);
      double l = iLow(シンボル名, 時間足, i);
      double c = iClose(シンボル名, 時間足, i);
      long v = iVolume(シンボル名, 時間足, i);

      FileWrite(handle,
                TimeToString(t, TIME_DATE | TIME_SECONDS),
                DoubleToString(o, 2),
                DoubleToString(h, 2),
                DoubleToString(l, 2),
                DoubleToString(c, 2),
                (string)v);
      written++;
   }

   FileClose(handle);
   Print("Exported ", written, " bars to MQL4/Files/", fname);
   Print("Copy to: likeness/Data/XAUUSD/mt4/");
   return(0);
}
