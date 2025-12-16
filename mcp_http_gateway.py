"""
MCP HTTP Gateway Server

Exposes MCP tools as HTTP endpoints for OCI GenAI Agent integration.
Supports multiple server deployment scenarios:
- Local STDIO servers (spawn process, communicate via stdin/stdout)
- Remote HTTP servers (forward requests to HTTP endpoint)
- Remote SSE servers (connect to SSE endpoint)
- Mixed deployments (some local, some remote)

Configuration:
    - YAML file: Set MCP_CONFIG_PATH environment variable
    - Auto-discovery: Set MCP_BASE_PATH for local server discovery
    - Environment: MCP_GATEWAY_PORT, MCP_GATEWAY_HOST

Usage:
    # With auto-discovery (default)
    python mcp_http_gateway.py

    # With YAML config
    MCP_CONFIG_PATH=servers.yaml python mcp_http_gateway.py

    # With uvicorn
    uvicorn mcp_http_gateway:app --host 0.0.0.0 --port 8080
"""
import asyncio
import os
import sys
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List, Union
from enum import Enum

from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# Add current directory for imports
sys.path.insert(0, str(Path(__file__).parent))

# Add parent paths for MCP imports
sys.path.insert(0, str(Path(__file__).parent.parent / "mcp-oci"))
sys.path.insert(0, str(Path(__file__).parent.parent / "finopsai-mcp"))
sys.path.insert(0, str(Path(__file__).parent.parent / "opsi"))

from server_config import (
    MCPServerRegistry,
    ServerType,
    StdioServerConfig,
    HttpServerConfig,
    SseServerConfig,
    GatewayServerConfig,
    get_registry,
    configure_from_env,
)
from oauth_security import (
    oauth_middleware,
    get_current_user,
    require_scope,
    get_oauth_status,
    test_oauth_connectivity,
    get_oauth_config,
)
from server_connection import (
    MCPConnectionManager,
    MCPConnectionFactory,
    connect_to_server,
)
from oci_utilities import (
    CompartmentResolver,
    CostHelper,
    InstanceHelper,
    NetworkHelper,
    SecurityHelper,
    DatabaseHelper,
    StorageHelper,
    LoadBalancerHelper,
    ObservabilityHelper,
    ResourceSummaryHelper,
    resolve_compartment,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="MCP HTTP Gateway",
    description="HTTP gateway for MCP servers - supports local STDIO, remote HTTP/SSE, and mixed deployments",
    version="2.0.0"
)

# Add CORS middleware for web UI access
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Add OAuth middleware (enabled via MCP_OAUTH_ENABLED env var)
app.middleware("http")(oauth_middleware)


# ============================================================================
# Request/Response Models
# ============================================================================

class ToolCallRequest(BaseModel):
    """Request body for tool invocation"""
    arguments: Dict[str, Any] = {}


class ToolCallResponse(BaseModel):
    """Response from tool invocation"""
    success: bool
    result: Any = None
    error: Optional[str] = None
    tool_name: Optional[str] = None
    server_name: Optional[str] = None


class ServerInfo(BaseModel):
    """Information about an MCP server"""
    name: str
    type: str
    status: str = "configured"
    # Optional fields based on server type
    command: Optional[str] = None
    args: Optional[List[str]] = None
    cwd: Optional[str] = None
    url: Optional[str] = None
    gateway_url: Optional[str] = None


class GatewayConfig(BaseModel):
    """Gateway configuration info"""
    name: str
    url: str
    timeout: float = 60.0


# ============================================================================
# Global Registry and Connection Manager
# ============================================================================

MCP_BASE = Path(__file__).parent.parent
_registry: Optional[MCPServerRegistry] = None
_connection_manager: Optional[MCPConnectionManager] = None


def get_python_for_project(project_name: str) -> str:
    """Get the Python executable for a project's venv"""
    venv_path = MCP_BASE / project_name / ".venv311" / "bin" / "python"
    if venv_path.exists():
        return str(venv_path)
    return sys.executable


def initialize_registry() -> MCPServerRegistry:
    """Initialize the server registry with configuration"""
    global _registry

    if _registry is not None:
        return _registry

    _registry = get_registry()

    # Check for YAML config
    config_path = os.getenv("MCP_CONFIG_PATH")
    if config_path and Path(config_path).exists():
        logger.info(f"Loading configuration from: {config_path}")
        _registry.load_from_yaml(config_path)
    else:
        # Auto-discover local servers
        logger.info("Auto-discovering local MCP servers...")
        _registry.auto_discover_local_servers(MCP_BASE)

        # Also add hardcoded servers for backward compatibility
        _add_hardcoded_servers(_registry)

    # Add default local gateway
    _registry.add_gateway(
        name="local",
        url=f"http://{os.getenv('MCP_GATEWAY_HOST', 'localhost')}:{os.getenv('MCP_GATEWAY_PORT', '8080')}",
        is_default=True
    )

    return _registry


def _add_hardcoded_servers(registry: MCPServerRegistry) -> None:
    """Add hardcoded server configurations for backward compatibility"""
    servers = {
        "oci-cost": ("mcp-oci", "mcp_servers.cost.server"),
        "oci-compute": ("mcp-oci", "mcp_servers.compute.server"),
        "oci-network": ("mcp-oci", "mcp_servers.network.server"),
        "oci-security": ("mcp-oci", "mcp_servers.security.server"),
        "oci-db": ("mcp-oci", "mcp_servers.db.server"),
        "oci-observability": ("mcp-oci", "mcp_servers.observability.server"),
        "oci-inventory": ("mcp-oci", "mcp_servers.inventory.server"),
        "oci-agents": ("mcp-oci", "mcp_servers.agents.server"),
        "oci-blockstorage": ("mcp-oci", "mcp_servers.blockstorage.server"),
        "oci-loadbalancer": ("mcp-oci", "mcp_servers.loadbalancer.server"),
        "oci-loganalytics": ("mcp-oci", "mcp_servers.loganalytics"),
        "finopsai": ("finopsai-mcp", "finopsai_mcp.server"),
        "opsi": ("opsi", "mcp_oci_opsi"),
    }

    for name, (project, module) in servers.items():
        if name not in registry.servers:
            registry.add_stdio_server(
                name=name,
                command=get_python_for_project(project),
                args=["-m", module],
                cwd=str(MCP_BASE / project),
                env={"OCI_PROFILE": os.getenv("OCI_PROFILE", "DEFAULT")}
            )


def get_server_registry() -> MCPServerRegistry:
    """Get the initialized server registry"""
    global _registry
    if _registry is None:
        _registry = initialize_registry()
    return _registry


async def get_connection_manager() -> MCPConnectionManager:
    """
    Get the global connection manager with connection pooling.

    This is the key performance optimization - connections are kept alive
    and reused instead of spawning new processes for each tool call.
    """
    global _connection_manager
    if _connection_manager is None:
        registry = get_server_registry()
        _connection_manager = MCPConnectionManager(registry)
        logger.info("Initialized connection manager with connection pooling")
    return _connection_manager


# ============================================================================
# Server Invocation Functions (support all server types)
# ============================================================================

async def call_mcp_tool(server_name: str, tool_name: str, arguments: Dict[str, Any]) -> Any:
    """
    Call an MCP tool on any server type with CONNECTION POOLING.

    Uses MCPConnectionManager to keep connections alive and reuse them
    instead of spawning a new process for each tool call.

    Performance: First call ~1s (server startup), subsequent calls ~5-50ms
    """
    registry = get_server_registry()
    config = registry.get_server(server_name)

    if not config:
        raise ValueError(f"Unknown MCP server: {server_name}")

    logger.info(f"Calling MCP tool: {server_name}/{tool_name} (type: {config.type.value})")
    logger.debug(f"Arguments: {arguments}")

    # Use connection manager for pooling (key performance optimization)
    manager = await get_connection_manager()
    return await manager.call_tool(server_name, tool_name, arguments)


async def list_server_tools(server_name: str) -> List[Dict[str, Any]]:
    """
    List available tools on any MCP server type with CONNECTION POOLING.
    """
    registry = get_server_registry()
    config = registry.get_server(server_name)

    if not config:
        raise ValueError(f"Unknown MCP server: {server_name}")

    logger.info(f"Listing tools for server: {server_name} (type: {config.type.value})")

    # Use connection manager for pooling
    manager = await get_connection_manager()
    return await manager.list_tools(server_name)


async def list_server_resources(server_name: str) -> List[Dict[str, Any]]:
    """
    List available resources on any MCP server type with CONNECTION POOLING.
    """
    registry = get_server_registry()
    config = registry.get_server(server_name)

    if not config:
        raise ValueError(f"Unknown MCP server: {server_name}")

    # Use connection manager for pooling
    manager = await get_connection_manager()
    return await manager.list_resources(server_name)


async def read_server_resource(server_name: str, uri: str) -> Any:
    """
    Read a resource from any MCP server type with CONNECTION POOLING.
    """
    registry = get_server_registry()
    config = registry.get_server(server_name)

    if not config:
        raise ValueError(f"Unknown MCP server: {server_name}")

    # Use connection manager for pooling
    manager = await get_connection_manager()
    return await manager.read_resource(server_name, uri)


# ============================================================================
# API Endpoints
# ============================================================================

@app.get("/")
async def root():
    """Root endpoint with API information"""
    oauth_config = get_oauth_config()
    return {
        "name": "MCP HTTP Gateway",
        "version": "2.1.0",
        "description": "HTTP gateway for MCP servers - supports local STDIO, remote HTTP/SSE, OAuth 2.0, and mixed deployments",
        "oauth_enabled": oauth_config.enabled,
        "endpoints": {
            "health": "/health",
            "servers": "/servers",
            "server_info": "/servers/{server_name}",
            "tools": "/servers/{server_name}/tools",
            "invoke": "/servers/{server_name}/tools/{tool_name}",
            "resources": "/servers/{server_name}/resources",
            "read_resource": "/servers/{server_name}/resources/read?uri=...",
            "config": "/config",
            "reload": "/config/reload",
            "auth_status": "/auth/status",
            "auth_test": "/auth/test",
            "auth_me": "/auth/me",
        }
    }


@app.get("/health")
async def health():
    """Health check endpoint"""
    registry = get_server_registry()
    servers = registry.list_servers()
    gateways = registry.list_gateways()

    # Count servers by type
    type_counts = {}
    for name in servers:
        config = registry.get_server(name)
        if config:
            type_name = config.type.value
            type_counts[type_name] = type_counts.get(type_name, 0) + 1

    # Get OAuth status
    oauth_config = get_oauth_config()

    return {
        "status": "healthy",
        "servers_configured": len(servers),
        "servers": servers,
        "server_types": type_counts,
        "gateways": gateways,
        "oauth_enabled": oauth_config.enabled,
    }


@app.get("/auth/status")
async def auth_status():
    """Get OAuth 2.0 authentication status and configuration"""
    return get_oauth_status()


@app.get("/auth/test")
async def auth_test():
    """Test OAuth provider connectivity"""
    return await test_oauth_connectivity()


@app.get("/auth/me")
async def auth_me(user: dict = Depends(get_current_user)):
    """Get current authenticated user (requires valid token when OAuth enabled)"""
    if user is None:
        return {"authenticated": False, "message": "OAuth is disabled or public endpoint"}
    return {
        "authenticated": True,
        "claims": user,
    }


@app.get("/config")
async def get_config():
    """Get current gateway configuration"""
    registry = get_server_registry()
    return registry.to_dict()


@app.post("/config/reload")
async def reload_config():
    """Reload configuration from file"""
    global _registry

    config_path = os.getenv("MCP_CONFIG_PATH")
    if not config_path:
        raise HTTPException(status_code=400, detail="MCP_CONFIG_PATH not set")

    if not Path(config_path).exists():
        raise HTTPException(status_code=404, detail=f"Config file not found: {config_path}")

    # Re-initialize registry
    _registry = None
    registry = initialize_registry()

    return {
        "status": "reloaded",
        "servers": registry.list_servers(),
        "gateways": registry.list_gateways(),
    }


@app.get("/servers")
async def get_servers():
    """List all configured MCP servers"""
    registry = get_server_registry()
    servers = []

    for name in registry.list_servers():
        config = registry.get_server(name)
        if config:
            info = ServerInfo(
                name=name,
                type=config.type.value,
                status="configured"
            )

            # Add type-specific fields
            if isinstance(config, StdioServerConfig):
                info.command = config.command
                info.args = config.args
                info.cwd = config.cwd
            elif isinstance(config, HttpServerConfig):
                info.url = config.url
            elif isinstance(config, SseServerConfig):
                info.url = config.url
            elif isinstance(config, GatewayServerConfig):
                info.gateway_url = config.gateway_url

            servers.append(info)

    return {"servers": servers}


@app.get("/servers/{server_name}")
async def get_server(server_name: str):
    """Get information about a specific MCP server"""
    registry = get_server_registry()
    config = registry.get_server(server_name)

    if not config:
        raise HTTPException(status_code=404, detail=f"Server '{server_name}' not found")

    info = ServerInfo(
        name=server_name,
        type=config.type.value,
        status="configured"
    )

    if isinstance(config, StdioServerConfig):
        info.command = config.command
        info.args = config.args
        info.cwd = config.cwd
    elif isinstance(config, HttpServerConfig):
        info.url = config.url
    elif isinstance(config, SseServerConfig):
        info.url = config.url
    elif isinstance(config, GatewayServerConfig):
        info.gateway_url = config.gateway_url

    return info


@app.get("/servers/{server_name}/tools")
async def get_server_tools(server_name: str):
    """List available tools on an MCP server"""
    registry = get_server_registry()
    config = registry.get_server(server_name)

    if not config:
        raise HTTPException(status_code=404, detail=f"Server '{server_name}' not found")

    try:
        tools = await list_server_tools(server_name)
        return {
            "server": server_name,
            "type": config.type.value,
            "tool_count": len(tools),
            "tools": tools
        }
    except Exception as e:
        logger.error(f"Error listing tools for {server_name}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/servers/{server_name}/tools/{tool_name}")
async def invoke_tool(
    server_name: str,
    tool_name: str,
    request: ToolCallRequest = None
):
    """
    Invoke an MCP tool on a specific server

    Works with all server types (STDIO, HTTP, SSE, Gateway).
    This endpoint is called by OCI GenAI Agent when it needs tool results.
    """
    registry = get_server_registry()
    config = registry.get_server(server_name)

    if not config:
        raise HTTPException(status_code=404, detail=f"Server '{server_name}' not found")

    try:
        arguments = request.arguments if request else {}
        logger.info(f"Invoking tool: {server_name}/{tool_name}")

        result = await call_mcp_tool(server_name, tool_name, arguments)

        return ToolCallResponse(
            success=True,
            result=result,
            tool_name=tool_name,
            server_name=server_name
        )
    except Exception as e:
        logger.error(f"Error invoking tool {server_name}/{tool_name}: {e}")
        return ToolCallResponse(
            success=False,
            error=str(e),
            tool_name=tool_name,
            server_name=server_name
        )


@app.get("/servers/{server_name}/resources")
async def get_server_resources(server_name: str):
    """List available resources on an MCP server"""
    registry = get_server_registry()
    config = registry.get_server(server_name)

    if not config:
        raise HTTPException(status_code=404, detail=f"Server '{server_name}' not found")

    try:
        resources = await list_server_resources(server_name)
        return {
            "server": server_name,
            "resource_count": len(resources),
            "resources": resources
        }
    except Exception as e:
        logger.error(f"Error listing resources for {server_name}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/servers/{server_name}/resources/read")
async def read_resource(server_name: str, uri: str):
    """Read a resource from an MCP server"""
    registry = get_server_registry()
    config = registry.get_server(server_name)

    if not config:
        raise HTTPException(status_code=404, detail=f"Server '{server_name}' not found")

    try:
        content = await read_server_resource(server_name, uri)
        return {
            "server": server_name,
            "uri": uri,
            "content": content
        }
    except Exception as e:
        logger.error(f"Error reading resource {uri} from {server_name}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/invoke")
async def invoke_tool_direct(request: Request):
    """
    Direct tool invocation endpoint (alternative format)

    Accepts JSON body with:
    {
        "server": "oci-cost",
        "tool": "cost_by_compartment_daily",
        "arguments": {...}
    }
    """
    try:
        body = await request.json()
        server_name = body.get("server")
        tool_name = body.get("tool")
        arguments = body.get("arguments", {})

        if not server_name or not tool_name:
            raise HTTPException(
                status_code=400,
                detail="Missing required fields: 'server' and 'tool'"
            )

        registry = get_server_registry()
        if not registry.get_server(server_name):
            raise HTTPException(status_code=404, detail=f"Server '{server_name}' not found")

        result = await call_mcp_tool(server_name, tool_name, arguments)

        return ToolCallResponse(
            success=True,
            result=result,
            tool_name=tool_name,
            server_name=server_name
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in direct invoke: {e}")
        return ToolCallResponse(
            success=False,
            error=str(e)
        )


# ============================================================================
# Utility Endpoints (Smart Defaults)
# ============================================================================

@app.get("/util/compartments/resolve/{name}")
async def resolve_compartment_name(name: str):
    """
    Resolve compartment name to OCID.

    Supports:
    - Exact name: "Adrian_Birzu"
    - Case-insensitive: "adrian_birzu"
    - Partial match: "adrian"
    - OCID passthrough
    """
    resolver = CompartmentResolver(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    ocid = await resolver.resolve(name)
    if ocid:
        info = await resolver.get_info(name)
        return {
            "name": name,
            "ocid": ocid,
            "resolved_name": info.name if info else name,
        }
    raise HTTPException(status_code=404, detail=f"Compartment not found: {name}")


@app.get("/util/compartments/search")
async def search_compartments(pattern: str):
    """Search compartments by name pattern"""
    resolver = CompartmentResolver(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    results = await resolver.search(pattern)
    return {
        "pattern": pattern,
        "count": len(results),
        "compartments": [
            {"name": c.name, "ocid": c.ocid, "description": c.description}
            for c in results[:50]  # Limit to 50 results
        ]
    }


@app.get("/util/instances/{compartment}")
async def get_instances_by_compartment(compartment: str):
    """
    List instances in a compartment by name.

    Automatically resolves compartment name to OCID.
    """
    helper = InstanceHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    instances = await helper.list_instances(compartment)
    return {
        "compartment": compartment,
        "count": len(instances),
        "instances": instances
    }


@app.get("/util/instances/{compartment}/summary")
async def get_instances_summary_endpoint(compartment: str):
    """
    Get instance summary for a compartment.

    Returns counts by state and shape family.
    """
    helper = InstanceHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    return await helper.get_instances_summary(compartment)


@app.get("/util/instances/{compartment}/stopped")
async def get_stopped_instances(compartment: str, days: int = 30):
    """
    Find stopped instances in a compartment.

    Useful for cost optimization.
    """
    helper = InstanceHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    stopped = await helper.find_stopped_instances(compartment, days)
    return {
        "compartment": compartment,
        "stopped_for_days": days,
        "count": len(stopped),
        "instances": stopped
    }


@app.get("/util/cost/{compartment}")
async def get_cost_by_compartment(compartment: str, days: int = 7):
    """
    Get cost for a compartment with smart defaults.

    Automatically resolves compartment name and sets time range.
    """
    helper = CostHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    return await helper.get_compartment_cost(compartment, days)


@app.get("/util/cost/summary")
async def get_cost_summary_smart(compartment: Optional[str] = None, days: int = 7):
    """
    Get cost summary with smart defaults.

    If compartment is specified, filters to that compartment.
    """
    helper = CostHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    return await helper.get_cost_summary(compartment, days)


# ============================================================================
# Network Utility Endpoints
# ============================================================================

@app.get("/util/network/{compartment}/vcns")
async def get_vcns_by_compartment(compartment: str):
    """List VCNs in a compartment by name."""
    helper = NetworkHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    vcns = await helper.list_vcns(compartment)
    return {"compartment": compartment, "count": len(vcns), "vcns": vcns}


@app.get("/util/network/{compartment}/summary")
async def get_network_summary_endpoint(compartment: str):
    """Get network summary for a compartment."""
    helper = NetworkHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    return await helper.get_network_summary(compartment)


# ============================================================================
# Security Utility Endpoints
# ============================================================================

@app.get("/util/security/{compartment}/policies")
async def get_policies_by_compartment(compartment: str):
    """List IAM policies in a compartment by name."""
    helper = SecurityHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    policies = await helper.list_policies(compartment)
    return {"compartment": compartment, "count": len(policies), "policies": policies}


@app.get("/util/security/{compartment}/cloud-guard")
async def get_cloud_guard_problems_endpoint(compartment: str, state: str = "ACTIVE"):
    """Get Cloud Guard problems for a compartment. State: ACTIVE or INACTIVE"""
    helper = SecurityHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    return await helper.list_cloud_guard_problems(compartment, state)


@app.get("/util/security/{compartment}/summary")
async def get_security_summary_endpoint(compartment: str):
    """Get security summary for a compartment."""
    helper = SecurityHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    return await helper.get_security_summary(compartment)


# ============================================================================
# Database Utility Endpoints
# ============================================================================

@app.get("/util/database/{compartment}/adb")
async def get_autonomous_databases(compartment: str):
    """List Autonomous Databases in a compartment by name."""
    helper = DatabaseHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    adbs = await helper.list_autonomous_databases(compartment)
    return {"compartment": compartment, "count": len(adbs), "autonomous_databases": adbs}


@app.get("/util/database/{compartment}/summary")
async def get_database_summary_endpoint(compartment: str):
    """Get database summary for a compartment."""
    helper = DatabaseHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    return await helper.get_database_summary(compartment)


# ============================================================================
# Storage Utility Endpoints
# ============================================================================

@app.get("/util/storage/{compartment}/volumes")
async def get_volumes_by_compartment(compartment: str):
    """List block volumes in a compartment by name."""
    helper = StorageHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    volumes = await helper.list_volumes(compartment)
    return {"compartment": compartment, "count": len(volumes), "volumes": volumes}


@app.get("/util/storage/{compartment}/summary")
async def get_storage_summary_endpoint(compartment: str):
    """Get storage summary for a compartment."""
    helper = StorageHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    return await helper.get_storage_summary(compartment)


# ============================================================================
# Load Balancer Utility Endpoints
# ============================================================================

@app.get("/util/loadbalancer/{compartment}")
async def get_loadbalancers_by_compartment(compartment: str):
    """List load balancers in a compartment by name."""
    helper = LoadBalancerHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    lbs = await helper.list_load_balancers(compartment)
    return {"compartment": compartment, "count": len(lbs), "load_balancers": lbs}


@app.get("/util/loadbalancer/{compartment}/summary")
async def get_loadbalancer_summary_endpoint(compartment: str):
    """Get load balancer summary for a compartment."""
    helper = LoadBalancerHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    return await helper.get_loadbalancer_summary(compartment)


# ============================================================================
# Observability Utility Endpoints
# ============================================================================

@app.get("/util/observability/{compartment}/alarms")
async def get_alarms_by_compartment(compartment: str):
    """List alarms in a compartment by name."""
    helper = ObservabilityHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    alarms = await helper.list_alarms(compartment)
    return {"compartment": compartment, "count": len(alarms), "alarms": alarms}


@app.get("/util/observability/{compartment}/summary")
async def get_observability_summary_endpoint(compartment: str):
    """Get observability summary for a compartment."""
    helper = ObservabilityHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    return await helper.get_observability_summary(compartment)


# ============================================================================
# Unified Resource Summary Endpoint
# ============================================================================

@app.get("/util/summary/{compartment}")
async def get_full_resource_summary(compartment: str):
    """
    Get complete resource summary for a compartment across all services.

    Returns counts and details for compute, network, security, database,
    storage, load balancers, and observability.
    """
    helper = ResourceSummaryHelper(f"http://localhost:{os.getenv('MCP_GATEWAY_PORT', '8080')}")
    return await helper.get_full_summary(compartment)


# ============================================================================
# Server Management Endpoints
# ============================================================================

@app.post("/servers/add/stdio")
async def add_stdio_server(
    name: str,
    command: str,
    args: List[str],
    cwd: Optional[str] = None,
    env: Optional[Dict[str, str]] = None
):
    """Dynamically add a STDIO server"""
    registry = get_server_registry()
    registry.add_stdio_server(name, command, args, cwd, env or {})
    return {"status": "added", "server": name, "type": "stdio"}


@app.post("/servers/add/http")
async def add_http_server(
    name: str,
    url: str,
    headers: Optional[Dict[str, str]] = None
):
    """Dynamically add an HTTP server"""
    registry = get_server_registry()
    registry.add_http_server(name, url, headers)
    return {"status": "added", "server": name, "type": "http"}


@app.post("/servers/add/gateway")
async def add_gateway_server(
    name: str,
    gateway_url: str,
    server_name: Optional[str] = None
):
    """Dynamically add a gateway-proxied server"""
    registry = get_server_registry()
    registry.add_gateway_server(name, gateway_url, server_name)
    return {"status": "added", "server": name, "type": "gateway"}


@app.delete("/servers/{server_name}")
async def remove_server(server_name: str):
    """Remove a server from configuration"""
    registry = get_server_registry()
    if server_name not in registry.servers:
        raise HTTPException(status_code=404, detail=f"Server '{server_name}' not found")

    del registry.servers[server_name]
    return {"status": "removed", "server": server_name}


# ============================================================================
# Main Entry Point
# ============================================================================

@app.on_event("startup")
async def startup_event():
    """Initialize registry on startup"""
    logger.info("Initializing server registry...")
    registry = initialize_registry()
    logger.info(f"Configured {len(registry.list_servers())} servers")
    logger.info(f"Server types: {[registry.get_server(s).type.value for s in registry.list_servers()]}")


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("MCP_GATEWAY_PORT", "8080"))
    host = os.getenv("MCP_GATEWAY_HOST", "0.0.0.0")

    logger.info(f"Starting MCP HTTP Gateway on {host}:{port}")

    uvicorn.run(app, host=host, port=port)
