#!/usr/bin/env python3
"""
MCP Server Performance Benchmark

Measures:
1. Server initialization/load time (time to spawn process and list tools)
2. Tool response times for various operations
3. OCI backend call latencies

Usage:
    python performance_benchmark.py

Output:
    - performance_metrics.md - Markdown table with all metrics
    - performance_metrics.json - JSON data for programmatic access
"""
import asyncio
import json
import logging
import os
import statistics
import sys
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# Add path for MCP imports
sys.path.insert(0, str(Path(__file__).parent))

from mcp.client.stdio import stdio_client, StdioServerParameters
from mcp import ClientSession


@dataclass
class ToolMetrics:
    """Metrics for a single tool"""
    name: str
    invocations: int = 0
    total_time_ms: float = 0
    min_time_ms: float = float('inf')
    max_time_ms: float = 0
    avg_time_ms: float = 0
    std_dev_ms: float = 0
    times: List[float] = field(default_factory=list)
    success_count: int = 0
    error_count: int = 0
    last_error: Optional[str] = None

    def add_measurement(self, time_ms: float, success: bool, error: str = None):
        self.invocations += 1
        self.times.append(time_ms)
        self.total_time_ms += time_ms
        self.min_time_ms = min(self.min_time_ms, time_ms)
        self.max_time_ms = max(self.max_time_ms, time_ms)
        if success:
            self.success_count += 1
        else:
            self.error_count += 1
            self.last_error = error

        # Update statistics
        self.avg_time_ms = self.total_time_ms / self.invocations
        if len(self.times) > 1:
            self.std_dev_ms = statistics.stdev(self.times)


@dataclass
class ServerMetrics:
    """Metrics for a single server"""
    name: str
    project: str = ""
    load_time_ms: float = 0
    tools_listing_time_ms: float = 0
    tool_count: int = 0
    tools: Dict[str, ToolMetrics] = field(default_factory=dict)
    total_response_time_ms: float = 0
    avg_response_time_ms: float = 0
    status: str = "unknown"
    error: Optional[str] = None


@dataclass
class BenchmarkResults:
    """Complete benchmark results"""
    timestamp: str
    total_duration_seconds: float = 0
    servers: Dict[str, ServerMetrics] = field(default_factory=dict)
    summary: Dict[str, Any] = field(default_factory=dict)


class PerformanceBenchmark:
    """Performance benchmark for MCP servers"""

    def __init__(self):
        self.mcp_base = Path(__file__).parent.parent
        self.results = BenchmarkResults(timestamp=datetime.now().isoformat())

        # Server configurations
        self.server_configs = {
            "oci-cost": {
                "project": "mcp-oci",
                "module": "mcp_servers.cost.server",
                "tools_to_test": [
                    ("healthcheck", {}),
                    ("doctor", {}),
                    ("cost_by_compartment_daily", {"granularity": "DAILY"}),
                ]
            },
            "oci-compute": {
                "project": "mcp-oci",
                "module": "mcp_servers.compute.server",
                "tools_to_test": [
                    ("healthcheck", {}),
                    ("doctor", {}),
                    ("list_instances", {}),
                ]
            },
            "oci-network": {
                "project": "mcp-oci",
                "module": "mcp_servers.network.server",
                "tools_to_test": [
                    ("healthcheck", {}),
                    ("doctor", {}),
                    ("list_vcns", {}),
                ]
            },
            "oci-security": {
                "project": "mcp-oci",
                "module": "mcp_servers.security.server",
                "tools_to_test": [
                    ("healthcheck", {}),
                    ("doctor", {}),
                ]
            },
            "oci-db": {
                "project": "mcp-oci",
                "module": "mcp_servers.db.server",
                "tools_to_test": [
                    ("healthcheck", {}),
                    ("doctor", {}),
                    ("list_db_systems", {}),
                ]
            },
            "oci-observability": {
                "project": "mcp-oci",
                "module": "mcp_servers.observability.server",
                "tools_to_test": [
                    ("healthcheck", {}),
                    ("doctor", {}),
                ]
            },
            "oci-inventory": {
                "project": "mcp-oci",
                "module": "mcp_servers.inventory.server",
                "tools_to_test": [
                    ("healthcheck", {}),
                    ("doctor", {}),
                ]
            },
            "oci-agents": {
                "project": "mcp-oci",
                "module": "mcp_servers.agents.server",
                "tools_to_test": [
                    ("healthcheck", {}),
                    ("doctor", {}),
                ]
            },
            "oci-blockstorage": {
                "project": "mcp-oci",
                "module": "mcp_servers.blockstorage.server",
                "tools_to_test": [
                    ("healthcheck", {}),
                    ("doctor", {}),
                ]
            },
            "oci-loadbalancer": {
                "project": "mcp-oci",
                "module": "mcp_servers.loadbalancer.server",
                "tools_to_test": [
                    ("healthcheck", {}),
                    ("doctor", {}),
                ]
            },
            "oci-loganalytics": {
                "project": "mcp-oci",
                "module": "mcp_servers.loganalytics",
                "tools_to_test": [
                    ("healthcheck", {}),
                    ("doctor", {}),
                ]
            },
            "oci-unified": {
                "project": "mcp-oci",
                "module": "mcp_servers.unified.server",
                "tools_to_test": [
                    ("healthcheck", {}),
                    ("doctor", {}),
                ]
            },
            "finopsai": {
                "project": "finopsai-mcp",
                "module": "finopsai_mcp.server",
                "tools_to_test": [
                    ("templates", {}),
                ]
            },
            "opsi": {
                "project": "opsi",
                "module": "mcp_oci_opsi",
                "tools_to_test": [
                    ("ping", {}),
                    ("whoami", {}),
                    ("list_oci_profiles", {}),
                ]
            },
        }

    def _get_python_path(self, project: str) -> str:
        """Get Python executable for a project"""
        venv_path = self.mcp_base / project / ".venv311" / "bin" / "python"
        if venv_path.exists():
            return str(venv_path)
        return sys.executable

    async def benchmark_server(self, server_name: str, config: Dict) -> ServerMetrics:
        """Benchmark a single server"""
        metrics = ServerMetrics(
            name=server_name,
            project=config["project"]
        )

        project_path = self.mcp_base / config["project"]
        python_path = self._get_python_path(config["project"])

        params = StdioServerParameters(
            command=python_path,
            args=["-m", config["module"]],
            env={**os.environ, "OCI_PROFILE": os.getenv("OCI_PROFILE", "DEFAULT")},
            cwd=str(project_path)
        )

        logger.info(f"Benchmarking server: {server_name}")

        try:
            # Measure server load time (spawn + initialize + list tools)
            load_start = time.perf_counter()

            async with stdio_client(server=params) as (read, write):
                async with ClientSession(read, write) as session:
                    # Initialize session
                    init_start = time.perf_counter()
                    await asyncio.wait_for(session.initialize(), timeout=30)
                    init_time = (time.perf_counter() - init_start) * 1000

                    # List tools
                    list_start = time.perf_counter()
                    tools_response = await asyncio.wait_for(session.list_tools(), timeout=30)
                    metrics.tools_listing_time_ms = (time.perf_counter() - list_start) * 1000
                    metrics.tool_count = len(tools_response.tools)

                    # Total load time
                    metrics.load_time_ms = (time.perf_counter() - load_start) * 1000
                    metrics.status = "loaded"

                    logger.info(f"  Server loaded in {metrics.load_time_ms:.0f}ms, {metrics.tool_count} tools")

                    # Benchmark each configured tool (run 3 times for averaging)
                    for tool_name, args in config["tools_to_test"]:
                        tool_metrics = ToolMetrics(name=tool_name)

                        for run in range(3):
                            try:
                                start = time.perf_counter()
                                result = await asyncio.wait_for(
                                    session.call_tool(tool_name, args),
                                    timeout=60
                                )
                                elapsed_ms = (time.perf_counter() - start) * 1000
                                tool_metrics.add_measurement(elapsed_ms, success=True)

                            except asyncio.TimeoutError:
                                tool_metrics.add_measurement(60000, success=False, error="Timeout")
                            except Exception as e:
                                elapsed_ms = (time.perf_counter() - start) * 1000
                                tool_metrics.add_measurement(elapsed_ms, success=False, error=str(e))

                        metrics.tools[tool_name] = tool_metrics
                        logger.info(f"    Tool '{tool_name}': avg={tool_metrics.avg_time_ms:.0f}ms, min={tool_metrics.min_time_ms:.0f}ms, max={tool_metrics.max_time_ms:.0f}ms")

                    # Calculate total response time
                    metrics.total_response_time_ms = sum(t.avg_time_ms for t in metrics.tools.values())
                    if metrics.tools:
                        metrics.avg_response_time_ms = metrics.total_response_time_ms / len(metrics.tools)

        except asyncio.TimeoutError:
            metrics.status = "timeout"
            metrics.error = "Server initialization timeout"
            logger.error(f"  Server timeout: {server_name}")
        except Exception as e:
            metrics.status = "error"
            metrics.error = str(e)
            logger.error(f"  Server error: {server_name} - {e}")

        return metrics

    async def run_benchmark(self):
        """Run the complete benchmark"""
        start_time = time.perf_counter()

        print("\n" + "=" * 70)
        print("  MCP SERVER PERFORMANCE BENCHMARK")
        print("=" * 70)
        print(f"  Started: {self.results.timestamp}")
        print(f"  Servers to benchmark: {len(self.server_configs)}")
        print("=" * 70 + "\n")

        for server_name, config in self.server_configs.items():
            metrics = await self.benchmark_server(server_name, config)
            self.results.servers[server_name] = metrics

        self.results.total_duration_seconds = time.perf_counter() - start_time

        # Calculate summary statistics
        loaded_servers = [s for s in self.results.servers.values() if s.status == "loaded"]

        self.results.summary = {
            "total_servers": len(self.server_configs),
            "servers_loaded": len(loaded_servers),
            "servers_failed": len(self.server_configs) - len(loaded_servers),
            "avg_load_time_ms": statistics.mean([s.load_time_ms for s in loaded_servers]) if loaded_servers else 0,
            "min_load_time_ms": min([s.load_time_ms for s in loaded_servers]) if loaded_servers else 0,
            "max_load_time_ms": max([s.load_time_ms for s in loaded_servers]) if loaded_servers else 0,
            "total_tools": sum(s.tool_count for s in loaded_servers),
            "avg_tool_response_ms": statistics.mean([s.avg_response_time_ms for s in loaded_servers if s.avg_response_time_ms > 0]) if loaded_servers else 0,
        }

    def generate_markdown_report(self, filename: str = "performance_metrics.md"):
        """Generate markdown report with tables"""
        lines = [
            "# MCP Server Performance Metrics",
            "",
            f"**Benchmark Date:** {self.results.timestamp}",
            f"**Total Duration:** {self.results.total_duration_seconds:.1f} seconds",
            "",
            "---",
            "",
            "## Summary",
            "",
            "| Metric | Value |",
            "|--------|-------|",
            f"| Servers Benchmarked | {self.results.summary['total_servers']} |",
            f"| Servers Loaded | {self.results.summary['servers_loaded']} |",
            f"| Servers Failed | {self.results.summary['servers_failed']} |",
            f"| Total Tools | {self.results.summary['total_tools']} |",
            f"| Avg Server Load Time | {self.results.summary['avg_load_time_ms']:.0f}ms |",
            f"| Min Server Load Time | {self.results.summary['min_load_time_ms']:.0f}ms |",
            f"| Max Server Load Time | {self.results.summary['max_load_time_ms']:.0f}ms |",
            f"| Avg Tool Response Time | {self.results.summary['avg_tool_response_ms']:.0f}ms |",
            "",
            "---",
            "",
            "## Server Load Times",
            "",
            "| Server | Project | Status | Load Time (ms) | Tools Listing (ms) | Tool Count |",
            "|--------|---------|--------|----------------|-------------------|------------|",
        ]

        for name, metrics in sorted(self.results.servers.items(), key=lambda x: x[1].load_time_ms):
            status_icon = "OK" if metrics.status == "loaded" else "FAIL"
            lines.append(
                f"| {name} | {metrics.project} | {status_icon} | "
                f"{metrics.load_time_ms:.0f} | {metrics.tools_listing_time_ms:.0f} | {metrics.tool_count} |"
            )

        lines.extend([
            "",
            "---",
            "",
            "## Tool Response Times",
            "",
            "| Server | Tool | Avg (ms) | Min (ms) | Max (ms) | Std Dev | Calls | Success | Category |",
            "|--------|------|----------|----------|----------|---------|-------|---------|----------|",
        ])

        for server_name, server_metrics in sorted(self.results.servers.items()):
            for tool_name, tool_metrics in sorted(server_metrics.tools.items(), key=lambda x: x[1].avg_time_ms, reverse=True):
                # Categorize by response time
                if tool_metrics.avg_time_ms < 100:
                    category = "Instant"
                elif tool_metrics.avg_time_ms < 500:
                    category = "Fast"
                elif tool_metrics.avg_time_ms < 1000:
                    category = "Normal"
                elif tool_metrics.avg_time_ms < 3000:
                    category = "Slow"
                else:
                    category = "Very Slow"

                lines.append(
                    f"| {server_name} | {tool_name} | "
                    f"{tool_metrics.avg_time_ms:.0f} | {tool_metrics.min_time_ms:.0f} | "
                    f"{tool_metrics.max_time_ms:.0f} | {tool_metrics.std_dev_ms:.0f} | "
                    f"{tool_metrics.invocations} | {tool_metrics.success_count}/{tool_metrics.invocations} | {category} |"
                )

        # OCI Backend Call Analysis
        lines.extend([
            "",
            "---",
            "",
            "## OCI Backend Call Analysis",
            "",
            "Tools are categorized by whether they make OCI API calls:",
            "",
            "### Tier 1: Instant (No OCI Calls) - Target: <100ms",
            "",
            "| Server | Tool | Avg (ms) | Status |",
            "|--------|------|----------|--------|",
        ])

        tier1_tools = []
        tier2_tools = []
        tier3_tools = []

        for server_name, server_metrics in self.results.servers.items():
            for tool_name, tool_metrics in server_metrics.tools.items():
                tool_info = (server_name, tool_name, tool_metrics)
                if tool_name in ["healthcheck", "doctor", "ping", "templates", "list_oci_profiles"]:
                    tier1_tools.append(tool_info)
                elif tool_name in ["whoami"]:
                    tier2_tools.append(tool_info)
                else:
                    tier3_tools.append(tool_info)

        for server, tool, metrics in sorted(tier1_tools, key=lambda x: x[2].avg_time_ms):
            status = "OK" if metrics.avg_time_ms < 100 else "SLOW"
            lines.append(f"| {server} | {tool} | {metrics.avg_time_ms:.0f} | {status} |")

        lines.extend([
            "",
            "### Tier 2: Config/Cache Calls - Target: <1000ms",
            "",
            "| Server | Tool | Avg (ms) | Status |",
            "|--------|------|----------|--------|",
        ])

        for server, tool, metrics in sorted(tier2_tools, key=lambda x: x[2].avg_time_ms):
            status = "OK" if metrics.avg_time_ms < 1000 else "SLOW"
            lines.append(f"| {server} | {tool} | {metrics.avg_time_ms:.0f} | {status} |")

        lines.extend([
            "",
            "### Tier 3: OCI API Calls - Target: <5000ms",
            "",
            "| Server | Tool | Avg (ms) | Status |",
            "|--------|------|----------|--------|",
        ])

        for server, tool, metrics in sorted(tier3_tools, key=lambda x: x[2].avg_time_ms):
            status = "OK" if metrics.avg_time_ms < 5000 else "SLOW"
            lines.append(f"| {server} | {tool} | {metrics.avg_time_ms:.0f} | {status} |")

        # Recommendations
        lines.extend([
            "",
            "---",
            "",
            "## Performance Recommendations",
            "",
        ])

        # Find slow items
        slow_servers = [(n, m) for n, m in self.results.servers.items() if m.load_time_ms > 2000]
        slow_tools = []
        for sn, sm in self.results.servers.items():
            for tn, tm in sm.tools.items():
                if tm.avg_time_ms > 3000 and tn not in ["list_instances", "list_vcns", "list_db_systems"]:
                    slow_tools.append((sn, tn, tm))

        if slow_servers:
            lines.append("### Slow Server Load Times (>2000ms)")
            lines.append("")
            for name, metrics in slow_servers:
                lines.append(f"- **{name}**: {metrics.load_time_ms:.0f}ms - Consider lazy loading or caching")
            lines.append("")

        if slow_tools:
            lines.append("### Slow Tool Responses (>3000ms)")
            lines.append("")
            for sn, tn, tm in slow_tools:
                lines.append(f"- **{sn}/{tn}**: {tm.avg_time_ms:.0f}ms - Consider caching or pagination")
            lines.append("")

        if not slow_servers and not slow_tools:
            lines.append("All servers and tools are within acceptable performance thresholds.")
            lines.append("")

        # Write to file
        content = "\n".join(lines)
        with open(filename, "w") as f:
            f.write(content)

        logger.info(f"Markdown report saved to: {filename}")
        return filename

    def generate_json_report(self, filename: str = "performance_metrics.json"):
        """Generate JSON report"""
        # Convert dataclasses to dict
        data = {
            "timestamp": self.results.timestamp,
            "total_duration_seconds": self.results.total_duration_seconds,
            "summary": self.results.summary,
            "servers": {}
        }

        for name, metrics in self.results.servers.items():
            server_data = {
                "name": metrics.name,
                "project": metrics.project,
                "status": metrics.status,
                "load_time_ms": metrics.load_time_ms,
                "tools_listing_time_ms": metrics.tools_listing_time_ms,
                "tool_count": metrics.tool_count,
                "total_response_time_ms": metrics.total_response_time_ms,
                "avg_response_time_ms": metrics.avg_response_time_ms,
                "error": metrics.error,
                "tools": {}
            }

            for tool_name, tool_metrics in metrics.tools.items():
                server_data["tools"][tool_name] = {
                    "name": tool_metrics.name,
                    "invocations": tool_metrics.invocations,
                    "avg_time_ms": tool_metrics.avg_time_ms,
                    "min_time_ms": tool_metrics.min_time_ms if tool_metrics.min_time_ms != float('inf') else None,
                    "max_time_ms": tool_metrics.max_time_ms,
                    "std_dev_ms": tool_metrics.std_dev_ms,
                    "success_count": tool_metrics.success_count,
                    "error_count": tool_metrics.error_count,
                    "last_error": tool_metrics.last_error,
                }

            data["servers"][name] = server_data

        with open(filename, "w") as f:
            json.dump(data, f, indent=2)

        logger.info(f"JSON report saved to: {filename}")
        return filename

    def print_summary(self):
        """Print summary to console"""
        print("\n" + "=" * 70)
        print("  PERFORMANCE BENCHMARK SUMMARY")
        print("=" * 70)
        print(f"  Total Duration: {self.results.total_duration_seconds:.1f} seconds")
        print(f"  Servers Benchmarked: {self.results.summary['total_servers']}")
        print(f"  Servers Loaded: {self.results.summary['servers_loaded']}")
        print(f"  Total Tools: {self.results.summary['total_tools']}")
        print("-" * 70)
        print(f"  Avg Server Load Time: {self.results.summary['avg_load_time_ms']:.0f}ms")
        print(f"  Min Server Load Time: {self.results.summary['min_load_time_ms']:.0f}ms")
        print(f"  Max Server Load Time: {self.results.summary['max_load_time_ms']:.0f}ms")
        print(f"  Avg Tool Response Time: {self.results.summary['avg_tool_response_ms']:.0f}ms")
        print("=" * 70 + "\n")


async def main():
    benchmark = PerformanceBenchmark()
    await benchmark.run_benchmark()

    benchmark.print_summary()
    benchmark.generate_markdown_report()
    benchmark.generate_json_report()

    print("\nReports generated:")
    print("  - performance_metrics.md")
    print("  - performance_metrics.json")


if __name__ == "__main__":
    asyncio.run(main())
