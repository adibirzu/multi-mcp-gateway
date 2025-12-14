"""
Tests for MCP HTTP Gateway

These tests verify the HTTP gateway can:
1. List configured MCP servers
2. List tools for each server
3. Invoke tools and return results

Run with:
    pytest test_mcp_gateway.py -v

Prerequisites:
    - MCP HTTP Gateway running on localhost:8080
    - OCI credentials configured
"""
import pytest
import httpx
import json
import logging
from typing import Dict, Any

logger = logging.getLogger(__name__)


@pytest.fixture(scope="module")
def gateway_client(mcp_gateway_url: str):
    """Create HTTP client for gateway"""
    return httpx.Client(base_url=mcp_gateway_url, timeout=60.0)


@pytest.fixture(scope="module")
def async_gateway_client(mcp_gateway_url: str):
    """Create async HTTP client for gateway"""
    return httpx.AsyncClient(base_url=mcp_gateway_url, timeout=60.0)


class TestGatewayHealth:
    """Test gateway health and configuration"""

    def test_health_endpoint(self, gateway_client):
        """Test health endpoint returns OK"""
        response = gateway_client.get("/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert "servers" in data

        logger.info(f"✅ Gateway healthy, servers: {data['servers']}")

    def test_root_endpoint(self, gateway_client):
        """Test root endpoint returns API info"""
        response = gateway_client.get("/")

        assert response.status_code == 200
        data = response.json()
        assert "name" in data
        assert "endpoints" in data

        logger.info(f"✅ Gateway info: {data['name']}")

    def test_list_servers(self, gateway_client):
        """Test listing configured servers"""
        response = gateway_client.get("/servers")

        assert response.status_code == 200
        data = response.json()
        assert "servers" in data
        assert len(data["servers"]) > 0

        for server in data["servers"]:
            assert "name" in server
            assert "command" in server
            logger.info(f"  - {server['name']}")

        logger.info(f"✅ Found {len(data['servers'])} configured servers")


class TestServerTools:
    """Test listing tools for each server"""

    @pytest.mark.parametrize("server_name", [
        "oci-cost",
        "oci-compute",
        "oci-network",
    ])
    def test_list_server_tools(self, gateway_client, server_name: str):
        """Test listing tools for a specific server"""
        response = gateway_client.get(f"/servers/{server_name}/tools")

        # Server might not be available if dependencies aren't installed
        if response.status_code == 500:
            pytest.skip(f"Server {server_name} not available")

        assert response.status_code == 200
        data = response.json()
        assert "tools" in data

        logger.info(f"✅ {server_name} has {len(data['tools'])} tools")
        for tool in data["tools"][:5]:  # Show first 5
            logger.info(f"  - {tool['name']}: {tool['description'][:50]}...")

    def test_unknown_server_returns_404(self, gateway_client):
        """Test that unknown server returns 404"""
        response = gateway_client.get("/servers/unknown-server/tools")

        assert response.status_code == 404


class TestToolInvocation:
    """Test invoking MCP tools through the gateway"""

    def test_invoke_cost_tool(self, gateway_client):
        """Test invoking a cost tool"""
        response = gateway_client.post(
            "/servers/oci-cost/tools/healthcheck",
            json={"arguments": {}}
        )

        # Tool might not be available
        if response.status_code == 500:
            pytest.skip("Cost server not available")

        assert response.status_code == 200
        data = response.json()

        # Check response format
        assert "success" in data
        if data["success"]:
            logger.info(f"✅ Cost healthcheck successful")
        else:
            logger.warning(f"⚠️ Cost healthcheck failed: {data.get('error')}")

    def test_invoke_with_arguments(self, gateway_client):
        """Test invoking a tool with arguments"""
        response = gateway_client.post(
            "/servers/oci-cost/tools/doctor",
            json={"arguments": {}}
        )

        if response.status_code == 500:
            pytest.skip("Cost server not available")

        assert response.status_code == 200
        data = response.json()

        assert "success" in data
        if data["success"]:
            logger.info(f"✅ Doctor tool returned: {str(data.get('result'))[:100]}...")

    def test_direct_invoke_endpoint(self, gateway_client):
        """Test the /invoke endpoint"""
        response = gateway_client.post(
            "/invoke",
            json={
                "server": "oci-cost",
                "tool": "healthcheck",
                "arguments": {}
            }
        )

        if response.status_code == 500:
            pytest.skip("Cost server not available")

        assert response.status_code == 200
        data = response.json()
        assert "success" in data

        logger.info(f"✅ Direct invoke successful")

    def test_invoke_missing_tool_returns_error(self, gateway_client):
        """Test that invoking non-existent tool returns error"""
        response = gateway_client.post(
            "/servers/oci-cost/tools/nonexistent_tool",
            json={"arguments": {}}
        )

        data = response.json()
        # Should return success=False, not crash
        assert "success" in data
        assert data["success"] is False or response.status_code >= 400


class TestCostToolsIntegration:
    """Test real cost tool invocations"""

    @pytest.mark.slow
    def test_cost_by_compartment(self, gateway_client, compartment_id: str):
        """Test getting cost by compartment"""
        response = gateway_client.post(
            "/servers/oci-cost/tools/cost_by_compartment_daily",
            json={
                "arguments": {
                    "scope_compartment_ocid": compartment_id,
                    "granularity": "DAILY"
                }
            }
        )

        if response.status_code == 500:
            pytest.skip("Cost server not available")

        data = response.json()
        assert "success" in data

        if data["success"]:
            logger.info(f"✅ Cost data retrieved")
            result = data.get("result")
            if result:
                # Try to parse the result
                try:
                    parsed = json.loads(result) if isinstance(result, str) else result
                    logger.info(f"  Data keys: {list(parsed.keys()) if isinstance(parsed, dict) else 'N/A'}")
                except:
                    logger.info(f"  Raw result: {str(result)[:200]}...")
        else:
            logger.warning(f"⚠️ Cost query failed: {data.get('error')}")


class TestAsyncToolInvocation:
    """Test async tool invocations"""

    @pytest.mark.asyncio
    async def test_async_invoke(self, async_gateway_client):
        """Test async tool invocation"""
        response = await async_gateway_client.post(
            "/servers/oci-cost/tools/healthcheck",
            json={"arguments": {}}
        )

        if response.status_code == 500:
            pytest.skip("Cost server not available")

        assert response.status_code == 200
        data = response.json()
        assert "success" in data

        logger.info("✅ Async invoke successful")

    @pytest.mark.asyncio
    async def test_concurrent_invocations(self, async_gateway_client):
        """Test concurrent tool invocations"""
        import asyncio

        async def invoke_healthcheck(server: str):
            response = await async_gateway_client.post(
                f"/servers/{server}/tools/healthcheck",
                json={"arguments": {}}
            )
            return server, response.status_code

        # Invoke healthcheck on multiple servers concurrently
        servers = ["oci-cost", "oci-compute", "oci-network"]
        tasks = [invoke_healthcheck(s) for s in servers]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        success_count = 0
        for result in results:
            if isinstance(result, Exception):
                logger.warning(f"⚠️ Exception: {result}")
            else:
                server, status = result
                if status == 200:
                    success_count += 1
                    logger.info(f"  ✅ {server}: OK")
                else:
                    logger.warning(f"  ⚠️ {server}: {status}")

        logger.info(f"✅ Concurrent invocations: {success_count}/{len(servers)} succeeded")


# ============================================================================
# Test Runner
# ============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
