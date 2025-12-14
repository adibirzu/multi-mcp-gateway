"""
Register MCP Tools with OCI GenAI Agent

This script registers MCP server tools as HTTP Endpoint Tools with the OCI GenAI Agent.
Once registered, the Agent can invoke MCP tools to answer user questions.

Usage:
    # Set required environment variables
    export FINOPS_AGENT_ID="ocid1.genaiagent.oc1.uk-london-1.xxx"
    export FINOPS_COMPARTMENT_OCID="ocid1.compartment.oc1.xxx"
    export MCP_GATEWAY_URL="http://localhost:8080"

    # Run registration
    python register_tools_with_agent.py

    # Or register specific servers only
    python register_tools_with_agent.py --servers oci-cost,oci-compute
"""
import os
import sys
import argparse
import logging
from typing import Dict, Any, List, Optional
from pathlib import Path

import oci
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


class MCPAgentToolRegistrar:
    """Registers MCP tools as HTTP Endpoint Tools with OCI GenAI Agent"""

    def __init__(
        self,
        agent_id: str,
        compartment_id: str,
        mcp_gateway_url: str = "http://localhost:8080",
        region: str = "uk-london-1",
        profile: str = "DEFAULT"
    ):
        self.agent_id = agent_id
        self.compartment_id = compartment_id
        self.mcp_gateway_url = mcp_gateway_url.rstrip('/')
        self.region = region
        self.profile = profile

        # Initialize OCI client
        config = oci.config.from_file(profile_name=profile)
        self.client = oci.generative_ai_agent.GenerativeAiAgentClient(config)
        self.client.base_client.set_region(region)

        logger.info(f"Initialized registrar for agent: {agent_id[:50]}...")
        logger.info(f"Gateway URL: {mcp_gateway_url}")
        logger.info(f"Region: {region}")

    def register_http_endpoint_tool(
        self,
        tool_name: str,
        description: str,
        server_name: str,
        parameters_schema: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Register a single MCP tool as an HTTP Endpoint Tool

        Args:
            tool_name: Name of the MCP tool
            description: Tool description for the LLM
            server_name: MCP server name (e.g., "oci-cost")
            parameters_schema: JSON schema for tool parameters (optional)

        Returns:
            Dict with success status and tool_id or error
        """
        from oci.generative_ai_agent.models import (
            CreateToolDetails,
            HttpEndpointToolConfig,
            HttpEndpointNoAuthConfig
        )

        # Build endpoint URL
        endpoint_url = f"{self.mcp_gateway_url}/servers/{server_name}/tools/{tool_name}"

        # Create tool configuration - using no auth for local gateway
        # For production, use OCI Resource Principal auth
        tool_config = HttpEndpointToolConfig(
            endpoint_url=endpoint_url,
            method="POST",
            auth_config=HttpEndpointNoAuthConfig()
        )

        # Create tool details
        display_name = f"mcp_{server_name}_{tool_name}".replace("-", "_")
        tool_details = CreateToolDetails(
            display_name=display_name,
            description=description,
            compartment_id=self.compartment_id,
            tool_config=tool_config
        )

        logger.info(f"Registering tool: {display_name} -> {endpoint_url}")

        try:
            response = self.client.create_tool(tool_details)
            tool_id = response.data.id
            logger.info(f"  ✅ Registered: {display_name} (ID: {tool_id[:30]}...)")
            return {"success": True, "tool_id": tool_id, "name": display_name}
        except oci.exceptions.ServiceError as e:
            logger.error(f"  ❌ Failed to register {display_name}: {e.message}")
            return {"success": False, "error": e.message, "name": display_name}

    def list_existing_tools(self) -> List[Dict[str, Any]]:
        """List tools already registered with the agent"""
        try:
            response = self.client.list_tools(compartment_id=self.compartment_id)
            tools = []
            for tool in response.data.items:
                tools.append({
                    "id": tool.id,
                    "name": tool.display_name,
                    "state": tool.lifecycle_state
                })
            return tools
        except Exception as e:
            logger.error(f"Error listing tools: {e}")
            return []

    def delete_tool(self, tool_id: str) -> bool:
        """Delete a tool by ID"""
        try:
            self.client.delete_tool(tool_id)
            logger.info(f"Deleted tool: {tool_id[:30]}...")
            return True
        except Exception as e:
            logger.error(f"Error deleting tool {tool_id}: {e}")
            return False


# ============================================================================
# Tool Definitions for Each MCP Server
# ============================================================================

COST_TOOLS = [
    {
        "name": "cost_by_compartment_daily",
        "description": "Get daily OCI costs grouped by compartment. Use this to analyze spending patterns, identify cost drivers, and track daily expenses across compartments. Returns cost data with currency, totals, and breakdown.",
        "server": "oci-cost"
    },
    {
        "name": "service_cost_drilldown",
        "description": "Get cost breakdown by OCI service (Compute, Storage, Networking, Database, etc.). Use this to understand which services are consuming the most budget and identify optimization opportunities.",
        "server": "oci-cost"
    },
    {
        "name": "budget_status_and_actions",
        "description": "Get budget status, alerts, and recommended actions. Use this to check if any budgets are at risk of being exceeded and get actionable recommendations.",
        "server": "oci-cost"
    },
    {
        "name": "monthly_trend_forecast",
        "description": "Get monthly cost trends and forecasts. Use this to predict future spending based on historical patterns and plan budgets accordingly.",
        "server": "oci-cost"
    },
    {
        "name": "anomaly_detection",
        "description": "Detect cost anomalies and unusual spending patterns. Use this to identify unexpected cost spikes or drops that may indicate issues.",
        "server": "oci-cost"
    }
]

COMPUTE_TOOLS = [
    {
        "name": "list_instances",
        "description": "List all compute instances in the compartment. Returns instance name, state (RUNNING/STOPPED), shape, availability domain, and creation time.",
        "server": "oci-compute"
    },
    {
        "name": "get_instance",
        "description": "Get detailed information about a specific compute instance by OCID. Returns full instance configuration, metadata, and current state.",
        "server": "oci-compute"
    },
    {
        "name": "list_shapes",
        "description": "List available compute shapes in the region. Returns shape names, OCPUs, memory, and pricing information.",
        "server": "oci-compute"
    }
]

NETWORK_TOOLS = [
    {
        "name": "list_vcns",
        "description": "List all Virtual Cloud Networks (VCNs) in the compartment. Returns VCN name, CIDR block, state, and associated resources.",
        "server": "oci-network"
    },
    {
        "name": "list_subnets",
        "description": "List all subnets in a VCN. Returns subnet name, CIDR block, availability domain, and security list associations.",
        "server": "oci-network"
    },
    {
        "name": "list_security_lists",
        "description": "List security lists and their rules. Returns ingress and egress rules for network traffic control.",
        "server": "oci-network"
    }
]

SECURITY_TOOLS = [
    {
        "name": "list_policies",
        "description": "List IAM policies in the compartment. Returns policy names, statements, and descriptions.",
        "server": "oci-security"
    },
    {
        "name": "list_users",
        "description": "List IAM users in the tenancy. Returns user names, email, state, and group memberships.",
        "server": "oci-security"
    },
    {
        "name": "list_groups",
        "description": "List IAM groups in the tenancy. Returns group names, descriptions, and member counts.",
        "server": "oci-security"
    }
]

DATABASE_TOOLS = [
    {
        "name": "list_autonomous_databases",
        "description": "List Autonomous Databases in the compartment. Returns database name, workload type, state, and CPU/storage configuration.",
        "server": "oci-db"
    },
    {
        "name": "list_db_systems",
        "description": "List Database Systems (Oracle DB, MySQL, etc.) in the compartment. Returns system name, version, shape, and state.",
        "server": "oci-db"
    }
]

OBSERVABILITY_TOOLS = [
    {
        "name": "query_metrics",
        "description": "Query OCI Monitoring metrics. Use this to get CPU utilization, memory usage, network throughput, and other resource metrics.",
        "server": "oci-observability"
    },
    {
        "name": "list_alarms",
        "description": "List monitoring alarms and their current state. Returns alarm names, severity, and firing status.",
        "server": "oci-observability"
    }
]

INVENTORY_TOOLS = [
    {
        "name": "inventory_summary",
        "description": "Get a summary of all OCI resources in the compartment. Returns counts of instances, databases, VCNs, and other resources.",
        "server": "oci-inventory"
    },
    {
        "name": "search_resources",
        "description": "Search for OCI resources by name, type, or tag. Returns matching resources with their key attributes.",
        "server": "oci-inventory"
    }
]

AGENTS_TOOLS = [
    {
        "name": "list_agents",
        "description": "List GenAI Agents in the compartment. Returns agent names, states, and endpoint information.",
        "server": "oci-agents"
    },
    {
        "name": "list_knowledge_bases",
        "description": "List knowledge bases for GenAI Agents. Returns knowledge base names, types, and data sources.",
        "server": "oci-agents"
    }
]

FINOPSAI_TOOLS = [
    {
        "name": "cost_by_compartment_daily",
        "description": "FinOpsAI: Get daily OCI costs with AI-powered analysis. Provides spending insights, trends, and optimization recommendations.",
        "server": "finopsai"
    },
    {
        "name": "cost_forecast",
        "description": "FinOpsAI: Get AI-powered cost forecasts. Predicts future spending based on historical patterns and current trends.",
        "server": "finopsai"
    }
]

OPSI_TOOLS = [
    {
        "name": "list_database_insights",
        "description": "OPSI: List database insights from Operations Insights. Returns database performance metrics and recommendations.",
        "server": "opsi"
    },
    {
        "name": "get_sql_insights",
        "description": "OPSI: Get SQL performance insights. Returns top SQL statements, execution statistics, and optimization suggestions.",
        "server": "opsi"
    }
]

# Map server names to their tool definitions
SERVER_TOOLS = {
    "oci-cost": COST_TOOLS,
    "oci-compute": COMPUTE_TOOLS,
    "oci-network": NETWORK_TOOLS,
    "oci-security": SECURITY_TOOLS,
    "oci-db": DATABASE_TOOLS,
    "oci-observability": OBSERVABILITY_TOOLS,
    "oci-inventory": INVENTORY_TOOLS,
    "oci-agents": AGENTS_TOOLS,
    "finopsai": FINOPSAI_TOOLS,
    "opsi": OPSI_TOOLS
}


def register_server_tools(registrar: MCPAgentToolRegistrar, server_name: str) -> List[Dict]:
    """Register all tools for a specific MCP server"""
    if server_name not in SERVER_TOOLS:
        logger.warning(f"No tool definitions found for server: {server_name}")
        return []

    tools = SERVER_TOOLS[server_name]
    results = []

    for tool in tools:
        result = registrar.register_http_endpoint_tool(
            tool_name=tool["name"],
            description=tool["description"],
            server_name=tool["server"]
        )
        results.append(result)

    return results


def main():
    """Main entry point for tool registration"""
    parser = argparse.ArgumentParser(
        description="Register MCP tools with OCI GenAI Agent"
    )
    parser.add_argument(
        "--servers",
        type=str,
        help="Comma-separated list of servers to register (default: all)",
        default=None
    )
    parser.add_argument(
        "--list-existing",
        action="store_true",
        help="List existing registered tools"
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Delete all existing MCP tools before registering"
    )

    args = parser.parse_args()

    # Load configuration from environment
    agent_id = os.getenv("FINOPS_AGENT_ID")
    compartment_id = os.getenv("FINOPS_COMPARTMENT_OCID")
    mcp_gateway_url = os.getenv("MCP_GATEWAY_URL", "http://localhost:8080")
    region = os.getenv("OCI_REGION", "uk-london-1")
    profile = os.getenv("OCI_PROFILE", "DEFAULT")

    if not agent_id:
        logger.error("Missing required environment variable: FINOPS_AGENT_ID")
        sys.exit(1)
    if not compartment_id:
        logger.error("Missing required environment variable: FINOPS_COMPARTMENT_OCID")
        sys.exit(1)

    registrar = MCPAgentToolRegistrar(
        agent_id=agent_id,
        compartment_id=compartment_id,
        mcp_gateway_url=mcp_gateway_url,
        region=region,
        profile=profile
    )

    # List existing tools if requested
    if args.list_existing:
        logger.info("\n" + "=" * 60)
        logger.info("Existing Registered Tools")
        logger.info("=" * 60)
        existing = registrar.list_existing_tools()
        for tool in existing:
            logger.info(f"  - {tool['name']} ({tool['state']})")
        logger.info(f"\nTotal: {len(existing)} tools")
        return

    # Clean existing tools if requested
    if args.clean:
        logger.info("\n" + "=" * 60)
        logger.info("Cleaning existing MCP tools...")
        logger.info("=" * 60)
        existing = registrar.list_existing_tools()
        mcp_tools = [t for t in existing if t['name'].startswith('mcp_')]
        for tool in mcp_tools:
            registrar.delete_tool(tool['id'])
        logger.info(f"Deleted {len(mcp_tools)} MCP tools")

    # Determine which servers to register
    if args.servers:
        servers = [s.strip() for s in args.servers.split(",")]
    else:
        servers = list(SERVER_TOOLS.keys())

    logger.info("\n" + "=" * 60)
    logger.info("Registering MCP Tools with OCI GenAI Agent")
    logger.info("=" * 60)
    logger.info(f"Servers to register: {servers}")

    all_results = []

    for server_name in servers:
        logger.info(f"\n📦 Registering {server_name} tools...")
        results = register_server_tools(registrar, server_name)
        all_results.extend(results)

    # Summary
    success_count = sum(1 for r in all_results if r.get("success"))
    logger.info("\n" + "=" * 60)
    logger.info("Registration Summary")
    logger.info("=" * 60)
    logger.info(f"Total tools: {len(all_results)}")
    logger.info(f"Successful: {success_count}")
    logger.info(f"Failed: {len(all_results) - success_count}")

    if success_count < len(all_results):
        logger.info("\nFailed tools:")
        for r in all_results:
            if not r.get("success"):
                logger.info(f"  - {r.get('name')}: {r.get('error')}")


if __name__ == "__main__":
    main()
