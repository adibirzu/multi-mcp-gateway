#!/usr/bin/env python
"""
MCP Test Infrastructure Test Runner

This script tests the complete MCP-Agent integration:
1. MCP HTTP Gateway health
2. MCP Server tool listing and invocation
3. OCI GenAI Agent connectivity (if configured)
4. End-to-end flow (Agent -> Gateway -> MCP -> OCI)

Usage:
    # Run all tests
    python run_tests.py

    # Run specific test suite
    python run_tests.py --gateway-only
    python run_tests.py --agent-only

Environment Variables Required:
    For Gateway tests:
        MCP_GATEWAY_URL (default: http://localhost:8080)

    For Agent tests:
        FINOPS_AGENT_ENDPOINT_ID - Agent endpoint OCID
        OCI_REGION - OCI region (default: uk-london-1)
        OCI_PROFILE - OCI CLI profile (default: DEFAULT)
"""
import os
import sys
import json
import time
import argparse
import logging
from typing import Dict, List, Any, Optional
from dataclasses import dataclass

import httpx
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


@dataclass
class TestResult:
    """Result of a single test"""
    name: str
    passed: bool
    message: str
    duration_ms: float
    details: Optional[Dict] = None


class TestRunner:
    """Run integration tests for MCP infrastructure"""

    def __init__(
        self,
        gateway_url: str = "http://localhost:8080",
        agent_endpoint_id: Optional[str] = None
    ):
        self.gateway_url = gateway_url
        self.agent_endpoint_id = agent_endpoint_id or os.getenv("FINOPS_AGENT_ENDPOINT_ID")
        self.results: List[TestResult] = []

        self.http_client = httpx.Client(timeout=60.0)

    def run_test(self, name: str, test_fn) -> TestResult:
        """Run a single test and record result"""
        start = time.time()
        try:
            result = test_fn()
            duration = (time.time() - start) * 1000
            test_result = TestResult(
                name=name,
                passed=True,
                message=result.get("message", "OK"),
                duration_ms=duration,
                details=result.get("details")
            )
        except Exception as e:
            duration = (time.time() - start) * 1000
            test_result = TestResult(
                name=name,
                passed=False,
                message=str(e),
                duration_ms=duration
            )

        self.results.append(test_result)
        status = "✅" if test_result.passed else "❌"
        logger.info(f"{status} {name}: {test_result.message} ({test_result.duration_ms:.0f}ms)")
        return test_result

    # =========================================================================
    # Gateway Tests
    # =========================================================================

    def test_gateway_health(self) -> Dict:
        """Test gateway health endpoint"""
        response = self.http_client.get(f"{self.gateway_url}/health")
        response.raise_for_status()
        data = response.json()

        if data.get("status") != "healthy":
            raise Exception(f"Gateway not healthy: {data}")

        return {
            "message": f"Healthy, {data['servers_configured']} servers configured",
            "details": data
        }

    def test_gateway_servers_list(self) -> Dict:
        """Test listing MCP servers"""
        response = self.http_client.get(f"{self.gateway_url}/servers")
        response.raise_for_status()
        data = response.json()

        servers = [s["name"] for s in data.get("servers", [])]
        if not servers:
            raise Exception("No servers configured")

        return {
            "message": f"Found {len(servers)} servers",
            "details": {"servers": servers}
        }

    def test_cost_server_tools(self) -> Dict:
        """Test listing tools for cost server"""
        response = self.http_client.get(f"{self.gateway_url}/servers/oci-cost/tools")
        response.raise_for_status()
        data = response.json()

        tool_count = data.get("tool_count", 0)
        if tool_count == 0:
            raise Exception("No tools found for cost server")

        tool_names = [t["name"] for t in data.get("tools", [])]
        return {
            "message": f"Found {tool_count} tools",
            "details": {"tools": tool_names[:10]}  # First 10
        }

    def test_cost_healthcheck(self) -> Dict:
        """Test invoking cost server healthcheck"""
        response = self.http_client.post(
            f"{self.gateway_url}/servers/oci-cost/tools/healthcheck",
            json={"arguments": {}}
        )
        response.raise_for_status()
        data = response.json()

        if not data.get("success"):
            raise Exception(f"Healthcheck failed: {data.get('error')}")

        return {
            "message": "Healthcheck passed",
            "details": {"result": data.get("result")}
        }

    def test_cost_doctor(self) -> Dict:
        """Test invoking cost server doctor"""
        response = self.http_client.post(
            f"{self.gateway_url}/servers/oci-cost/tools/doctor",
            json={"arguments": {}}
        )
        response.raise_for_status()
        data = response.json()

        if not data.get("success"):
            raise Exception(f"Doctor failed: {data.get('error')}")

        return {
            "message": "Doctor check passed",
            "details": {"result": data.get("result")[:200] if data.get("result") else None}
        }

    def test_compute_server_tools(self) -> Dict:
        """Test listing tools for compute server"""
        response = self.http_client.get(f"{self.gateway_url}/servers/oci-compute/tools")
        response.raise_for_status()
        data = response.json()

        tool_count = data.get("tool_count", 0)
        if tool_count == 0:
            raise Exception("No tools found for compute server")

        return {
            "message": f"Found {tool_count} tools",
            "details": {"tools": [t["name"] for t in data.get("tools", [])][:5]}
        }

    def test_network_server_tools(self) -> Dict:
        """Test listing tools for network server"""
        response = self.http_client.get(f"{self.gateway_url}/servers/oci-network/tools")
        response.raise_for_status()
        data = response.json()

        tool_count = data.get("tool_count", 0)
        return {
            "message": f"Found {tool_count} tools",
            "details": {"tools": [t["name"] for t in data.get("tools", [])][:5]}
        }

    # =========================================================================
    # Agent Tests
    # =========================================================================

    def test_agent_connectivity(self) -> Dict:
        """Test OCI GenAI Agent connectivity"""
        if not self.agent_endpoint_id:
            raise Exception("FINOPS_AGENT_ENDPOINT_ID not set")

        import oci
        config = oci.config.from_file(profile_name=os.getenv("OCI_PROFILE", "DEFAULT"))

        signer = oci.signer.Signer(
            tenancy=config["tenancy"],
            user=config["user"],
            fingerprint=config["fingerprint"],
            private_key_file_location=config["key_file"],
            pass_phrase=config.get("pass_phrase"),
        )

        client = oci.generative_ai_agent.GenerativeAiAgentClient(
            config=config, signer=signer
        )
        client.base_client.set_region(os.getenv("OCI_REGION", "uk-london-1"))

        response = client.get_agent_endpoint(self.agent_endpoint_id)
        state = response.data.lifecycle_state

        if state != "ACTIVE":
            raise Exception(f"Agent endpoint not ACTIVE: {state}")

        return {
            "message": f"Agent endpoint ACTIVE: {response.data.display_name}",
            "details": {
                "state": state,
                "name": response.data.display_name
            }
        }

    def test_agent_session(self) -> Dict:
        """Test creating an agent session"""
        if not self.agent_endpoint_id:
            raise Exception("FINOPS_AGENT_ENDPOINT_ID not set")

        import oci
        config = oci.config.from_file(profile_name=os.getenv("OCI_PROFILE", "DEFAULT"))

        signer = oci.signer.Signer(
            tenancy=config["tenancy"],
            user=config["user"],
            fingerprint=config["fingerprint"],
            private_key_file_location=config["key_file"],
            pass_phrase=config.get("pass_phrase"),
        )

        client = oci.generative_ai_agent_runtime.GenerativeAiAgentRuntimeClient(
            config=config, signer=signer
        )
        client.base_client.set_region(os.getenv("OCI_REGION", "uk-london-1"))

        session_details = oci.generative_ai_agent_runtime.models.CreateSessionDetails(
            display_name="test-session"
        )

        response = client.create_session(
            agent_endpoint_id=self.agent_endpoint_id,
            create_session_details=session_details
        )

        return {
            "message": f"Session created",
            "details": {"session_id": response.data.id[:30] + "..."}
        }

    def test_agent_chat(self) -> Dict:
        """Test sending a chat message to the agent"""
        if not self.agent_endpoint_id:
            raise Exception("FINOPS_AGENT_ENDPOINT_ID not set")

        import oci
        config = oci.config.from_file(profile_name=os.getenv("OCI_PROFILE", "DEFAULT"))

        signer = oci.signer.Signer(
            tenancy=config["tenancy"],
            user=config["user"],
            fingerprint=config["fingerprint"],
            private_key_file_location=config["key_file"],
            pass_phrase=config.get("pass_phrase"),
        )

        client = oci.generative_ai_agent_runtime.GenerativeAiAgentRuntimeClient(
            config=config, signer=signer
        )
        client.base_client.set_region(os.getenv("OCI_REGION", "uk-london-1"))
        client.base_client.timeout = (10, 120)

        # Create session
        session_details = oci.generative_ai_agent_runtime.models.CreateSessionDetails(
            display_name="chat-test"
        )
        session_response = client.create_session(
            agent_endpoint_id=self.agent_endpoint_id,
            create_session_details=session_details
        )
        session_id = session_response.data.id

        # Send message
        chat_details = oci.generative_ai_agent_runtime.models.ChatDetails(
            user_message="Hello! What can you help me with?",
            session_id=session_id,
            should_stream=False
        )

        response = client.chat(
            agent_endpoint_id=self.agent_endpoint_id,
            chat_details=chat_details
        )

        content = response.data.message.content
        if isinstance(content, list):
            response_text = content[0].text
        else:
            response_text = content.text

        return {
            "message": f"Chat response received ({len(response_text)} chars)",
            "details": {"response_preview": response_text[:200] + "..."}
        }

    # =========================================================================
    # Test Suites
    # =========================================================================

    def run_gateway_tests(self):
        """Run all gateway tests"""
        print("\n" + "=" * 60)
        print("MCP HTTP Gateway Tests")
        print("=" * 60)

        self.run_test("Gateway Health", self.test_gateway_health)
        self.run_test("List Servers", self.test_gateway_servers_list)
        self.run_test("Cost Server Tools", self.test_cost_server_tools)
        self.run_test("Cost Healthcheck", self.test_cost_healthcheck)
        self.run_test("Cost Doctor", self.test_cost_doctor)
        self.run_test("Compute Server Tools", self.test_compute_server_tools)
        self.run_test("Network Server Tools", self.test_network_server_tools)

    def run_agent_tests(self):
        """Run all agent tests"""
        print("\n" + "=" * 60)
        print("OCI GenAI Agent Tests")
        print("=" * 60)

        if not self.agent_endpoint_id:
            print("⚠️  FINOPS_AGENT_ENDPOINT_ID not set - skipping agent tests")
            return

        self.run_test("Agent Connectivity", self.test_agent_connectivity)
        self.run_test("Agent Session", self.test_agent_session)
        self.run_test("Agent Chat", self.test_agent_chat)

    def run_all(self):
        """Run all tests"""
        self.run_gateway_tests()
        self.run_agent_tests()
        self.print_summary()

    def print_summary(self):
        """Print test summary"""
        print("\n" + "=" * 60)
        print("Test Summary")
        print("=" * 60)

        passed = sum(1 for r in self.results if r.passed)
        failed = sum(1 for r in self.results if not r.passed)
        total = len(self.results)

        print(f"Total: {total}")
        print(f"Passed: {passed}")
        print(f"Failed: {failed}")

        if failed > 0:
            print("\nFailed tests:")
            for r in self.results:
                if not r.passed:
                    print(f"  ❌ {r.name}: {r.message}")

        total_time = sum(r.duration_ms for r in self.results)
        print(f"\nTotal time: {total_time:.0f}ms")

        return failed == 0


def main():
    parser = argparse.ArgumentParser(description="Run MCP integration tests")
    parser.add_argument("--gateway-only", action="store_true", help="Run only gateway tests")
    parser.add_argument("--agent-only", action="store_true", help="Run only agent tests")
    parser.add_argument("--gateway-url", default="http://localhost:8080", help="Gateway URL")

    args = parser.parse_args()

    runner = TestRunner(gateway_url=args.gateway_url)

    if args.gateway_only:
        runner.run_gateway_tests()
        runner.print_summary()
    elif args.agent_only:
        runner.run_agent_tests()
        runner.print_summary()
    else:
        success = runner.run_all()
        sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
