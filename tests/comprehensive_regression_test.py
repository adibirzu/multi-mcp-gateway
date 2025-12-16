#!/usr/bin/env python3
"""
Comprehensive MCP Server Regression Test Suite

This script performs extensive testing across all MCP servers, tools, and skills
to validate the entire infrastructure is working correctly.

Usage:
    python comprehensive_regression_test.py

Prerequisites:
    - MCP HTTP Gateway running on localhost:8080
    - OCI credentials configured
"""
import asyncio
import json
import logging
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any, Optional
from enum import Enum

import httpx

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


class TestStatus(Enum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    ERROR = "ERROR"


@dataclass
class TestResult:
    """Individual test result"""
    name: str
    status: TestStatus
    duration_ms: float
    message: str = ""
    details: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


@dataclass
class ServerTestResults:
    """Test results for a single server"""
    server_name: str
    connectivity: TestStatus = TestStatus.SKIPPED
    tools_listing: TestStatus = TestStatus.SKIPPED
    tool_count: int = 0
    tools: List[str] = field(default_factory=list)
    tool_tests: Dict[str, TestResult] = field(default_factory=dict)
    resource_tests: Dict[str, TestResult] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)


@dataclass
class RegressionReport:
    """Complete regression test report"""
    start_time: datetime
    end_time: Optional[datetime] = None
    gateway_status: str = "UNKNOWN"
    total_servers: int = 0
    servers_passed: int = 0
    servers_failed: int = 0
    total_tools: int = 0
    tools_passed: int = 0
    tools_failed: int = 0
    server_results: Dict[str, ServerTestResults] = field(default_factory=dict)
    skill_tests: Dict[str, TestResult] = field(default_factory=dict)


class ComprehensiveRegressionTester:
    """Comprehensive regression tester for MCP infrastructure"""

    def __init__(self, gateway_url: str = "http://localhost:8080"):
        self.gateway_url = gateway_url
        self.client = httpx.Client(base_url=gateway_url, timeout=120.0)
        self.async_client = httpx.AsyncClient(base_url=gateway_url, timeout=120.0)
        self.report = RegressionReport(start_time=datetime.now())

        # Servers to test
        self.servers = [
            "oci-cost",
            "oci-compute",
            "oci-network",
            "oci-security",
            "oci-db",
            "oci-observability",
            "oci-inventory",
            "oci-agents",
            "oci-blockstorage",
            "oci-loadbalancer",
            "oci-loganalytics",
            "oci-unified",
            "finopsai",
            "opsi",
        ]

        # Tools that should be tested for each server type
        self.server_test_tools = {
            "oci-cost": ["healthcheck", "doctor", "cost_by_compartment_daily"],
            "oci-compute": ["healthcheck", "doctor", "list_instances"],
            "oci-network": ["healthcheck", "doctor", "list_vcns"],
            "oci-security": ["healthcheck", "doctor", "describe_security_posture"],
            "oci-db": ["healthcheck", "doctor", "list_db_systems"],
            "oci-observability": ["healthcheck", "doctor"],
            "oci-inventory": ["healthcheck", "doctor"],
            "oci-agents": ["healthcheck", "doctor"],
            "oci-blockstorage": ["healthcheck", "doctor"],
            "oci-loadbalancer": ["healthcheck", "doctor"],
            "oci-loganalytics": ["healthcheck", "doctor"],
            "oci-unified": ["healthcheck", "doctor"],
            "finopsai": ["templates"],
            "opsi": ["ping", "whoami", "list_oci_profiles"],
        }

    def _print_header(self, title: str):
        """Print a formatted header"""
        print("\n" + "=" * 70)
        print(f"  {title}")
        print("=" * 70)

    def _print_section(self, title: str):
        """Print a section header"""
        print(f"\n--- {title} ---")

    def test_gateway_health(self) -> bool:
        """Test gateway health endpoint"""
        self._print_section("Testing Gateway Health")
        try:
            response = self.client.get("/health")
            response.raise_for_status()
            data = response.json()

            if data.get("status") == "healthy":
                self.report.gateway_status = "HEALTHY"
                self.report.total_servers = data.get("servers_configured", 0)
                print(f"  [PASS] Gateway healthy - {self.report.total_servers} servers configured")
                print(f"         Servers: {', '.join(data.get('servers', []))}")
                return True
            else:
                self.report.gateway_status = "UNHEALTHY"
                print(f"  [FAIL] Gateway not healthy: {data}")
                return False
        except Exception as e:
            self.report.gateway_status = f"ERROR: {str(e)}"
            print(f"  [ERROR] Gateway health check failed: {e}")
            return False

    def test_server_connectivity(self, server_name: str) -> ServerTestResults:
        """Test connectivity to a specific server"""
        results = ServerTestResults(server_name=server_name)

        try:
            # Test getting server info
            response = self.client.get(f"/servers/{server_name}")
            if response.status_code == 200:
                results.connectivity = TestStatus.PASSED
            else:
                results.connectivity = TestStatus.FAILED
                results.errors.append(f"Server info returned {response.status_code}")
        except Exception as e:
            results.connectivity = TestStatus.ERROR
            results.errors.append(f"Connectivity error: {str(e)}")

        return results

    def test_server_tools_listing(self, server_name: str, results: ServerTestResults) -> ServerTestResults:
        """Test listing tools for a server"""
        try:
            start_time = time.time()
            response = self.client.get(f"/servers/{server_name}/tools")
            duration = (time.time() - start_time) * 1000

            if response.status_code == 200:
                data = response.json()
                results.tools_listing = TestStatus.PASSED
                results.tool_count = data.get("tool_count", 0)
                results.tools = [t["name"] for t in data.get("tools", [])]
            else:
                results.tools_listing = TestStatus.FAILED
                results.errors.append(f"Tools listing returned {response.status_code}: {response.text[:200]}")
        except Exception as e:
            results.tools_listing = TestStatus.ERROR
            results.errors.append(f"Tools listing error: {str(e)}")

        return results

    def test_tool_invocation(
        self,
        server_name: str,
        tool_name: str,
        arguments: Dict[str, Any] = None
    ) -> TestResult:
        """Test invoking a specific tool"""
        arguments = arguments or {}
        start_time = time.time()

        try:
            response = self.client.post(
                f"/servers/{server_name}/tools/{tool_name}",
                json={"arguments": arguments},
                timeout=60.0
            )
            duration = (time.time() - start_time) * 1000

            data = response.json()

            if response.status_code == 200 and data.get("success"):
                result_preview = str(data.get("result", ""))[:200]
                return TestResult(
                    name=f"{server_name}/{tool_name}",
                    status=TestStatus.PASSED,
                    duration_ms=duration,
                    message="Tool executed successfully",
                    details={"result_preview": result_preview}
                )
            else:
                return TestResult(
                    name=f"{server_name}/{tool_name}",
                    status=TestStatus.FAILED,
                    duration_ms=duration,
                    message=f"Tool failed: {data.get('error', 'Unknown error')}",
                    error=data.get("error")
                )
        except httpx.TimeoutException:
            duration = (time.time() - start_time) * 1000
            return TestResult(
                name=f"{server_name}/{tool_name}",
                status=TestStatus.ERROR,
                duration_ms=duration,
                message="Tool invocation timed out",
                error="Timeout"
            )
        except Exception as e:
            duration = (time.time() - start_time) * 1000
            return TestResult(
                name=f"{server_name}/{tool_name}",
                status=TestStatus.ERROR,
                duration_ms=duration,
                message=f"Error: {str(e)}",
                error=str(e)
            )

    def run_server_tests(self, server_name: str) -> ServerTestResults:
        """Run all tests for a single server"""
        print(f"\n  Testing: {server_name}")

        # Test connectivity
        results = self.test_server_connectivity(server_name)

        if results.connectivity != TestStatus.PASSED:
            print(f"    [FAIL] Connectivity: {results.errors}")
            return results

        print(f"    [PASS] Connectivity")

        # Test tools listing
        results = self.test_server_tools_listing(server_name, results)

        if results.tools_listing == TestStatus.PASSED:
            print(f"    [PASS] Tools listing: {results.tool_count} tools found")
        else:
            print(f"    [FAIL] Tools listing: {results.errors}")

        # Test specific tools
        test_tools = self.server_test_tools.get(server_name, ["healthcheck", "doctor"])

        for tool_name in test_tools:
            if tool_name in results.tools or tool_name in ["healthcheck", "doctor"]:
                tool_result = self.test_tool_invocation(server_name, tool_name)
                results.tool_tests[tool_name] = tool_result

                if tool_result.status == TestStatus.PASSED:
                    print(f"    [PASS] Tool '{tool_name}' ({tool_result.duration_ms:.0f}ms)")
                elif tool_result.status == TestStatus.FAILED:
                    print(f"    [FAIL] Tool '{tool_name}': {tool_result.message}")
                else:
                    print(f"    [ERROR] Tool '{tool_name}': {tool_result.error}")

        return results

    def run_all_server_tests(self):
        """Run tests for all configured servers"""
        self._print_header("MCP SERVER TESTS")

        for server_name in self.servers:
            results = self.run_server_tests(server_name)
            self.report.server_results[server_name] = results

            # Update counts
            if results.connectivity == TestStatus.PASSED and results.tools_listing == TestStatus.PASSED:
                self.report.servers_passed += 1
            else:
                self.report.servers_failed += 1

            self.report.total_tools += results.tool_count

            for tool_result in results.tool_tests.values():
                if tool_result.status == TestStatus.PASSED:
                    self.report.tools_passed += 1
                else:
                    self.report.tools_failed += 1

    def run_skill_tests(self):
        """Run tests for skills"""
        self._print_header("SKILL TESTS")

        # Test mcp-oci skills
        skill_servers = {
            "oci-cost": ["healthcheck", "doctor"],
            "oci-compute": ["healthcheck", "doctor"],
        }

        for server, skills in skill_servers.items():
            self._print_section(f"Skills for {server}")
            for skill_name in skills:
                result = self.test_tool_invocation(server, skill_name)
                self.report.skill_tests[f"{server}/{skill_name}"] = result

                if result.status == TestStatus.PASSED:
                    print(f"  [PASS] {skill_name} ({result.duration_ms:.0f}ms)")
                else:
                    print(f"  [FAIL] {skill_name}: {result.message}")

    def generate_report(self) -> str:
        """Generate comprehensive test report"""
        self.report.end_time = datetime.now()
        duration = (self.report.end_time - self.report.start_time).total_seconds()

        report_lines = [
            "",
            "=" * 70,
            "  MCP COMPREHENSIVE REGRESSION TEST REPORT",
            "=" * 70,
            "",
            f"  Report Generated: {self.report.end_time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"  Test Duration: {duration:.1f} seconds",
            f"  Gateway URL: {self.gateway_url}",
            f"  Gateway Status: {self.report.gateway_status}",
            "",
            "-" * 70,
            "  SUMMARY",
            "-" * 70,
            "",
            f"  Total Servers Configured: {self.report.total_servers}",
            f"  Servers Tested: {len(self.report.server_results)}",
            f"  Servers Passed: {self.report.servers_passed}",
            f"  Servers Failed: {self.report.servers_failed}",
            "",
            f"  Total Tools Found: {self.report.total_tools}",
            f"  Tools Tested (Passed): {self.report.tools_passed}",
            f"  Tools Tested (Failed): {self.report.tools_failed}",
            "",
            "-" * 70,
            "  SERVER DETAILS",
            "-" * 70,
        ]

        for server_name, results in self.report.server_results.items():
            status_icon = "[PASS]" if results.connectivity == TestStatus.PASSED else "[FAIL]"
            report_lines.extend([
                "",
                f"  {status_icon} {server_name}",
                f"       Connectivity: {results.connectivity.value}",
                f"       Tools Listing: {results.tools_listing.value}",
                f"       Tools Count: {results.tool_count}",
            ])

            if results.tool_tests:
                report_lines.append(f"       Tool Tests:")
                for tool_name, tool_result in results.tool_tests.items():
                    icon = "[PASS]" if tool_result.status == TestStatus.PASSED else "[FAIL]"
                    report_lines.append(
                        f"         {icon} {tool_name}: {tool_result.status.value} ({tool_result.duration_ms:.0f}ms)"
                    )
                    if tool_result.error:
                        report_lines.append(f"              Error: {tool_result.error[:100]}")

            if results.errors:
                report_lines.append(f"       Errors:")
                for error in results.errors:
                    report_lines.append(f"         - {error[:100]}")

        # Failed servers summary
        failed_servers = [
            name for name, r in self.report.server_results.items()
            if r.connectivity != TestStatus.PASSED or r.tools_listing != TestStatus.PASSED
        ]

        if failed_servers:
            report_lines.extend([
                "",
                "-" * 70,
                "  FAILED SERVERS (NEED ATTENTION)",
                "-" * 70,
                "",
            ])
            for server in failed_servers:
                results = self.report.server_results[server]
                report_lines.append(f"  - {server}:")
                for error in results.errors:
                    report_lines.append(f"      {error}")

        # Failed tools summary
        failed_tools = []
        for server_name, results in self.report.server_results.items():
            for tool_name, tool_result in results.tool_tests.items():
                if tool_result.status != TestStatus.PASSED:
                    failed_tools.append(f"{server_name}/{tool_name}: {tool_result.message}")

        if failed_tools:
            report_lines.extend([
                "",
                "-" * 70,
                "  FAILED TOOLS (NEED ATTENTION)",
                "-" * 70,
                "",
            ])
            for tool in failed_tools:
                report_lines.append(f"  - {tool}")

        report_lines.extend([
            "",
            "=" * 70,
            "  END OF REPORT",
            "=" * 70,
            "",
        ])

        return "\n".join(report_lines)

    def save_report(self, filename: str = None):
        """Save report to file"""
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"regression_report_{timestamp}.txt"

        report_text = self.generate_report()

        with open(filename, "w") as f:
            f.write(report_text)

        print(f"\nReport saved to: {filename}")
        return filename

    def save_json_report(self, filename: str = None):
        """Save report in JSON format"""
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"regression_report_{timestamp}.json"

        report_data = {
            "start_time": self.report.start_time.isoformat(),
            "end_time": self.report.end_time.isoformat() if self.report.end_time else None,
            "gateway_url": self.gateway_url,
            "gateway_status": self.report.gateway_status,
            "summary": {
                "total_servers": self.report.total_servers,
                "servers_passed": self.report.servers_passed,
                "servers_failed": self.report.servers_failed,
                "total_tools": self.report.total_tools,
                "tools_passed": self.report.tools_passed,
                "tools_failed": self.report.tools_failed,
            },
            "servers": {}
        }

        for server_name, results in self.report.server_results.items():
            server_data = {
                "connectivity": results.connectivity.value,
                "tools_listing": results.tools_listing.value,
                "tool_count": results.tool_count,
                "tools": results.tools,
                "tool_tests": {
                    name: {
                        "status": r.status.value,
                        "duration_ms": r.duration_ms,
                        "message": r.message,
                        "error": r.error,
                    }
                    for name, r in results.tool_tests.items()
                },
                "errors": results.errors,
            }
            report_data["servers"][server_name] = server_data

        with open(filename, "w") as f:
            json.dump(report_data, f, indent=2)

        print(f"JSON report saved to: {filename}")
        return filename

    def run_full_regression(self):
        """Run the complete regression test suite"""
        self._print_header("MCP COMPREHENSIVE REGRESSION TEST")
        print(f"  Started: {self.report.start_time.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"  Gateway: {self.gateway_url}")

        # Test gateway health
        if not self.test_gateway_health():
            print("\n[ABORT] Gateway not healthy. Cannot proceed with tests.")
            return False

        # Run server tests
        self.run_all_server_tests()

        # Run skill tests
        self.run_skill_tests()

        # Generate and print report
        report = self.generate_report()
        print(report)

        # Save reports
        self.save_report()
        self.save_json_report()

        # Return success/failure
        return self.report.servers_failed == 0 and self.report.tools_failed == 0

    def close(self):
        """Close HTTP clients"""
        self.client.close()
        asyncio.get_event_loop().run_until_complete(self.async_client.aclose())


def main():
    """Main entry point"""
    tester = ComprehensiveRegressionTester()

    try:
        success = tester.run_full_regression()
        sys.exit(0 if success else 1)
    finally:
        tester.close()


if __name__ == "__main__":
    main()
