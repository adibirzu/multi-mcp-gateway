"""
Agentic Platform Integration Module

Provides unified access to MCP servers through multiple connection strategies:
1. Direct STDIO - Connect directly to local MCP servers
2. Direct HTTP/SSE - Connect directly to remote MCP servers
3. Gateway - Connect through centralized MCP HTTP gateway
4. Agent - Use OCI GenAI Agent as orchestrator

The platform automatically selects the best connection strategy based on
configuration and availability.

Architecture:

    ┌─────────────────────────────────────────────────────────────────────┐
    │                        Agentic Platform                             │
    │  ┌───────────────────────────────────────────────────────────────┐  │
    │  │                    Connection Router                          │  │
    │  │   - Selects best connection strategy per server               │  │
    │  │   - Handles failover and retry logic                          │  │
    │  │   - Caches connections for performance                        │  │
    │  └───────────────────────────────────────────────────────────────┘  │
    │                              │                                       │
    │     ┌───────────────────────┼────────────────────────┐              │
    │     ▼                       ▼                        ▼              │
    │  ┌──────────┐         ┌──────────┐            ┌──────────────┐     │
    │  │  STDIO   │         │ Gateway  │            │ OCI GenAI    │     │
    │  │ Direct   │         │ Proxy    │            │ Agent        │     │
    │  └──────────┘         └──────────┘            └──────────────┘     │
    │       │                     │                        │              │
    │       ▼                     ▼                        ▼              │
    │  ┌──────────┐         ┌──────────┐            ┌──────────────┐     │
    │  │ Local    │         │ Gateway  │            │ Agent Tools  │     │
    │  │ MCP      │         │ Server   │            │ (HTTP        │     │
    │  │ Servers  │         │          │            │ Endpoint)    │     │
    │  └──────────┘         └──────────┘            └──────────────┘     │
    └─────────────────────────────────────────────────────────────────────┘

Usage:
    from agentic_platform import AgenticPlatform, ConnectionStrategy

    # Initialize platform
    platform = AgenticPlatform()

    # Configure servers
    platform.configure_from_yaml("servers.yaml")
    # or
    platform.auto_discover("/path/to/mcp/projects")
    # or
    platform.add_gateway("http://gateway:8080")

    # Use the platform
    async with platform:
        # List all available tools across all servers
        all_tools = await platform.list_all_tools()

        # Call a tool (platform selects best connection)
        result = await platform.call_tool("oci-cost", "healthcheck", {})

        # Or use specific strategy
        result = await platform.call_tool(
            "oci-cost", "healthcheck", {},
            strategy=ConnectionStrategy.GATEWAY
        )

        # Use through OCI GenAI Agent (for real LLM integration)
        response = await platform.agent_chat(
            "What are my OCI costs for the last 7 days?"
        )
"""
import os
import asyncio
import logging
from typing import Dict, Any, Optional, List, Union
from enum import Enum
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from server_config import (
    MCPServerRegistry,
    ServerType,
    StdioServerConfig,
    HttpServerConfig,
    SseServerConfig,
    GatewayServerConfig,
    get_registry,
)
from server_connection import (
    MCPConnectionManager,
    MCPConnection,
    connect_to_server,
)

logger = logging.getLogger(__name__)


class ConnectionStrategy(Enum):
    """Strategy for connecting to MCP servers"""
    AUTO = "auto"           # Automatically select best strategy
    DIRECT = "direct"       # Direct connection (STDIO/HTTP/SSE)
    GATEWAY = "gateway"     # Through MCP HTTP gateway
    AGENT = "agent"         # Through OCI GenAI Agent


@dataclass
class PlatformConfig:
    """Configuration for the agentic platform"""
    # Default gateway URL
    gateway_url: Optional[str] = None

    # OCI GenAI Agent configuration
    agent_endpoint_id: Optional[str] = None
    agent_region: str = "uk-london-1"
    agent_profile: str = "DEFAULT"

    # Connection preferences
    default_strategy: ConnectionStrategy = ConnectionStrategy.AUTO
    connection_timeout: float = 60.0
    retry_count: int = 3
    retry_delay: float = 1.0

    # Feature flags
    enable_caching: bool = True
    cache_ttl: float = 300.0  # 5 minutes

    @classmethod
    def from_env(cls) -> "PlatformConfig":
        """Create config from environment variables"""
        return cls(
            gateway_url=os.getenv("MCP_GATEWAY_URL"),
            agent_endpoint_id=os.getenv("FINOPS_AGENT_ENDPOINT_ID"),
            agent_region=os.getenv("OCI_REGION", "uk-london-1"),
            agent_profile=os.getenv("OCI_PROFILE", "DEFAULT"),
            default_strategy=ConnectionStrategy(
                os.getenv("MCP_CONNECTION_STRATEGY", "auto")
            ),
            connection_timeout=float(os.getenv("MCP_TIMEOUT", "60")),
        )


class AgenticPlatform:
    """
    Unified platform for accessing MCP servers through multiple strategies

    This is the main entry point for interacting with MCP servers in the
    agentic platform. It provides:
    - Unified interface across all connection types
    - Automatic connection strategy selection
    - Connection pooling and caching
    - Failover and retry logic
    - OCI GenAI Agent integration
    """

    def __init__(
        self,
        config: Optional[PlatformConfig] = None,
        registry: Optional[MCPServerRegistry] = None
    ):
        self.config = config or PlatformConfig.from_env()
        self.registry = registry or get_registry()

        # Connection managers for different strategies
        self._direct_manager: Optional[MCPConnectionManager] = None
        self._gateway_client: Optional[httpx.AsyncClient] = None
        self._agent_client = None  # Lazy loaded

        # Tool cache
        self._tool_cache: Dict[str, List[Dict[str, Any]]] = {}
        self._cache_timestamps: Dict[str, float] = {}

        self._initialized = False

    # =========================================================================
    # Configuration Methods
    # =========================================================================

    def configure_from_yaml(self, path: Union[str, Path]) -> None:
        """Load server configuration from YAML file"""
        self.registry.load_from_yaml(path)

    def configure_from_dict(self, config: Dict[str, Any]) -> None:
        """Load server configuration from dictionary"""
        self.registry.load_from_dict(config)

    def auto_discover(self, mcp_base_path: Union[str, Path]) -> int:
        """Auto-discover local MCP servers"""
        return self.registry.auto_discover_local_servers(mcp_base_path)

    def add_gateway(
        self,
        url: str,
        name: str = "default",
        is_default: bool = True
    ) -> None:
        """Add a gateway configuration"""
        self.registry.add_gateway(name, url, is_default=is_default)
        self.config.gateway_url = url

    def add_stdio_server(
        self,
        name: str,
        command: str,
        args: List[str],
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None
    ) -> None:
        """Add a local STDIO server"""
        self.registry.add_stdio_server(name, command, args, cwd, env)

    def add_http_server(
        self,
        name: str,
        url: str,
        headers: Optional[Dict[str, str]] = None
    ) -> None:
        """Add a remote HTTP server"""
        self.registry.add_http_server(name, url, headers)

    def add_gateway_server(
        self,
        name: str,
        gateway_url: Optional[str] = None,
        server_name: Optional[str] = None
    ) -> None:
        """Add a server that connects through gateway"""
        gateway_url = gateway_url or self.config.gateway_url
        if not gateway_url:
            raise ValueError("No gateway URL configured")
        self.registry.add_gateway_server(name, gateway_url, server_name)

    def configure_agent(
        self,
        endpoint_id: str,
        region: Optional[str] = None,
        profile: Optional[str] = None
    ) -> None:
        """Configure OCI GenAI Agent"""
        self.config.agent_endpoint_id = endpoint_id
        if region:
            self.config.agent_region = region
        if profile:
            self.config.agent_profile = profile

    # =========================================================================
    # Initialization
    # =========================================================================

    async def initialize(self) -> None:
        """Initialize the platform connections"""
        if self._initialized:
            return

        # Initialize direct connection manager
        self._direct_manager = MCPConnectionManager(self.registry)

        # Initialize gateway client if configured
        if self.config.gateway_url:
            self._gateway_client = httpx.AsyncClient(
                base_url=self.config.gateway_url,
                timeout=self.config.connection_timeout,
            )

        self._initialized = True
        logger.info("Agentic platform initialized")

    async def close(self) -> None:
        """Close all connections"""
        if self._direct_manager:
            await self._direct_manager.close()

        if self._gateway_client:
            await self._gateway_client.aclose()

        self._initialized = False

    async def __aenter__(self):
        await self.initialize()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    # =========================================================================
    # Strategy Selection
    # =========================================================================

    def _select_strategy(
        self,
        server_name: str,
        requested_strategy: Optional[ConnectionStrategy] = None
    ) -> ConnectionStrategy:
        """
        Select the best connection strategy for a server

        Strategy selection logic:
        1. If strategy explicitly requested, use it (if available)
        2. If server is configured as gateway type, use gateway
        3. If server is local (STDIO), prefer direct
        4. If server is remote (HTTP/SSE), prefer direct
        5. If gateway is available, use gateway as fallback
        """
        # Use requested strategy if specified
        if requested_strategy and requested_strategy != ConnectionStrategy.AUTO:
            return requested_strategy

        # Use default if not auto
        if self.config.default_strategy != ConnectionStrategy.AUTO:
            return self.config.default_strategy

        # Get server config
        config = self.registry.get_server(server_name)
        if not config:
            # Server not configured locally, try gateway
            if self.config.gateway_url:
                return ConnectionStrategy.GATEWAY
            raise ValueError(f"Unknown server: {server_name}")

        # Select based on server type
        if config.type == ServerType.GATEWAY:
            return ConnectionStrategy.GATEWAY
        elif config.type in (ServerType.STDIO, ServerType.HTTP, ServerType.SSE):
            return ConnectionStrategy.DIRECT
        else:
            return ConnectionStrategy.GATEWAY

    # =========================================================================
    # Tool Operations
    # =========================================================================

    async def list_servers(self) -> List[str]:
        """List all available servers"""
        servers = set(self.registry.list_servers())

        # Also query gateway if available
        if self.config.gateway_url and self._gateway_client:
            try:
                response = await self._gateway_client.get("/servers")
                if response.status_code == 200:
                    data = response.json()
                    for server in data.get("servers", []):
                        servers.add(server.get("name", server) if isinstance(server, dict) else server)
            except Exception as e:
                logger.warning(f"Failed to query gateway servers: {e}")

        return list(servers)

    async def list_tools(
        self,
        server_name: str,
        strategy: Optional[ConnectionStrategy] = None
    ) -> List[Dict[str, Any]]:
        """List tools on a specific server"""
        if not self._initialized:
            await self.initialize()

        # Check cache
        cache_key = f"{server_name}:tools"
        if self.config.enable_caching and cache_key in self._tool_cache:
            import time
            if time.time() - self._cache_timestamps.get(cache_key, 0) < self.config.cache_ttl:
                return self._tool_cache[cache_key]

        selected_strategy = self._select_strategy(server_name, strategy)

        if selected_strategy == ConnectionStrategy.DIRECT:
            tools = await self._list_tools_direct(server_name)
        elif selected_strategy == ConnectionStrategy.GATEWAY:
            tools = await self._list_tools_gateway(server_name)
        elif selected_strategy == ConnectionStrategy.AGENT:
            # Agent doesn't have direct tool listing, use gateway
            tools = await self._list_tools_gateway(server_name)
        else:
            tools = await self._list_tools_direct(server_name)

        # Update cache
        if self.config.enable_caching:
            import time
            self._tool_cache[cache_key] = tools
            self._cache_timestamps[cache_key] = time.time()

        return tools

    async def _list_tools_direct(self, server_name: str) -> List[Dict[str, Any]]:
        """List tools via direct connection"""
        async with connect_to_server(server_name, self.registry) as conn:
            return await conn.list_tools()

    async def _list_tools_gateway(self, server_name: str) -> List[Dict[str, Any]]:
        """List tools via gateway"""
        if not self._gateway_client:
            raise RuntimeError("Gateway not configured")

        response = await self._gateway_client.get(f"/servers/{server_name}/tools")
        response.raise_for_status()
        data = response.json()
        return data.get("tools", [])

    async def list_all_tools(self) -> Dict[str, List[Dict[str, Any]]]:
        """List tools across all servers"""
        servers = await self.list_servers()
        all_tools = {}

        for server in servers:
            try:
                tools = await self.list_tools(server)
                all_tools[server] = tools
            except Exception as e:
                logger.warning(f"Failed to list tools for {server}: {e}")
                all_tools[server] = []

        return all_tools

    async def call_tool(
        self,
        server_name: str,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
        strategy: Optional[ConnectionStrategy] = None
    ) -> Any:
        """
        Call a tool on an MCP server

        Args:
            server_name: Name of the MCP server
            tool_name: Name of the tool to call
            arguments: Tool arguments
            strategy: Connection strategy (auto-selected if not specified)

        Returns:
            Tool result
        """
        if not self._initialized:
            await self.initialize()

        arguments = arguments or {}
        selected_strategy = self._select_strategy(server_name, strategy)

        logger.info(
            f"Calling tool {server_name}/{tool_name} "
            f"(strategy: {selected_strategy.value})"
        )

        # Retry logic
        last_error = None
        for attempt in range(self.config.retry_count):
            try:
                if selected_strategy == ConnectionStrategy.DIRECT:
                    return await self._call_tool_direct(server_name, tool_name, arguments)
                elif selected_strategy == ConnectionStrategy.GATEWAY:
                    return await self._call_tool_gateway(server_name, tool_name, arguments)
                elif selected_strategy == ConnectionStrategy.AGENT:
                    return await self._call_tool_agent(server_name, tool_name, arguments)
                else:
                    return await self._call_tool_direct(server_name, tool_name, arguments)

            except Exception as e:
                last_error = e
                logger.warning(
                    f"Tool call failed (attempt {attempt + 1}/{self.config.retry_count}): {e}"
                )
                if attempt < self.config.retry_count - 1:
                    await asyncio.sleep(self.config.retry_delay)

        raise last_error

    async def _call_tool_direct(
        self,
        server_name: str,
        tool_name: str,
        arguments: Dict[str, Any]
    ) -> Any:
        """Call tool via direct connection"""
        async with connect_to_server(server_name, self.registry) as conn:
            return await conn.call_tool(tool_name, arguments)

    async def _call_tool_gateway(
        self,
        server_name: str,
        tool_name: str,
        arguments: Dict[str, Any]
    ) -> Any:
        """Call tool via gateway"""
        if not self._gateway_client:
            raise RuntimeError("Gateway not configured")

        response = await self._gateway_client.post(
            f"/servers/{server_name}/tools/{tool_name}",
            json={"arguments": arguments}
        )
        response.raise_for_status()
        data = response.json()

        if not data.get("success"):
            raise RuntimeError(data.get("error", "Unknown error"))

        return data.get("result")

    async def _call_tool_agent(
        self,
        server_name: str,
        tool_name: str,
        arguments: Dict[str, Any]
    ) -> Any:
        """
        Call tool through OCI GenAI Agent

        This routes the tool call through the Agent, which may:
        1. Call the tool directly via HTTP endpoint
        2. Include tool result in LLM reasoning
        """
        # For now, fall back to gateway (Agent uses gateway as HTTP endpoint)
        return await self._call_tool_gateway(server_name, tool_name, arguments)

    # =========================================================================
    # Agent Chat Operations
    # =========================================================================

    async def agent_chat(
        self,
        message: str,
        session_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Send a chat message to OCI GenAI Agent

        The Agent will:
        1. Process the message with LLM
        2. Identify relevant tools to call
        3. Execute tools via HTTP endpoint (gateway)
        4. Return synthesized response

        Args:
            message: User message
            session_id: Optional session ID for conversation continuity

        Returns:
            Agent response with text and metadata
        """
        if not self.config.agent_endpoint_id:
            raise RuntimeError("Agent endpoint not configured")

        # Lazy load agent client
        if self._agent_client is None:
            self._agent_client = await self._create_agent_client()

        # Create or reuse session
        if session_id is None:
            session = await self._create_agent_session()
            session_id = session["id"]

        # Send message
        return await self._send_agent_message(session_id, message)

    async def _create_agent_client(self):
        """Create OCI GenAI Agent client"""
        try:
            import oci
        except ImportError:
            raise RuntimeError("OCI SDK not installed. Install with: pip install oci")

        config = oci.config.from_file(profile_name=self.config.agent_profile)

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
        client.base_client.set_region(self.config.agent_region)
        client.base_client.timeout = (10, self.config.connection_timeout)

        return client

    async def _create_agent_session(self) -> Dict[str, str]:
        """Create a new agent session"""
        import oci

        session_details = oci.generative_ai_agent_runtime.models.CreateSessionDetails(
            display_name="agentic-platform-session"
        )

        response = self._agent_client.create_session(
            agent_endpoint_id=self.config.agent_endpoint_id,
            create_session_details=session_details
        )

        return {"id": response.data.id}

    async def _send_agent_message(
        self,
        session_id: str,
        message: str
    ) -> Dict[str, Any]:
        """Send message to agent and get response"""
        import oci

        chat_details = oci.generative_ai_agent_runtime.models.ChatDetails(
            user_message=message,
            session_id=session_id,
            should_stream=False
        )

        response = self._agent_client.chat(
            agent_endpoint_id=self.config.agent_endpoint_id,
            chat_details=chat_details
        )

        # Extract response text
        content = response.data.message.content
        if isinstance(content, list):
            text = content[0].text if content else ""
        else:
            text = content.text if hasattr(content, 'text') else str(content)

        return {
            "text": text,
            "session_id": session_id,
            "citations": getattr(response.data.message, 'citations', []),
            "trace": getattr(response.data, 'trace', None),
        }

    # =========================================================================
    # Resource Operations
    # =========================================================================

    async def list_resources(
        self,
        server_name: str,
        strategy: Optional[ConnectionStrategy] = None
    ) -> List[Dict[str, Any]]:
        """List resources on a server"""
        if not self._initialized:
            await self.initialize()

        selected_strategy = self._select_strategy(server_name, strategy)

        if selected_strategy == ConnectionStrategy.DIRECT:
            async with connect_to_server(server_name, self.registry) as conn:
                return await conn.list_resources()
        elif selected_strategy == ConnectionStrategy.GATEWAY:
            if not self._gateway_client:
                raise RuntimeError("Gateway not configured")
            response = await self._gateway_client.get(
                f"/servers/{server_name}/resources"
            )
            response.raise_for_status()
            data = response.json()
            return data.get("resources", [])
        else:
            async with connect_to_server(server_name, self.registry) as conn:
                return await conn.list_resources()

    async def read_resource(
        self,
        server_name: str,
        uri: str,
        strategy: Optional[ConnectionStrategy] = None
    ) -> Any:
        """Read a resource from a server"""
        if not self._initialized:
            await self.initialize()

        selected_strategy = self._select_strategy(server_name, strategy)

        if selected_strategy == ConnectionStrategy.DIRECT:
            async with connect_to_server(server_name, self.registry) as conn:
                return await conn.read_resource(uri)
        elif selected_strategy == ConnectionStrategy.GATEWAY:
            if not self._gateway_client:
                raise RuntimeError("Gateway not configured")
            response = await self._gateway_client.get(
                f"/servers/{server_name}/resources/read",
                params={"uri": uri}
            )
            response.raise_for_status()
            data = response.json()
            return data.get("content")
        else:
            async with connect_to_server(server_name, self.registry) as conn:
                return await conn.read_resource(uri)

    # =========================================================================
    # Diagnostic Methods
    # =========================================================================

    async def healthcheck(self) -> Dict[str, Any]:
        """Check platform health"""
        results = {
            "platform": "healthy",
            "gateway": None,
            "agent": None,
            "servers": {},
        }

        # Check gateway
        if self._gateway_client:
            try:
                response = await self._gateway_client.get("/health")
                results["gateway"] = "healthy" if response.status_code == 200 else "unhealthy"
            except Exception as e:
                results["gateway"] = f"error: {e}"

        # Check agent
        if self.config.agent_endpoint_id:
            try:
                if self._agent_client is None:
                    self._agent_client = await self._create_agent_client()
                # Simple check - agent client created successfully
                results["agent"] = "configured"
            except Exception as e:
                results["agent"] = f"error: {e}"

        # Check a sample of servers
        servers = await self.list_servers()
        for server in servers[:5]:  # Check first 5 servers
            try:
                tools = await self.list_tools(server)
                results["servers"][server] = f"healthy ({len(tools)} tools)"
            except Exception as e:
                results["servers"][server] = f"error: {e}"

        return results

    def get_config_summary(self) -> Dict[str, Any]:
        """Get summary of current configuration"""
        return {
            "gateway_url": self.config.gateway_url,
            "agent_endpoint_id": self.config.agent_endpoint_id[:20] + "..." if self.config.agent_endpoint_id else None,
            "agent_region": self.config.agent_region,
            "default_strategy": self.config.default_strategy.value,
            "servers_configured": len(self.registry.list_servers()),
            "gateways_configured": len(self.registry.list_gateways()),
            "server_list": self.registry.list_servers(),
        }


# ============================================================================
# Convenience Functions
# ============================================================================

async def create_platform(
    gateway_url: Optional[str] = None,
    config_path: Optional[str] = None,
    auto_discover_path: Optional[str] = None,
    agent_endpoint_id: Optional[str] = None,
) -> AgenticPlatform:
    """
    Create and initialize an agentic platform

    Args:
        gateway_url: MCP HTTP gateway URL
        config_path: Path to YAML configuration file
        auto_discover_path: Path for auto-discovering local MCP servers
        agent_endpoint_id: OCI GenAI Agent endpoint ID

    Returns:
        Initialized AgenticPlatform
    """
    config = PlatformConfig.from_env()

    if gateway_url:
        config.gateway_url = gateway_url
    if agent_endpoint_id:
        config.agent_endpoint_id = agent_endpoint_id

    platform = AgenticPlatform(config)

    if config_path:
        platform.configure_from_yaml(config_path)

    if auto_discover_path:
        platform.auto_discover(auto_discover_path)

    if gateway_url:
        platform.add_gateway(gateway_url)

    await platform.initialize()
    return platform


async def quick_tool_call(
    server_name: str,
    tool_name: str,
    arguments: Optional[Dict[str, Any]] = None,
    gateway_url: Optional[str] = None,
) -> Any:
    """
    Quick one-shot tool invocation

    Args:
        server_name: Name of the MCP server
        tool_name: Name of the tool
        arguments: Tool arguments
        gateway_url: Optional gateway URL (uses env if not specified)

    Returns:
        Tool result
    """
    gateway_url = gateway_url or os.getenv("MCP_GATEWAY_URL", "http://localhost:8080")

    async with httpx.AsyncClient(base_url=gateway_url, timeout=60.0) as client:
        response = await client.post(
            f"/servers/{server_name}/tools/{tool_name}",
            json={"arguments": arguments or {}}
        )
        response.raise_for_status()
        data = response.json()

        if not data.get("success"):
            raise RuntimeError(data.get("error", "Unknown error"))

        return data.get("result")
