//+------------------------------------------------------------------+
//| ArahMT5Bridge.mq5                                                  |
//| Sends broker prices from MetaTrader 5 to ARAH. READ ONLY:          |
//| this Expert Advisor never opens, changes or closes a position.     |
//|                                                                    |
//| Pattern (an EA posting data out over WebRequest) after trawangan,  |
//| https://github.com/KaleksananBarqi/trawangan (Apache-2.0),         |
//| Created by Kaleksanan Barqi Aji Massani. Written anew for ARAH.    |
//|                                                                    |
//| Setup:                                                             |
//| 1. On the ARAH server set ARAH_MT5_TOKEN (24+ characters) in       |
//|    .env.vps and restart ARAH.                                      |
//| 2. MT5: Tools > Options > Expert Advisors > tick "Allow WebRequest |
//|    for listed URL" and add your ARAH address, for example          |
//|    https://arah.hasseedev.com                                      |
//| 3. Copy this file to MQL5/Experts, compile it in MetaEditor, drag  |
//|    it onto any chart, fill InpToken with the same token, OK.       |
//+------------------------------------------------------------------+
#property copyright "ARAH by LRM Corporation"
#property version   "1.00"
#property description "Sends broker prices to ARAH every few seconds. Read only: never trades."

input string InpUrl     = "https://arah.hasseedev.com/api/mt5/push"; // ARAH address
input string InpToken   = "";                                         // Same as ARAH_MT5_TOKEN on the server
input string InpSymbols = "XAUUSD,XAGUSD,USOIL,UKOIL,USDIDR,EURUSD,USDJPY,US500"; // Broker symbols, comma separated
input int    InpSeconds = 30;                                         // How often to send (seconds, at least 5)

string g_symbols[];

int OnInit()
{
   if(StringLen(InpToken) < 24)
   {
      Print("ARAH: fill InpToken with the ARAH_MT5_TOKEN of your server (24+ characters).");
      return(INIT_PARAMETERS_INCORRECT);
   }
   int n = StringSplit(InpSymbols, ',', g_symbols);
   for(int i = 0; i < n; i++)
   {
      StringTrimLeft(g_symbols[i]);
      StringTrimRight(g_symbols[i]);
      if(g_symbols[i] != "" && !SymbolSelect(g_symbols[i], true))
         Print("ARAH: symbol ", g_symbols[i], " is not offered by this broker; it is skipped.");
   }
   EventSetTimer(InpSeconds < 5 ? 5 : InpSeconds);
   SendQuotes();
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   EventKillTimer();
}

void OnTimer()
{
   SendQuotes();
}

// Symbol names go into JSON: keep only characters that need no escaping.
string Clean(string s)
{
   string out = "";
   for(int i = 0; i < StringLen(s); i++)
   {
      ushort c = StringGetCharacter(s, i);
      if((c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '.' || c == '_' || c == '#' || c == '-')
         out += ShortToString(c);
   }
   return(out);
}

void SendQuotes()
{
   string items = "";
   for(int i = 0; i < ArraySize(g_symbols); i++)
   {
      string sym = g_symbols[i];
      MqlTick tick;
      if(sym == "" || !SymbolInfoTick(sym, tick) || tick.bid <= 0)
         continue;
      int digits = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
      double prev = iClose(sym, PERIOD_D1, 1);  // yesterday's daily close, for the day's change
      if(items != "")
         items += ",";
      items += "{\"symbol\":\"" + Clean(sym) + "\",\"bid\":" + DoubleToString(tick.bid, digits) +
               ",\"ask\":" + DoubleToString(tick.ask, digits) + ",\"prev\":" + DoubleToString(prev, digits) +
               ",\"time\":" + IntegerToString((long)tick.time) + "}";
   }
   if(items == "")
      return;
   string body = "{\"server\":\"" + Clean(AccountInfoString(ACCOUNT_SERVER)) + "\",\"quotes\":[" + items + "]}";

   char data[];
   char result[];
   string result_headers;
   int len = StringToCharArray(body, data, 0, WHOLE_ARRAY, CP_UTF8) - 1;  // without the closing zero
   ArrayResize(data, len);
   string headers = "Content-Type: application/json\r\nX-Arah-MT5-Token: " + InpToken + "\r\n";
   ResetLastError();
   int code = WebRequest("POST", InpUrl, headers, 5000, data, result, result_headers);
   if(code == -1)
      Print("ARAH: WebRequest failed (", GetLastError(), "). Add the ARAH address under Tools > Options > Expert Advisors.");
   else if(code != 200)
      Print("ARAH: server answered ", code, ": ", CharArrayToString(result));
}
//+------------------------------------------------------------------+
