#nullable enable
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using OpenUtau.Classic;
using OpenUtau.Core.DiffSinger;
using OpenUtau.Core.Editing;
using OpenUtau.Core.Format;
using OpenUtau.Core.Ustx;
using OpenUtau.Core.Util;
using Serilog;

namespace OpenUtau.Core.Automation {
    internal sealed class AutomationErrorCollector : ICmdSubscriber, IDisposable {
        private readonly object gate = new();
        private readonly List<string> errors = new();

        public AutomationErrorCollector() {
            DocManager.Inst.AddSubscriber(this);
        }

        public void OnNext(UCommand cmd, bool isUndo) {
            if (cmd is ErrorMessageNotification err) {
                string msg = !string.IsNullOrWhiteSpace(err.message)
                    ? err.message
                    : (err.e?.Message ?? err.ToString() ?? "Unknown OpenUtau error");
                if (err.e != null && !string.IsNullOrWhiteSpace(err.e.Message) && !msg.Contains(err.e.Message, StringComparison.Ordinal)) {
                    msg = $"{msg}: {err.e.Message}";
                }
                lock (gate) {
                    errors.Add(msg);
                }
            }
        }

        public List<string> Snapshot() {
            lock (gate) {
                return new List<string>(errors);
            }
        }

        public void Dispose() {
            DocManager.Inst.RemoveSubscriber(this);
        }
    }

    internal static class AutomationHelpers {
        public static bool ShouldPredictPitch(UProject proj, UVoicePart vp) {
            if (vp.trackNo < 0 || vp.trackNo >= proj.tracks.Count) {
                return false;
            }
            var track = proj.tracks[vp.trackNo];
            if (track.Singer is not DiffSingerSinger ds || !ds.HasPitchPredictor) {
                return false;
            }
            var existingPitd = vp.curves.FirstOrDefault(c => c.abbr == Format.Ustx.PITD);
            if (existingPitd != null && !existingPitd.IsEmpty) {
                return false;
            }
            return vp.renderPhrases.Count > 0;
        }

        public static void WaitAllPhraseSources(UProject proj, TimeSpan perPartTimeout) {
            UVoicePart[] parts;
            lock (proj) {
                parts = proj.parts.OfType<UVoicePart>().ToArray();
            }
            foreach (var vp in parts) {
                vp.WaitPhraseSource(perPartTimeout);
            }
        }
    }
    internal sealed class SingleThreadSyncContext : SynchronizationContext {
        private readonly BlockingCollection<(SendOrPostCallback Callback, object? State)> queue = new();

        public override void Post(SendOrPostCallback d, object? state) {
            queue.Add((d, state));
        }

        public override void Send(SendOrPostCallback d, object? state) {
            using var done = new ManualResetEventSlim(false);
            Exception? error = null;
            queue.Add((s => {
                try {
                    d(s);
                } catch (Exception ex) {
                    error = ex;
                } finally {
                    done.Set();
                }
            }, state));
            done.Wait();
            if (error != null) {
                throw error;
            }
        }

        public void DrainPending() {
            while (queue.TryTake(out var item)) {
                item.Callback(item.State);
            }
        }

        public void PumpUntil(Func<bool> condition, int timeoutMs = 120000) {
            var sw = System.Diagnostics.Stopwatch.StartNew();
            while (!condition()) {
                if (queue.TryTake(out var item, 25)) {
                    item.Callback(item.State);
                }
                if (sw.ElapsedMilliseconds > timeoutMs) {
                    throw new TimeoutException($"Headless OpenUtau pump timed out after {timeoutMs}ms.");
                }
            }
            DrainPending();
        }
    }

    public static class OpenUtauSnapshots {
        public static object BuildHealth() {
            var proj = DocManager.Inst.Project;
            return new {
                ok = true,
                version = Assembly.GetEntryAssembly()?.GetName().Version?.ToString() ?? "0.0.0",
                dataPath = PathManager.Inst.DataPath,
                singersPath = PathManager.Inst.SingersPath,
                dependenciesPath = PathManager.Inst.DependencyPath,
                cachePath = PathManager.Inst.CachePath,
                singerCount = SingerManager.Inst.Singers.Count,
                project = proj == null ? null : new {
                    name = proj.name,
                    filePath = proj.FilePath,
                    bpm = proj.tempos.FirstOrDefault()?.bpm ?? 120.0,
                    tracks = proj.tracks.Count,
                    parts = proj.parts.Count,
                    endTick = proj.EndTick,
                },
            };
        }

        public static List<object> BuildSingers() {
            var list = new List<object>();
            foreach (var s in SingerManager.Inst.Singers.Values.OrderBy(x => x.Id, StringComparer.OrdinalIgnoreCase)) {
                var ds = s as DiffSingerSinger;
                list.Add(new {
                    id = s.Id,
                    name = s.Name,
                    singerType = s.SingerType.ToString(),
                    location = s.Location,
                    author = s.Author,
                    voice = s.Voice,
                    defaultPhonemizer = s.DefaultPhonemizer,
                    found = s.Found,
                    errors = s.Errors?.ToList() ?? new List<string>(),
                    hasPitchPredictor = ds?.HasPitchPredictor ?? false,
                    hasVariancePredictor = ds?.HasVariancePredictor ?? false,
                    vocoder = ds?.dsConfig?.vocoder,
                    phonemeCount = ds?.phonemes?.Count ?? 0,
                });
            }
            return list;
        }

        public static List<object> BuildVocoders() {
            var list = new List<object>();
            string depDir = PathManager.Inst.DependencyPath;
            if (!Directory.Exists(depDir)) {
                return list;
            }
            foreach (var dir in Directory.GetDirectories(depDir).OrderBy(x => x, StringComparer.OrdinalIgnoreCase)) {
                string vocoderYaml = Path.Combine(dir, "vocoder.yaml");
                string manifestYaml = Path.Combine(dir, "oudep.yaml");
                if (File.Exists(vocoderYaml) || File.Exists(manifestYaml)) {
                    list.Add(new {
                        name = Path.GetFileName(dir),
                        location = dir,
                        hasVocoderYaml = File.Exists(vocoderYaml),
                        hasOudepYaml = File.Exists(manifestYaml),
                    });
                }
            }
            return list;
        }

        public static object BuildProjectSummary() {
            var proj = DocManager.Inst.Project;
            if (proj == null) {
                return new { loaded = false };
            }
            var tracks = proj.tracks.Select((t, idx) => new {
                trackNo = idx,
                name = t.TrackName,
                singer = t.singer,
                singerFound = t.Singer?.Found ?? false,
                phonemizer = t.phonemizer,
                renderer = t.RendererSettings?.renderer,
                mute = t.Mute,
                solo = t.Solo,
                volume = t.Volume,
                pan = t.Pan,
            }).ToList();

            var parts = proj.parts.Select(p => {
                var vp = p as UVoicePart;
                return new {
                    name = p.name,
                    trackNo = p.trackNo,
                    position = p.position,
                    duration = p.Duration,
                    type = vp != null ? "voice" : "wave",
                    noteCount = vp?.notes?.Count ?? 0,
                    lyricsPreview = vp != null
                        ? string.Join(" ", vp.notes.Take(24).Select(n => n.lyric))
                        : string.Empty,
                };
            }).ToList();

            return new {
                loaded = true,
                name = proj.name,
                filePath = proj.FilePath,
                ustxVersion = proj.ustxVersion?.ToString() ?? string.Empty,
                bpm = proj.tempos.FirstOrDefault()?.bpm ?? 120.0,
                endTick = proj.EndTick,
                tracks,
                parts,
            };
        }
    }

    /// <summary>
    /// Lightweight localhost-only HTTP JSON automation bridge for openutau-mcp.
    /// Listens on http://127.0.0.1:42420/ (or OPENUTAU_MCP_PORT).
    /// </summary>
    public sealed class OpenUtauMcpBridge : SingletonBase<OpenUtauMcpBridge>, IDisposable {
        private HttpListener? listener;
        private CancellationTokenSource? cts;
        private Thread? serverThread;
        public int Port { get; private set; } = 42420;
        public bool IsRunning => listener != null && listener.IsListening;

        public void Start(int? portOverride = null) {
            if (IsRunning) {
                return;
            }
            try {
                if (portOverride.HasValue) {
                    Port = portOverride.Value;
                } else if (int.TryParse(Environment.GetEnvironmentVariable("OPENUTAU_MCP_PORT"), out int envPort) && envPort > 1024 && envPort < 65535) {
                    Port = envPort;
                }

                listener = new HttpListener();
                listener.Prefixes.Add($"http://127.0.0.1:{Port}/");
                listener.Start();
                cts = new CancellationTokenSource();
                serverThread = new Thread(ListenLoop) {
                    IsBackground = true,
                    Name = "OpenUtauMcpBridge",
                };
                serverThread.Start();
                Log.Information($"[OpenUtauMcpBridge] Listening on http://127.0.0.1:{Port}/");
            } catch (Exception ex) {
                Log.Warning(ex, $"[OpenUtauMcpBridge] Could not start on port {Port} (continuing without bridge).");
                Stop();
            }
        }

        public void Stop() {
            try {
                cts?.Cancel();
                listener?.Stop();
                listener?.Close();
            } catch {
            } finally {
                listener = null;
            }
        }

        public void Dispose() => Stop();

        private void ListenLoop() {
            while (listener != null && listener.IsListening && cts != null && !cts.IsCancellationRequested) {
                try {
                    var ctx = listener.GetContext();
                    _ = Task.Run(() => HandleRequestAsync(ctx));
                } catch (HttpListenerException) {
                    break;
                } catch (ObjectDisposedException) {
                    break;
                } catch (Exception ex) {
                    Log.Warning(ex, "[OpenUtauMcpBridge] Listener loop error.");
                }
            }
        }

        private static Task<T> RunOnUiAsync<T>(Func<T> func) {
            var tcs = new TaskCompletionSource<T>(TaskCreationOptions.RunContinuationsAsynchronously);
            var post = DocManager.Inst.PostOnUIThread;
            if (post == null) {
                try {
                    tcs.SetResult(func());
                } catch (Exception ex) {
                    tcs.SetException(ex);
                }
                return tcs.Task;
            }
            post(() => {
                try {
                    tcs.SetResult(func());
                } catch (Exception ex) {
                    tcs.SetException(ex);
                }
            });
            return tcs.Task;
        }

        private async Task HandleRequestAsync(HttpListenerContext ctx) {
            int statusCode = 200;
            object payload;
            try {
                string method = ctx.Request.HttpMethod.ToUpperInvariant();
                string path = (ctx.Request.Url?.AbsolutePath ?? "/").TrimEnd('/').ToLowerInvariant();
                if (string.IsNullOrEmpty(path)) {
                    path = "/";
                }

                string body = string.Empty;
                if (ctx.Request.HasEntityBody) {
                    using var reader = new StreamReader(ctx.Request.InputStream, ctx.Request.ContentEncoding ?? Encoding.UTF8);
                    body = await reader.ReadToEndAsync();
                }

                if (method == "GET" && (path == "/" || path == "/api/health")) {
                    payload = await RunOnUiAsync(OpenUtauSnapshots.BuildHealth);
                } else if (method == "GET" && path == "/api/singers") {
                    var singers = await RunOnUiAsync(OpenUtauSnapshots.BuildSingers);
                    payload = new { ok = true, singers };
                } else if (method == "POST" && path == "/api/singers/reload") {
                    var singers = await RunOnUiAsync(() => {
                        SingerManager.Inst.SearchAllSingers();
                        return OpenUtauSnapshots.BuildSingers();
                    });
                    payload = new { ok = true, singers };
                } else if (method == "GET" && path == "/api/vocoders") {
                    payload = new { ok = true, vocoders = OpenUtauSnapshots.BuildVocoders() };
                } else if (method == "GET" && path == "/api/project") {
                    payload = await RunOnUiAsync(OpenUtauSnapshots.BuildProjectSummary);
                } else if (method == "POST" && path == "/api/project/open") {
                    using var doc = JsonDocument.Parse(string.IsNullOrWhiteSpace(body) ? "{}" : body);
                    string filePath = doc.RootElement.TryGetProperty("path", out var p) ? (p.GetString() ?? string.Empty) : string.Empty;
                    if (string.IsNullOrWhiteSpace(filePath) || !File.Exists(filePath)) {
                        statusCode = 400;
                        payload = new { ok = false, error = $"Project file not found: {filePath}" };
                    } else {
                        var summary = await RunOnUiAsync(() => {
                            Formats.LoadProject(new[] { filePath });
                            return OpenUtauSnapshots.BuildProjectSummary();
                        });
                        payload = new { ok = true, project = summary };
                    }
                } else if (method == "POST" && path == "/api/project/save") {
                    using var doc = JsonDocument.Parse(string.IsNullOrWhiteSpace(body) ? "{}" : body);
                    string filePath = doc.RootElement.TryGetProperty("path", out var p) ? (p.GetString() ?? string.Empty) : string.Empty;
                    string savedPath = await RunOnUiAsync(() => {
                        var target = string.IsNullOrWhiteSpace(filePath) ? DocManager.Inst.Project.FilePath : filePath;
                        if (string.IsNullOrWhiteSpace(target)) {
                            throw new InvalidOperationException("No target file path specified.");
                        }
                        Format.Ustx.Save(target, DocManager.Inst.Project);
                        return target;
                    });
                    payload = new { ok = true, path = savedPath };
                } else if (method == "POST" && path == "/api/project/render") {
                    using var doc = JsonDocument.Parse(string.IsNullOrWhiteSpace(body) ? "{}" : body);
                    string outPath = doc.RootElement.TryGetProperty("out", out var o) ? (o.GetString() ?? string.Empty) : string.Empty;
                    bool tracks = doc.RootElement.TryGetProperty("tracks", out var tr) && tr.GetBoolean();
                    bool predictPitch = !doc.RootElement.TryGetProperty("predictPitch", out var pp) || pp.GetBoolean();
                    int startTick = doc.RootElement.TryGetProperty("startTick", out var st) ? st.GetInt32() : 0;
                    int endTick = doc.RootElement.TryGetProperty("endTick", out var et) ? et.GetInt32() : -1;
                    if (string.IsNullOrWhiteSpace(outPath)) {
                        statusCode = 400;
                        payload = new { ok = false, error = "Missing required 'out' WAV path." };
                    } else {
                        var sw = System.Diagnostics.Stopwatch.StartNew();
                        var outDir = Path.GetDirectoryName(outPath);
                        if (!string.IsNullOrEmpty(outDir)) {
                            Directory.CreateDirectory(outDir);
                        }
                        using var errCollector = new AutomationErrorCollector();
                        var proj = await RunOnUiAsync(() => {
                            DocManager.Inst.FlushValidation();
                            DocManager.Inst.Project.ValidateFull();
                            return DocManager.Inst.Project;
                        });
                        await Task.Run(() => DocManager.Inst.PhonemizerRunner?.WaitFinish());
                        await RunOnUiAsync(() => {
                            DocManager.Inst.FlushValidation();
                            return true;
                        });
                        await Task.Run(() => AutomationHelpers.WaitAllPhraseSources(proj, TimeSpan.FromSeconds(30)));

                        int predictedPitchParts = 0;
                        if (predictPitch) {
                            var pitchParts = await RunOnUiAsync(() =>
                                proj.parts.OfType<UVoicePart>()
                                    .Where(vp => AutomationHelpers.ShouldPredictPitch(proj, vp))
                                    .ToArray());
                            if (pitchParts.Length > 0) {
                                var loader = new LoadRenderedPitch();
                                await Task.Run(() => {
                                    foreach (var vp in pitchParts) {
                                        loader.Run(proj, vp, new List<UNote>(), DocManager.Inst);
                                    }
                                });
                                predictedPitchParts = pitchParts.Length;
                                await RunOnUiAsync(() => {
                                    DocManager.Inst.FlushValidation();
                                    return true;
                                });
                                await Task.Run(() => AutomationHelpers.WaitAllPhraseSources(proj, TimeSpan.FromSeconds(30)));
                            }
                        }

                        if (tracks) {
                            await PlaybackManager.Inst.RenderToFiles(proj, outPath, startTick, endTick);
                        } else {
                            await PlaybackManager.Inst.RenderMixdown(proj, outPath, startTick, endTick);
                        }
                        var renderErrors = errCollector.Snapshot();
                        bool exists = File.Exists(outPath);
                        long sizeBytes = exists ? new FileInfo(outPath).Length : 0L;
                        bool renderOk = renderErrors.Count == 0 && (tracks || (exists && sizeBytes > 44));
                        if (!renderOk) {
                            statusCode = 500;
                        }
                        payload = new {
                            ok = renderOk,
                            outPath,
                            exists,
                            sizeBytes,
                            predictedPitchParts,
                            elapsedMs = sw.ElapsedMilliseconds,
                            errors = renderErrors,
                        };
                    }
                } else if (method == "POST" && path == "/api/playback/play") {
                    await RunOnUiAsync(() => {
                        PlaybackManager.Inst.PlayOrPause();
                        return true;
                    });
                    payload = new { ok = true };
                } else if (method == "POST" && path == "/api/playback/stop") {
                    await RunOnUiAsync(() => {
                        PlaybackManager.Inst.StopPlayback();
                        return true;
                    });
                    payload = new { ok = true };
                } else {
                    statusCode = 404;
                    payload = new { ok = false, error = $"Unknown endpoint: {method} {path}" };
                }
            } catch (Exception ex) {
                statusCode = 500;
                Log.Error(ex, "[OpenUtauMcpBridge] Request failed.");
                payload = new { ok = false, error = ex.Message, detail = ex.ToString() };
            }

            try {
                byte[] bytes = Encoding.UTF8.GetBytes(Json.Serialize(payload, Json.WriteIndentedOptions));
                ctx.Response.StatusCode = statusCode;
                ctx.Response.ContentType = "application/json; charset=utf-8";
                ctx.Response.ContentLength64 = bytes.Length;
                await ctx.Response.OutputStream.WriteAsync(bytes, 0, bytes.Length);
                ctx.Response.OutputStream.Close();
            } catch {
            }
        }
    }

    /// <summary>
    /// Headless CLI entry point invoked via: OpenUtau --cli <status|list-singers|list-vocoders|render> ...
    /// </summary>
    public static class OpenUtauHeadlessCli {
        public static int Run(string[] args) {
            try {
                var syncCtx = new SingleThreadSyncContext();
                SynchronizationContext.SetSynchronizationContext(syncCtx);
                var mainThread = Thread.CurrentThread;
                var mainScheduler = TaskScheduler.FromCurrentSynchronizationContext();

                ToolsManager.Inst.Initialize();
                DocManager.Inst.Initialize(mainThread, mainScheduler);
                DocManager.Inst.PostOnUIThread = action => syncCtx.Post(_ => action(), null);
                _ = PlaybackManager.Inst;
                SingerManager.Inst.Initialize();
                syncCtx.DrainPending();

                string cmd = args.Length > 0 ? args[0].ToLowerInvariant() : "status";
                if (cmd == "status") {
                    Console.WriteLine(Json.Serialize(OpenUtauSnapshots.BuildHealth(), Json.WriteIndentedOptions));
                    return 0;
                }
                if (cmd == "list-singers") {
                    Console.WriteLine(Json.Serialize(new { ok = true, singers = OpenUtauSnapshots.BuildSingers() }, Json.WriteIndentedOptions));
                    return 0;
                }
                if (cmd == "list-vocoders") {
                    Console.WriteLine(Json.Serialize(new { ok = true, vocoders = OpenUtauSnapshots.BuildVocoders() }, Json.WriteIndentedOptions));
                    return 0;
                }
                if (cmd == "render") {
                    string? inPath = GetArg(args, "--in");
                    string? outPath = GetArg(args, "--out");
                    bool tracks = args.Contains("--tracks");
                    bool predictPitch = args.Contains("--predict-pitch");
                    if (string.IsNullOrWhiteSpace(inPath) || !File.Exists(inPath)) {
                        Console.WriteLine(Json.Serialize(new { ok = false, error = $"Input project not found: {inPath}" }));
                        return 1;
                    }
                    if (string.IsNullOrWhiteSpace(outPath)) {
                        outPath = Path.ChangeExtension(inPath, ".wav");
                    }
                    var fullIn = Path.GetFullPath(inPath);
                    var fullOut = Path.GetFullPath(outPath);
                    var outDir = Path.GetDirectoryName(fullOut);
                    if (!string.IsNullOrEmpty(outDir)) {
                        Directory.CreateDirectory(outDir);
                    }

                    // Prevent LoadProjectNotification from kicking off a competing background pre-render
                    // (in-memory only; never calls Preferences.Save()).
                    Preferences.Default.PreRender = false;

                    var sw = System.Diagnostics.Stopwatch.StartNew();
                    using var errCollector = new AutomationErrorCollector();

                    Formats.LoadProject(new[] { fullIn });
                    syncCtx.DrainPending();

                    // 1. Wait for PhonemizerRunner + its main-thread SetPhonemizerResponse/Validate callback
                    var waitPhonemize = Task.Run(() => DocManager.Inst.PhonemizerRunner?.WaitFinish());
                    syncCtx.PumpUntil(() => waitPhonemize.IsCompleted, timeoutMs: 120000);
                    syncCtx.DrainPending();

                    var proj = DocManager.Inst.Project;
                    // 2. Wait for PhraseSourceBuilder + its main-thread ApplyPhraseSourceResult callback
                    var waitPhrases = Task.Run(() => AutomationHelpers.WaitAllPhraseSources(proj, TimeSpan.FromSeconds(30)));
                    syncCtx.PumpUntil(() => waitPhrases.IsCompleted, timeoutMs: 60000);
                    syncCtx.DrainPending();

                    // 3. Optional DiffSinger pitch prediction (Ctrl+R equivalent) when no manual PITD exists
                    int predictedPitchParts = 0;
                    if (predictPitch) {
                        var pitchParts = proj.parts.OfType<UVoicePart>()
                            .Where(vp => AutomationHelpers.ShouldPredictPitch(proj, vp))
                            .ToArray();
                        if (pitchParts.Length > 0) {
                            var loader = new LoadRenderedPitch();
                            var pitchTask = Task.Run(() => {
                                foreach (var vp in pitchParts) {
                                    loader.Run(proj, vp, new List<UNote>(), DocManager.Inst);
                                }
                            });
                            syncCtx.PumpUntil(() => pitchTask.IsCompleted, timeoutMs: 300000);
                            if (pitchTask.IsFaulted) {
                                throw pitchTask.Exception?.Flatten() ?? new Exception("Pitch prediction failed.");
                            }
                            syncCtx.DrainPending();
                            var waitPitchPhrases = Task.Run(() => AutomationHelpers.WaitAllPhraseSources(proj, TimeSpan.FromSeconds(30)));
                            syncCtx.PumpUntil(() => waitPitchPhrases.IsCompleted, timeoutMs: 60000);
                            syncCtx.DrainPending();
                            predictedPitchParts = pitchParts.Length;
                        }
                    }

                    var renderTask = tracks
                        ? PlaybackManager.Inst.RenderToFiles(proj, fullOut)
                        : PlaybackManager.Inst.RenderMixdown(proj, fullOut);
                    syncCtx.PumpUntil(() => renderTask.IsCompleted, timeoutMs: 600000);
                    syncCtx.DrainPending();
                    if (renderTask.IsFaulted) {
                        throw renderTask.Exception?.Flatten() ?? new Exception("Render failed.");
                    }

                    var renderErrors = errCollector.Snapshot();
                    bool exists = File.Exists(fullOut);
                    long sizeBytes = exists ? new FileInfo(fullOut).Length : 0L;
                    bool renderOk = renderErrors.Count == 0 && (tracks || (exists && sizeBytes > 44));

                    Console.WriteLine(Json.Serialize(new {
                        ok = renderOk,
                        input = fullIn,
                        output = fullOut,
                        exists,
                        sizeBytes,
                        tracks,
                        predictedPitchParts,
                        elapsedMs = sw.ElapsedMilliseconds,
                        errors = renderErrors,
                    }, Json.WriteIndentedOptions));
                    return renderOk ? 0 : 1;
                }

                Console.WriteLine(Json.Serialize(new { ok = false, error = $"Unknown --cli command: {cmd}" }));
                return 1;
            } catch (Exception ex) {
                Log.Error(ex, "[OpenUtauHeadlessCli] Failed.");
                Console.WriteLine(Json.Serialize(new { ok = false, error = ex.Message, detail = ex.ToString() }));
                return 1;
            }
        }

        private static string? GetArg(string[] args, string flag) {
            for (int i = 0; i < args.Length - 1; i++) {
                if (string.Equals(args[i], flag, StringComparison.OrdinalIgnoreCase)) {
                    return args[i + 1];
                }
            }
            return null;
        }
    }
}
