"""
Command Line Interface (CLI) for Semantic Harness.

Provides operators and developers with diagnostic (`doctor`), project scaffolding (`init`),
log replay ROI simulation (`replay`), MCP server/proxy hosting (`mcp`), OpenAI-compatible
HTTP proxy (`proxy`), cache management (`cache`), hardware detection (`hardware`),
Prometheus exposition (`metrics`), and Mission Control dashboard (`dashboard`).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shlex
import sys
from typing import Any, Sequence

from semantic_harness.__version__ import __version__
from semantic_harness.core.hardware import HardwareDetector
from semantic_harness.memory.procedural import ProceduralMemory
from semantic_harness.telemetry.metrics import get_metrics_collector


def build_parser() -> argparse.ArgumentParser:
    """Build argument parser for the semantic-harness CLI."""
    parser = argparse.ArgumentParser(
        prog="semantic-harness",
        description="Cognitive middleware and procedural acceleration runtime for autonomous AI agents.",
    )
    parser.add_argument(
        "--version",
        "-v",
        action="version",
        version=f"semantic-harness {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", help="Sub-command to execute")

    # Subcommand: hardware
    subparsers.add_parser(
        "hardware",
        help="Inspect host hardware accelerators, memory, and recommended local model",
    )

    # Subcommand: doctor
    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Run readiness diagnostics (Python, providers, OTel, sandbox, storage backends)",
    )
    doctor_parser.add_argument("--json", action="store_true", help="Output diagnostic report as JSON")

    # Subcommand: init
    init_parser = subparsers.add_parser(
        "init",
        help="Scaffold a Semantic Harness starter configuration or integration template",
    )
    init_parser.add_argument(
        "--template",
        choices=["step", "openai", "mcp", "langgraph"],
        default="step",
        help="Starter template to generate (default: step)",
    )
    init_parser.add_argument(
        "--output",
        "-o",
        default=None,
        help="Destination file path (prints to stdout if omitted)",
    )

    # Subcommand: replay
    replay_parser = subparsers.add_parser(
        "replay",
        help="Simulate procedural compilation & token ROI over a JSONL agent session log",
    )
    replay_parser.add_argument("path", help="Path to JSONL session or trace log file")
    replay_parser.add_argument("--model", default="gpt-4o", help="Model pricing baseline (default: gpt-4o)")
    replay_parser.add_argument("--json", action="store_true", help="Output replay summary as JSON")

    # Subcommand: cache
    cache_parser = subparsers.add_parser("cache", help="Inspect and manage procedural cache files")
    cache_subparsers = cache_parser.add_subparsers(dest="cache_command")

    inspect_parser = cache_subparsers.add_parser(
        "inspect", help="Inspect procedural memory cache file"
    )
    inspect_parser.add_argument("path", help="Path to procedural cache JSON file")

    export_parser = cache_subparsers.add_parser(
        "export", help="Export procedural memory cache to human-readable JSON"
    )
    export_parser.add_argument("path", help="Path to procedural cache JSON file")
    export_parser.add_argument(
        "--output", "-o", default=None, help="Target file path (defaults to stdout)"
    )

    # Subcommand: metrics
    subparsers.add_parser("metrics", help="Export Prometheus metrics in text format")

    # Subcommand: dashboard
    dash_parser = subparsers.add_parser("dashboard", help="Launch live enterprise observability web dashboard")
    dash_parser.add_argument("--port", type=int, default=8080, help="Port to bind dashboard server (default: 8080)")
    dash_parser.add_argument("--host", type=str, default="127.0.0.1", help="Host address (default: 127.0.0.1)")
    dash_parser.add_argument("--open", action="store_true", help="Automatically open dashboard in web browser")
    dash_parser.add_argument("--api-key", type=str, default=None, help="Require API key authentication header")

    # Subcommand: mcp
    mcp_parser = subparsers.add_parser("mcp", help="Run a connectable MCP server or guard proxy")
    mcp_sub = mcp_parser.add_subparsers(dest="mcp_command")

    mcp_serve = mcp_sub.add_parser("serve", help="Serve compiled procedures as MCP tools")
    mcp_serve.add_argument("--transport", choices=["stdio", "http"], default="stdio", help="MCP transport (default: stdio)")
    mcp_serve.add_argument("--host", default="127.0.0.1", help="HTTP bind host (default: 127.0.0.1)")
    mcp_serve.add_argument("--port", type=int, default=8090, help="HTTP bind port (default: 8090)")
    mcp_serve.add_argument("--cache-file", default=None, help="Optional procedural cache JSON file to expose")
    mcp_serve.add_argument("--api-key", default=None, help="Optional API key for HTTP transport")

    mcp_proxy = mcp_sub.add_parser("proxy", help="Proxy and guard an upstream stdio MCP server")
    mcp_proxy.add_argument("--cmd", required=True, help="Upstream MCP command string (e.g. 'npx -y ...')")
    mcp_proxy.add_argument("--transport", choices=["stdio", "http"], default="stdio", help="Proxy transport")
    mcp_proxy.add_argument("--host", default="127.0.0.1")
    mcp_proxy.add_argument("--port", type=int, default=8090)

    # Subcommand: proxy
    proxy_parser = subparsers.add_parser(
        "proxy",
        help="Start OpenAI-compatible HTTP proxy gateway with zero-token procedural caching",
    )
    proxy_parser.add_argument("--upstream", default="https://api.openai.com/v1", help="Upstream OpenAI base URL")
    proxy_parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    proxy_parser.add_argument("--port", type=int, default=8787, help="Bind port (default: 8787)")
    proxy_parser.add_argument("--cache-file", default=None, help="Optional persistent cache JSON path")

    # Subcommand: roi
    roi_parser = subparsers.add_parser("roi", help="Calculate token cost savings and procedural compilation ROI")
    roi_parser.add_argument("--spend", type=float, default=25000.0, help="Current monthly LLM spend in USD (default: 25000)")
    roi_parser.add_argument("--model", type=str, default="gpt-4o", choices=["gpt-4o", "claude-3-5-sonnet", "llama-3-3-70b", "deepseek-v3"], help="Primary model tier")
    roi_parser.add_argument("--repetition", type=float, default=0.45, help="Estimated workflow repetition / overlap rate (0.0 to 1.0, default: 0.45)")
    roi_parser.add_argument("--turns", type=int, default=5, help="Average agent turns per task (default: 5)")

    return parser


def cmd_hardware() -> int:
    """Execute hardware detection command."""
    profile = HardwareDetector.detect()
    print("=== Semantic Harness Hardware Profile ===")
    print(f"Accelerator:           {profile.accelerator.value.upper()}")
    print(f"Device Name:           {profile.device_name}")
    print(f"CPU Cores:             {profile.cpu_cores}")
    print(f"Total Memory (GB):     {profile.total_memory_gb:.1f}")
    print(f"Available Memory (GB): {profile.available_memory_gb:.1f}")
    print(f"Recommended Model:     {profile.recommended_model}")
    print(f"Recommended Provider:  {profile.recommended_provider}")

    tf_meta = profile.metadata.get("tensor_frameworks", {})
    torch_info = tf_meta.get("torch", {})
    tf_info = tf_meta.get("tensorflow", {})
    if torch_info.get("available"):
        accels = []
        if torch_info.get("cuda"):
            accels.append(f"CUDA (x{torch_info.get('cuda_count')})")
        if torch_info.get("mps"):
            accels.append("Apple MPS")
        if torch_info.get("rocm"):
            accels.append("AMD ROCm")
        accel_str = ", ".join(accels) if accels else "CPU"
        print(f"PyTorch:               {torch_info.get('version')} [{accel_str}]")
    else:
        print("PyTorch:               Not Installed")

    if tf_info.get("available"):
        gpu_str = f"GPU (x{tf_info.get('gpu_count')})" if tf_info.get("gpu") else "CPU"
        print(f"TensorFlow:            {tf_info.get('version')} [{gpu_str}]")
    else:
        print("TensorFlow:            Not Installed")
    return 0


def cmd_doctor(as_json: bool = False) -> int:
    """Inspect environment readiness across dependencies, OTel, sandbox, and providers."""
    from semantic_harness.execution.isolated import IsolatedExecutor
    from semantic_harness.telemetry.tracing import HAS_OTEL_API

    hw = HardwareDetector.detect()
    optional_pkgs = [
        "openai", "anthropic", "litellm", "mcp", "fastapi", "uvicorn",
        "opentelemetry", "redis", "asyncpg", "torch", "mlx",
    ]
    pkg_status = {pkg: (importlib.util.find_spec(pkg) is not None) for pkg in optional_pkgs}

    # Verify sandbox isolation works on this host
    sandbox_ok = False
    sandbox_err = None
    try:
        iso_res = IsolatedExecutor(default_timeout=3.0).execute("result = 21 * 2")
        sandbox_ok = iso_res.success and iso_res.return_value == 42
        if not sandbox_ok:
            sandbox_err = iso_res.error
    except Exception as exc:  # noqa: BLE001
        sandbox_err = str(exc)

    py_typed_path = os.path.join(os.path.dirname(__file__), "py.typed")
    report: dict[str, Any] = {
        "version": __version__,
        "python": sys.version.split()[0],
        "py_typed": os.path.exists(py_typed_path),
        "hardware": {
            "accelerator": hw.accelerator.value,
            "device_name": hw.device_name,
            "recommended_model": hw.recommended_model,
        },
        "sandbox_isolated_exec": {"ok": sandbox_ok, "error": sandbox_err},
        "otel_sdk_bridge": HAS_OTEL_API,
        "optional_integrations": pkg_status,
    }

    if as_json:
        print(json.dumps(report, indent=2))
        return 0 if sandbox_ok else 1

    print("=== Semantic Harness Doctor ===")
    print(f"Package Version:       {report['version']}")
    print(f"Python Runtime:        {report['python']}")
    print(f"PEP 561 (py.typed):    {'OK' if report['py_typed'] else 'MISSING'}")
    print(f"Hardware:              {hw.device_name} ({hw.accelerator.value.upper()})")
    print(f"Isolated Sandbox:      {'OK' if sandbox_ok else f'FAIL ({sandbox_err})'}")
    print(f"OpenTelemetry Bridge:  {'ENABLED' if HAS_OTEL_API else 'IN-MEMORY ONLY'}")
    print("Integrations:")
    for pkg, present in pkg_status.items():
        mark = "installed" if present else "not installed"
        print(f"  - {pkg:<16} {mark}")
    return 0 if sandbox_ok else 1


def cmd_init(template: str = "step", output: str | None = None) -> int:
    """Generate a starter integration snippet or config."""
    templates: dict[str, str] = {
        "step": '''from pydantic import BaseModel
from semantic_harness import SemanticLayer

layer = SemanticLayer()

class Report(BaseModel):
    region: str
    summary: str

@layer.step(validates=Report, cache=True, shadow_mode=False)
def generate_report(region: str) -> dict:
    # Replace with your LLM call
    return {"region": region, "summary": f"Verified Q4 report for {region}"}

if __name__ == "__main__":
    print(generate_report("Europe"))
    print(generate_report("Europe"))  # 0-token warm hit
''',
        "openai": '''from openai import OpenAI
from semantic_harness import wrap

client = wrap(OpenAI())
# First call hits OpenAI; recurring intents serve at 0 tokens in <1ms!
''',
        "mcp": json.dumps(
            {
                "mcpServers": {
                    "semantic-harness": {
                        "command": "semantic-harness",
                        "args": ["mcp", "serve", "--transport", "stdio"],
                    }
                }
            },
            indent=2,
        ) + "\n",
        "langgraph": '''from semantic_harness import ProceduralMemory, wrap_langgraph_node

memory = ProceduralMemory()

def analyst_node(state: dict) -> dict:
    return {"answer": f"Computed result for {state.get('task')}"}

wrapped_node = wrap_langgraph_node(analyst_node, memory=memory, tenant_id="default")
''',
    }
    content = templates[template]
    if output:
        with open(output, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"Generated '{template}' starter template at {output}")
    else:
        print(content, end="")
    return 0


def cmd_replay(path: str, model: str = "gpt-4o", as_json: bool = False) -> int:
    """Simulate procedural caching & slot-template savings over a JSONL session log."""
    if not os.path.exists(path):
        print(f"Error: Log file not found: {path}", file=sys.stderr)
        return 1

    from semantic_harness.core.tokenomics import ModelPricing

    pricing_map = {
        "gpt-4o": ModelPricing(2.5, 10.0),
        "claude-3-5-sonnet": ModelPricing(3.0, 15.0),
        "gpt-4o-mini": ModelPricing(0.15, 0.60),
    }
    pricing = pricing_map.get(model, ModelPricing(2.5, 10.0))

    memory = ProceduralMemory(enable_fuzzy_search=True)
    total_turns = 0
    cache_hits = 0
    total_tokens = 0
    bypassed_tokens = 0

    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            raw = line.strip()
            if not raw:
                continue
            try:
                rec = json.loads(raw)
            except json.JSONDecodeError:
                continue

            # Support JSONLSessionLog turn/start events OR custom {"intent": ..., "tokens": ...} logs
            intent = None
            if rec.get("type") == "turn/start" and rec.get("data"):
                intent = str(rec["data"])
            elif "intent" in rec:
                intent = str(rec["intent"])
            elif "task" in rec:
                intent = str(rec["task"])
            elif isinstance(rec.get("messages"), list) and rec["messages"]:
                intent = str(rec["messages"][-1].get("content", ""))

            if not intent:
                continue

            total_turns += 1
            tokens = int(rec.get("tokens", max(120, len(intent) // 2 + 200)))
            total_tokens += tokens

            inputs = rec.get("inputs") if isinstance(rec.get("inputs"), dict) else None
            hit, exp = memory.explain_lookup(intent, require_reliable=False, fail_closed=False)
            if hit and exp.is_reused:
                cache_hits += 1
                bypassed_tokens += tokens
            else:
                from semantic_harness.compiler.trace_compiler import (
                    AgentTrace,
                    TraceStep,
                    TrajectoryCompiler,
                )
                if inputs:
                    tc = TrajectoryCompiler()
                    ir = tc.compile(
                        AgentTrace(
                            trace_id=f"rep_{total_turns}",
                            task_intent=intent,
                            inputs=inputs,
                            steps=[TraceStep(id="s0", action_type="transform", code="result = params", output=rec.get("output", {}))],
                            final_output=rec.get("output", {}),
                        )
                    )
                    memory.compile_ir(intent=intent, ir=ir, inputs=inputs, min_success_count=1)
                else:
                    memory.compile(intent=intent, trajectory=rec.get("output", "ok"), min_success_count=1)
                memory.record_success(intent)

    hit_rate = (cache_hits / total_turns * 100.0) if total_turns > 0 else 0.0
    usd_saved = pricing.compute_cost(bypassed_tokens // 2, bypassed_tokens - bypassed_tokens // 2)
    summary = {
        "file": path,
        "model": model,
        "total_turns": total_turns,
        "projected_cache_hits": cache_hits,
        "projected_hit_rate_pct": round(hit_rate, 2),
        "total_tokens": total_tokens,
        "tokens_bypassed": bypassed_tokens,
        "projected_usd_saved": round(usd_saved, 4),
    }

    if as_json:
        print(json.dumps(summary, indent=2))
        return 0

    print("=== Semantic Harness Replay Savings Report ===")
    print(f"Log File:              {path}")
    print(f"Total Turns Analyzed:  {total_turns}")
    print(f"Projected Warm Hits:   {cache_hits} ({hit_rate:.1f}%)")
    print(f"Total Tokens Observed: {total_tokens:,}")
    print(f"Tokens Bypassable:     {bypassed_tokens:,}")
    print(f"Estimated Savings:     ${usd_saved:,.4f} ({model})")
    return 0


def cmd_cache_inspect(path: str) -> int:
    """Inspect procedural memory file."""
    if not os.path.exists(path):
        print(f"Error: Cache file not found: {path}", file=sys.stderr)
        return 1

    memory = ProceduralMemory(persist_path=path)
    entries = memory.get_all()

    print(f"=== Procedural Memory Cache: {path} ===")
    print(f"Total compiled procedures: {len(entries)}")
    for idx, proc in enumerate(entries, 1):
        fp = proc.preconditions.schema_fingerprint or "None"
        print(f"[{idx}] Intent: {proc.intent_text}")
        print(f"    Hits: {proc.hit_count} | Successes: {proc.success_count} | Failures: {proc.failure_count}")
        print(f"    Schema FP:  {fp}")
        if proc.preconditions.tool_signatures:
            print(f"    Tools:      {list(proc.preconditions.tool_signatures.keys())}")
    return 0


def cmd_cache_export(path: str, output: str | None) -> int:
    """Export procedural cache entries."""
    if not os.path.exists(path):
        print(f"Error: Cache file not found: {path}", file=sys.stderr)
        return 1

    memory = ProceduralMemory(persist_path=path)
    entries = memory.get_all()
    serializable = [memory._proc_to_dict(p) for p in entries]

    dumped = json.dumps(serializable, indent=2)
    if output:
        with open(output, "w", encoding="utf-8") as f:
            f.write(dumped)
        print(f"Exported {len(serializable)} entries to {output}")
    else:
        print(dumped)
    return 0


def cmd_metrics() -> int:
    """Export Prometheus metrics to stdout."""
    collector = get_metrics_collector()
    print(collector.export_prometheus(), end="")
    return 0


def cmd_dashboard(port: int = 8080, host: str = "127.0.0.1", open_browser: bool = False, api_key: str | None = None) -> int:
    """Launch live enterprise observability web dashboard."""
    import time

    from semantic_harness.visualization.dashboard import serve_dashboard
    server = serve_dashboard(port=port, host=host, open_browser=open_browser, api_key=api_key)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping dashboard server...")
        server.stop()
    return 0


def cmd_mcp_serve(
    transport: str = "stdio",
    host: str = "127.0.0.1",
    port: int = 8090,
    cache_file: str | None = None,
    api_key: str | None = None,
) -> int:
    """Serve Semantic Harness procedures over MCP stdio or HTTP."""
    from semantic_harness.adapters.mcp import MCPAdapter
    from semantic_harness.adapters.mcp_server import MCPServerRuntime, create_mcp_asgi_app

    adapter = MCPAdapter(server_name="semantic-harness", server_version=__version__)
    runtime = MCPServerRuntime(adapter=adapter)
    if cache_file and os.path.exists(cache_file):
        mem = ProceduralMemory(persist_path=cache_file)
        runtime.expose_procedural_memory(mem)

    if transport == "stdio":
        runtime.serve_stdio()
        return 0

    import uvicorn
    app = create_mcp_asgi_app(runtime=runtime, api_key=api_key)
    uvicorn.run(app, host=host, port=port)
    return 0


def cmd_mcp_proxy(
    cmd: str,
    transport: str = "stdio",
    host: str = "127.0.0.1",
    port: int = 8090,
) -> int:
    """Start transparent MCP guard and caching proxy over an upstream stdio server."""
    from semantic_harness.adapters.mcp_server import (
        MCPProxy,
        MCPServerRuntime,
        SubprocessMCPTransport,
        create_mcp_asgi_app,
    )

    upstream = SubprocessMCPTransport(shlex.split(cmd))
    proxy = MCPProxy(upstream=upstream)
    runtime = MCPServerRuntime(adapter=proxy)
    try:
        if transport == "stdio":
            runtime.serve_stdio()
            return 0
        import uvicorn
        app = create_mcp_asgi_app(runtime=runtime)
        uvicorn.run(app, host=host, port=port)
        return 0
    finally:
        upstream.close()


def cmd_proxy(
    upstream: str = "https://api.openai.com/v1",
    host: str = "127.0.0.1",
    port: int = 8787,
    cache_file: str | None = None,
) -> int:
    """Start OpenAI-compatible HTTP proxy gateway."""
    import uvicorn

    from semantic_harness.integrations.proxy import create_proxy_app

    mem = ProceduralMemory(persist_path=cache_file) if cache_file else ProceduralMemory()
    app = create_proxy_app(upstream_url=upstream, memory=mem)
    uvicorn.run(app, host=host, port=port)
    return 0


def cmd_roi(spend: float, model: str, repetition: float, turns: int) -> int:
    """Calculate and display projected procedural ROI and token savings."""
    rates = {
        "gpt-4o": {"blended": 6.25, "latency": 6.8},
        "claude-3-5-sonnet": {"blended": 9.00, "latency": 7.2},
        "llama-3-3-70b": {"blended": 0.80, "latency": 2.1},
        "deepseek-v3": {"blended": 0.21, "latency": 4.5},
    }
    info = rates.get(model, rates["gpt-4o"])
    net_savings_ratio = repetition * 0.958
    monthly_savings = spend * net_savings_ratio
    annual_savings = monthly_savings * 12.0
    tokens_billed = (spend / info["blended"]) * 1_000_000
    tokens_saved = tokens_billed * repetition
    turns_saved = tokens_saved / (280.0 * max(1, turns * 0.5))
    hours_saved = (turns_saved * info["latency"]) / 3600.0
    break_even = 1.0 + (1.0 / turns)

    print("================================================================")
    print("  SEMANTIC HARNESS — PROCEDURAL COMPILATION TOKEN ROI REPORT    ")
    print("================================================================")
    print(f"  Monthly LLM Spend:        ${spend:,.2f} ({model})")
    print(f"  Task Overlap Rate:        {repetition * 100:.1f}%")
    print(f"  Avg Turns Per Task:       {turns} turns")
    print("----------------------------------------------------------------")
    print(f"  PROJECTED MONTHLY SAVINGS: ${monthly_savings:,.2f} / month")
    print(f"  PROJECTED ANNUAL SAVINGS:  ${annual_savings:,.2f} / year")
    print(f"  Tokens Bypassed / Month:  {tokens_saved:,.0f} tokens")
    print(f"  Latency Saved / Month:    {hours_saved:,.1f} developer hours")
    print(f"  Break-Even Threshold (r*): Turn {break_even:.1f} (Zero-token warm paths)")
    print("================================================================")
    return 0


def main(args: Sequence[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    parsed = parser.parse_args(args)

    if not parsed.command:
        parser.print_help()
        return 0

    if parsed.command == "hardware":
        return cmd_hardware()
    elif parsed.command == "doctor":
        return cmd_doctor(as_json=parsed.json)
    elif parsed.command == "init":
        return cmd_init(template=parsed.template, output=parsed.output)
    elif parsed.command == "replay":
        return cmd_replay(path=parsed.path, model=parsed.model, as_json=parsed.json)
    elif parsed.command == "cache":
        if parsed.cache_command == "inspect":
            return cmd_cache_inspect(parsed.path)
        elif parsed.cache_command == "export":
            return cmd_cache_export(parsed.path, parsed.output)
        else:
            print("Error: Specify a cache subcommand ('inspect' or 'export')", file=sys.stderr)
            return 1
    elif parsed.command == "metrics":
        return cmd_metrics()
    elif parsed.command == "dashboard":
        return cmd_dashboard(port=parsed.port, host=parsed.host, open_browser=parsed.open, api_key=parsed.api_key)
    elif parsed.command == "mcp":
        if parsed.mcp_command == "serve":
            return cmd_mcp_serve(
                transport=parsed.transport,
                host=parsed.host,
                port=parsed.port,
                cache_file=parsed.cache_file,
                api_key=parsed.api_key,
            )
        elif parsed.mcp_command == "proxy":
            return cmd_mcp_proxy(
                cmd=parsed.cmd,
                transport=parsed.transport,
                host=parsed.host,
                port=parsed.port,
            )
        print("Error: Specify an mcp subcommand ('serve' or 'proxy')", file=sys.stderr)
        return 1
    elif parsed.command == "proxy":
        return cmd_proxy(
            upstream=parsed.upstream,
            host=parsed.host,
            port=parsed.port,
            cache_file=parsed.cache_file,
        )
    elif parsed.command == "roi":
        return cmd_roi(
            spend=parsed.spend,
            model=parsed.model,
            repetition=parsed.repetition,
            turns=parsed.turns,
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
