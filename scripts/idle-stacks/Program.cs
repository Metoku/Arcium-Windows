using Microsoft.Diagnostics.Symbols;
using Microsoft.Diagnostics.Tracing.Etlx;
using Microsoft.Diagnostics.Tracing.Parsers.Kernel;
using System.Text.Json;

var files = Directory.GetFiles(args.Single(), "*.etl");
if (files.Length != 2)
    throw new InvalidDataException($"Expected two shell captures, found {files.Length}");

foreach (var file in files.Order())
{
    using var trace = TraceLog.OpenOrConvert(file);
    var shell = trace.Processes.LastProcessWithName("arcium-shell")
        ?? throw new InvalidDataException("The shell is missing from the trace");
    var stacks = new Dictionary<(int Thread, CallStackIndex Stack), int>();
    var modules = new HashSet<TraceModuleFile>();
    var missing = 0;
    foreach (var sample in shell.EventsInProcess.ByEventType<SampledProfileTraceData>())
    {
        // EventsInProcess also admits events whose process ID is unknown.
        if (sample.ProcessID != shell.ProcessID)
            continue;
        var stack = sample.CallStack();
        if (stack == null)
        {
            missing++;
            continue;
        }
        var key = (sample.ThreadID, stack.CallStackIndex);
        if (stacks.TryAdd(key, 1))
        {
            for (var next = stack; next != null; next = next.Caller)
                if (next.CodeAddress.ModuleFile is { } module)
                    modules.Add(module);
        }
        else
            stacks[key]++;
    }
    if (stacks.Count == 0)
        throw new InvalidDataException($"No sampled CPU stacks for the shell in {file}");

    using var symbols = new SymbolReader(Console.Error, Environment.GetEnvironmentVariable("_NT_SYMBOL_PATH"));
    foreach (var module in modules)
        trace.CodeAddresses.LookupSymbolsForModule(symbols, module);

    var leafCounts = new Dictionary<string, int>();
    var moduleCounts = new Dictionary<string, int>();
    var paths = new List<object>();
    foreach (var (key, count) in stacks.OrderByDescending(kv => kv.Value))
    {
        var frames = new List<string>();
        for (var stack = trace.CallStacks[key.Stack]; stack != null; stack = stack.Caller)
        {
            var addr = stack.CodeAddress;
            var module = addr.ModuleFile;
            var name = string.IsNullOrEmpty(addr.FullMethodName)
                ? module == null ? $"0x{addr.Address:x}" : $"+0x{addr.Address - module.ImageBase:x}"
                : addr.FullMethodName;
            frames.Add($"{module?.Name ?? "unknown"}!{name}");
        }
        var leaf = frames[0];
        leafCounts[leaf] = leafCounts.GetValueOrDefault(leaf) + count;
        var leafModule = leaf.Split('!')[0];
        moduleCounts[leafModule] = moduleCounts.GetValueOrDefault(leafModule) + count;
        paths.Add(new { thread = key.Thread, samples = count, leafToRoot = frames });
    }
    var samples = stacks.Values.Sum();
    var report = new { pid = shell.ProcessID, samples, missing, leafCounts, moduleCounts, paths };
    File.WriteAllText(Path.ChangeExtension(file, ".stacks.json"), JsonSerializer.Serialize(report));
    Console.WriteLine($"STACK_REPORT {Path.GetFileName(file)}: {samples} with stacks, {missing} without");
    Console.WriteLine("LEAF_MODULES " + JsonSerializer.Serialize(moduleCounts.OrderByDescending(kv => kv.Value).Take(15)));
    Console.WriteLine("LEAF_FUNCTIONS " + JsonSerializer.Serialize(leafCounts.OrderByDescending(kv => kv.Value).Take(15)));
    Console.WriteLine("HOT_PATHS " + JsonSerializer.Serialize(paths.Take(6)));
}
