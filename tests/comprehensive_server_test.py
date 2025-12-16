#!/usr/bin/env python
"""
Comprehensive MCP Server Regression Test

Tests all MCP servers, their tools, and Oracle GenAI Agent integration.
Generates a detailed report with missing features and issues.
"""
import asyncio
import json
import time
from datetime import datetime
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import httpx

GATEWAY_URL = "http://localhost:8080"


@dataclass
class ToolTestResult:
    """Result of testing a single tool"""
    tool_name: str
    success: bool
    response_time_ms: float
    result: Any = None
    error: Optional[str] = None


@dataclass
class ServerTestResult:
    """Result of testing a server"""
    server_name: str
    connected: bool
    tools_count: int
    tools: List[Dict[str, Any]] = field(default_factory=list)
    tool_tests: List[ToolTestResult] = field(default_factory=list)
    issues: List[str] = field(default_factory=list)
    missing_features: List[str] = field(default_factory=list)
    connection_time_ms: float = 0
    error: Optional[str] = None


@dataclass
class AgentTestResult:
    """Result of testing Oracle GenAI Agent"""
    connected: bool
    agent_endpoint_id: Optional[str] = None
    agent_id: Optional[str] = None
    session_created: bool = False
    chat_response: bool = False
    tool_invocations: int = 0
    issues: List[str] = field(default_factory=list)
    error: Optional[str] = None


class ComprehensiveServerTester:
    """Comprehensive tester for all MCP servers"""

    # Expected tools per server (minimum required)
    EXPECTED_TOOLS = {
        "oci-cost": ["healthcheck", "doctor", "cost_by_compartment_daily", "cost_by_service_daily"],
        "oci-compute": ["healthcheck", "doctor", "list_instances"],
        "oci-network": ["healthcheck", "doctor", "list_vcns"],
        "oci-security": ["healthcheck", "doctor"],
        "oci-db": ["healthcheck", "doctor", "list_db_systems"],
        "oci-observability": ["healthcheck", "doctor"],
        "oci-inventory": ["healthcheck", "doctor"],
        "oci-agents": ["healthcheck", "doctor"],
        "oci-blockstorage": ["healthcheck", "doctor"],
        "oci-loadbalancer": ["healthcheck", "doctor"],
        "oci-loganalytics": ["healthcheck", "doctor"],
        "oci-unified": ["healthcheck", "doctor"],
        "finopsai": ["templates", "get_skills"],
        "opsi": ["ping", "whoami", "list_oci_profiles"],
    }

    # Required tool categories per server type
    REQUIRED_CATEGORIES = {
        "oci-cost": ["cost_analysis", "budget", "usage"],
        "oci-compute": ["instance_management", "monitoring"],
        "oci-network": ["vcn_management", "security_lists"],
        "oci-security": ["iam", "policies", "users"],
        "oci-db": ["database_management", "adb"],
    }

    def __init__(self):
        self.results: List[ServerTestResult] = []
        self.agent_result: Optional[AgentTestResult] = None
        self.gateway_url = GATEWAY_URL

    async def test_all_servers(self) -> List[ServerTestResult]:
        """Test all MCP servers"""
        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            # Get list of servers
            response = await client.get("/health")
            health = response.json()
            servers = health.get("servers", [])

            print(f"\n{'='*70}")
            print(f"COMPREHENSIVE MCP SERVER REGRESSION TEST")
            print(f"{'='*70}")
            print(f"Testing {len(servers)} servers...")
            print()

            for server in servers:
                result = await self._test_server(client, server)
                self.results.append(result)

            return self.results

    async def _test_server(self, client: httpx.AsyncClient, server_name: str) -> ServerTestResult:
        """Test a single server"""
        print(f"\n[{server_name}] Testing...")
        result = ServerTestResult(server_name=server_name, connected=False, tools_count=0)

        try:
            # 1. Test connection by listing tools
            start = time.time()
            response = await client.get(f"/servers/{server_name}/tools")
            result.connection_time_ms = (time.time() - start) * 1000

            if response.status_code == 200:
                result.connected = True
                data = response.json()
                result.tools = data.get("tools", [])
                result.tools_count = len(result.tools)
                print(f"    Connected: {result.tools_count} tools in {result.connection_time_ms:.0f}ms")

                # 2. Check for expected tools
                tool_names = [t.get("name", "") for t in result.tools]
                expected = self.EXPECTED_TOOLS.get(server_name, ["healthcheck", "doctor"])
                for expected_tool in expected:
                    if expected_tool not in tool_names:
                        result.missing_features.append(f"Missing expected tool: {expected_tool}")

                # 3. Test healthcheck/doctor tools
                for tool_name in ["healthcheck", "doctor", "ping"]:
                    if tool_name in tool_names:
                        tool_result = await self._test_tool(client, server_name, tool_name)
                        result.tool_tests.append(tool_result)
                        if not tool_result.success:
                            result.issues.append(f"Tool '{tool_name}' failed: {tool_result.error}")

                # 4. Check for empty descriptions
                for tool in result.tools:
                    if not tool.get("description"):
                        result.issues.append(f"Tool '{tool.get('name')}' has no description")

            else:
                result.error = f"HTTP {response.status_code}: {response.text}"
                result.issues.append(f"Failed to connect: {result.error}")

        except Exception as e:
            result.error = str(e)
            result.issues.append(f"Connection error: {e}")
            print(f"    ERROR: {e}")

        # Print summary for server
        status = "OK" if result.connected and not result.issues else "ISSUES"
        print(f"    Status: {status}")
        if result.issues:
            for issue in result.issues[:3]:
                print(f"      - {issue}")

        return result

    async def _test_tool(
        self, client: httpx.AsyncClient, server_name: str, tool_name: str
    ) -> ToolTestResult:
        """Test a single tool"""
        start = time.time()
        try:
            response = await client.post(
                f"/servers/{server_name}/tools/{tool_name}",
                json={"arguments": {}}
            )
            elapsed = (time.time() - start) * 1000

            if response.status_code == 200:
                data = response.json()
                if data.get("success"):
                    return ToolTestResult(
                        tool_name=tool_name,
                        success=True,
                        response_time_ms=elapsed,
                        result=data.get("result", "")[:200]  # Truncate
                    )
                else:
                    return ToolTestResult(
                        tool_name=tool_name,
                        success=False,
                        response_time_ms=elapsed,
                        error=data.get("error", "Unknown error")
                    )
            else:
                return ToolTestResult(
                    tool_name=tool_name,
                    success=False,
                    response_time_ms=elapsed,
                    error=f"HTTP {response.status_code}"
                )
        except Exception as e:
            return ToolTestResult(
                tool_name=tool_name,
                success=False,
                response_time_ms=(time.time() - start) * 1000,
                error=str(e)
            )

    async def test_oracle_agent(self) -> AgentTestResult:
        """Test Oracle GenAI Agent integration"""
        import os

        result = AgentTestResult(connected=False)

        endpoint_id = os.getenv("FINOPS_AGENT_ENDPOINT_ID")
        agent_id = os.getenv("FINOPS_AGENT_ID")

        if not endpoint_id:
            result.issues.append("FINOPS_AGENT_ENDPOINT_ID not set")
            result.error = "Agent endpoint not configured"
            return result

        result.agent_endpoint_id = endpoint_id
        result.agent_id = agent_id

        try:
            # Try to import and initialize OCI client
            import oci
            from oci.generative_ai_agent_runtime import GenerativeAiAgentRuntimeClient

            profile = os.getenv("OCI_PROFILE", "DEFAULT")
            oci_config = oci.config.from_file(profile_name=profile)

            signer = oci.signer.Signer(
                tenancy=oci_config["tenancy"],
                user=oci_config["user"],
                fingerprint=oci_config["fingerprint"],
                private_key_file_location=oci_config["key_file"],
                pass_phrase=oci_config.get("pass_phrase"),
            )

            client = GenerativeAiAgentRuntimeClient(config=oci_config, signer=signer)
            region = os.getenv("OCI_REGION", "us-phoenix-1")
            client.base_client.set_region(region)

            result.connected = True
            print(f"\n[Oracle GenAI Agent] Connected to region: {region}")

            # Try to create a session
            from oci.generative_ai_agent_runtime.models import CreateSessionDetails

            session_details = CreateSessionDetails(
                display_name=f"mcp-regression-test-{datetime.now().strftime('%Y%m%d-%H%M%S')}",
                description="MCP Regression Test Session"
            )

            session_response = client.create_session(
                agent_endpoint_id=endpoint_id,
                create_session_details=session_details
            )

            result.session_created = True
            session_id = session_response.data.id
            print(f"    Session created: {session_id}")

            # Try a simple chat
            from oci.generative_ai_agent_runtime.models import ChatDetails

            chat_details = ChatDetails(
                user_message="What tools are available?",
                should_stream=False
            )

            chat_response = client.chat(
                agent_endpoint_id=endpoint_id,
                session_id=session_id,
                chat_details=chat_details
            )

            result.chat_response = True
            print(f"    Chat response received")

            # Check for tool invocations in trace
            if chat_response.data.trace:
                traces = chat_response.data.trace
                if isinstance(traces, list):
                    for trace in traces:
                        if hasattr(trace, 'tool_invocation_trace') and trace.tool_invocation_trace:
                            result.tool_invocations += len(trace.tool_invocation_trace)

            print(f"    Tool invocations: {result.tool_invocations}")

        except ImportError as e:
            result.issues.append(f"OCI SDK not available: {e}")
            result.error = str(e)
        except Exception as e:
            result.issues.append(f"Agent connection failed: {e}")
            result.error = str(e)
            print(f"    ERROR: {e}")

        return result

    def generate_report(self) -> str:
        """Generate comprehensive test report"""
        lines = [
            "# MCP Server Comprehensive Test Report",
            "",
            f"**Generated:** {datetime.now().isoformat()}",
            f"**Gateway:** {self.gateway_url}",
            "",
            "---",
            "",
            "## Executive Summary",
            "",
        ]

        # Summary stats
        total_servers = len(self.results)
        connected = sum(1 for r in self.results if r.connected)
        total_tools = sum(r.tools_count for r in self.results)
        servers_with_issues = sum(1 for r in self.results if r.issues)
        total_issues = sum(len(r.issues) for r in self.results)
        total_missing = sum(len(r.missing_features) for r in self.results)

        lines.extend([
            f"| Metric | Value |",
            f"|--------|-------|",
            f"| Servers Tested | {total_servers} |",
            f"| Servers Connected | {connected} |",
            f"| Total Tools Discovered | {total_tools} |",
            f"| Servers with Issues | {servers_with_issues} |",
            f"| Total Issues | {total_issues} |",
            f"| Missing Features | {total_missing} |",
            "",
        ])

        # Oracle Agent status
        if self.agent_result:
            lines.extend([
                "## Oracle GenAI Agent Integration",
                "",
                f"| Metric | Status |",
                f"|--------|--------|",
                f"| Connection | {'Connected' if self.agent_result.connected else 'Failed'} |",
                f"| Endpoint ID | {self.agent_result.agent_endpoint_id or 'Not configured'} |",
                f"| Session Created | {'Yes' if self.agent_result.session_created else 'No'} |",
                f"| Chat Response | {'Yes' if self.agent_result.chat_response else 'No'} |",
                f"| Tool Invocations | {self.agent_result.tool_invocations} |",
                "",
            ])
            if self.agent_result.issues:
                lines.append("**Agent Issues:**")
                for issue in self.agent_result.issues:
                    lines.append(f"- {issue}")
                lines.append("")

        # Server details
        lines.extend([
            "---",
            "",
            "## Server Details",
            "",
        ])

        for result in sorted(self.results, key=lambda x: x.server_name):
            status = "OK" if result.connected and not result.issues else "ISSUES"
            icon = "OK" if status == "OK" else "WARN"

            lines.extend([
                f"### {result.server_name} [{icon}]",
                "",
                f"- **Status:** {'Connected' if result.connected else 'Failed'}",
                f"- **Tools:** {result.tools_count}",
                f"- **Connection Time:** {result.connection_time_ms:.0f}ms",
                "",
            ])

            # Tool list
            if result.tools:
                lines.append("**Available Tools:**")
                for tool in sorted(result.tools, key=lambda x: x.get("name", "")):
                    name = tool.get("name", "unknown")
                    desc = tool.get("description", "No description")[:60]
                    lines.append(f"- `{name}`: {desc}")
                lines.append("")

            # Tool test results
            if result.tool_tests:
                lines.append("**Tool Tests:**")
                for test in result.tool_tests:
                    status = "PASS" if test.success else "FAIL"
                    lines.append(f"- `{test.tool_name}`: {status} ({test.response_time_ms:.0f}ms)")
                lines.append("")

            # Issues
            if result.issues:
                lines.append("**Issues:**")
                for issue in result.issues:
                    lines.append(f"- {issue}")
                lines.append("")

            # Missing features
            if result.missing_features:
                lines.append("**Missing Features:**")
                for feature in result.missing_features:
                    lines.append(f"- {feature}")
                lines.append("")

        # Missing Features Summary
        all_missing = []
        for result in self.results:
            for feature in result.missing_features:
                all_missing.append(f"{result.server_name}: {feature}")

        if all_missing:
            lines.extend([
                "---",
                "",
                "## Missing Features Summary",
                "",
            ])
            for missing in all_missing:
                lines.append(f"- {missing}")
            lines.append("")

        # All Issues Summary
        all_issues = []
        for result in self.results:
            for issue in result.issues:
                all_issues.append(f"{result.server_name}: {issue}")

        if all_issues:
            lines.extend([
                "---",
                "",
                "## All Issues Summary",
                "",
            ])
            for issue in all_issues:
                lines.append(f"- {issue}")
            lines.append("")

        # Recommendations
        lines.extend([
            "---",
            "",
            "## Recommendations",
            "",
        ])

        recommendations = []

        # Check for servers without healthcheck
        for result in self.results:
            tool_names = [t.get("name", "") for t in result.tools]
            if "healthcheck" not in tool_names:
                recommendations.append(f"Add `healthcheck` tool to {result.server_name}")
            if "doctor" not in tool_names:
                recommendations.append(f"Add `doctor` diagnostic tool to {result.server_name}")

        # Check for slow connections
        slow_servers = [r for r in self.results if r.connection_time_ms > 2000]
        for r in slow_servers:
            recommendations.append(f"Optimize {r.server_name} startup time ({r.connection_time_ms:.0f}ms)")

        # Check for empty tool descriptions
        for result in self.results:
            for tool in result.tools:
                if not tool.get("description"):
                    recommendations.append(f"Add description to {result.server_name}/{tool.get('name')}")

        if not recommendations:
            recommendations.append("All servers meet baseline requirements")

        for rec in recommendations[:20]:  # Limit to 20
            lines.append(f"1. {rec}")

        return "\n".join(lines)


async def main():
    """Main test function"""
    tester = ComprehensiveServerTester()

    # Test all servers
    await tester.test_all_servers()

    # Test Oracle Agent
    print(f"\n{'='*70}")
    print("TESTING ORACLE GENAI AGENT INTEGRATION")
    print(f"{'='*70}")
    tester.agent_result = await tester.test_oracle_agent()

    # Generate report
    report = tester.generate_report()

    # Save report
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = f"comprehensive_test_report_{timestamp}.md"
    with open(report_path, "w") as f:
        f.write(report)

    print(f"\n{'='*70}")
    print(f"Report saved to: {report_path}")
    print(f"{'='*70}")

    # Also save JSON
    json_data = {
        "timestamp": datetime.now().isoformat(),
        "servers": [
            {
                "name": r.server_name,
                "connected": r.connected,
                "tools_count": r.tools_count,
                "tools": [t.get("name") for t in r.tools],
                "issues": r.issues,
                "missing_features": r.missing_features,
                "connection_time_ms": r.connection_time_ms
            }
            for r in tester.results
        ],
        "agent": {
            "connected": tester.agent_result.connected if tester.agent_result else False,
            "session_created": tester.agent_result.session_created if tester.agent_result else False,
            "issues": tester.agent_result.issues if tester.agent_result else []
        } if tester.agent_result else None
    }

    json_path = f"comprehensive_test_report_{timestamp}.json"
    with open(json_path, "w") as f:
        json.dump(json_data, f, indent=2)

    print(f"JSON saved to: {json_path}")

    # Print summary
    print(f"\n{'='*70}")
    print("SUMMARY")
    print(f"{'='*70}")
    connected = sum(1 for r in tester.results if r.connected)
    total_tools = sum(r.tools_count for r in tester.results)
    issues = sum(len(r.issues) for r in tester.results)
    print(f"Servers: {connected}/{len(tester.results)} connected")
    print(f"Tools: {total_tools} discovered")
    print(f"Issues: {issues}")
    if tester.agent_result:
        print(f"Oracle Agent: {'Connected' if tester.agent_result.connected else 'Not connected'}")


if __name__ == "__main__":
    asyncio.run(main())
