using System;
using System.Collections.Generic;
using System.Diagnostics;
using Microsoft.AspNetCore.Http;

// Use the ASP.NET request lifecycle without changing application log messages.
internal static class StartupHook
{
    public static void Initialize()
    {
        DiagnosticListener.AllListeners.Subscribe(new Listener());
    }

    private sealed class Listener : IObserver<DiagnosticListener>, IObserver<KeyValuePair<string, object?>>
    {
        private const string Stop = "Microsoft.AspNetCore.Hosting.HttpRequestIn.Stop";
        public void OnCompleted() { }
        public void OnError(Exception error) { }

        public void OnNext(DiagnosticListener source)
        {
            if (source.Name == "Microsoft.AspNetCore")
                source.Subscribe(this, name => name == Stop || name == "Microsoft.AspNetCore.Hosting.HttpRequestIn.Start" || name == "Microsoft.AspNetCore.Hosting.HttpRequestIn");
        }

        public void OnNext(KeyValuePair<string, object?> item)
        {
            if (item.Key != Stop || item.Value == null) return;
            try
            {
                var ctx = item.Value as HttpContext ??
                    item.Value.GetType().GetProperty("HttpContext")?.GetValue(item.Value) as HttpContext;
                if (ctx == null) return;
                var parent = ctx.Request.Headers["traceparent"].ToString();
                if (ActivityContext.TryParse(parent, null, out var context))
                    Console.WriteLine($"request_complete trace_id={context.TraceId} status={ctx.Response.StatusCode}");
            }
            catch (Exception) { /* Observability must not interrupt a request. */ }
        }
    }
}
