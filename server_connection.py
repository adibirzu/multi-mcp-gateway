"""
MCP Server Connection Factory

Creates and manages connections to MCP servers based on their configuration:
- STDIO: Local process communication via stdin/stdout
- HTTP: Remote HTTP endpoint communication
- SSE: Remote Server-Sent Events communication
- Gateway: Proxied through MCP HTTP gateway

Usage:
    from server_connection import MCPConnection, connect_to_server

    # Connect to a specific server
    async with connect_to_server("oci-cost") as conn:
        tools = await conn.list_tools()
        result = await conn.call_tool("healthcheck", {})

    # Or use the connection manager directly
    manager = MCPConnectionManager()
    await manager.initialize()
    result = await manager.call_tool("oci-cost", "healthcheck", {})
"""
import asyncio
import logging
from typing import Dict, Any, Optional, List
from abc import ABC, abstractmethod
from contextlib import asynccontextmanager

import httpx

from server_config import (
    ServerConfig,
    StdioServerConfig,
    HttpServerConfig,
    SseServerConfig,
    GatewayServerConfig,
    ServerType,
    AuthType,
    AuthConfig,
    OAuth2Config,
    MCPServerRegistry,
    get_registry,
)

logger = logging.getLogger(__name__)


async def get_oauth2_token(auth: AuthConfig) -> str:
    """
    Fetch OAuth 2.0 access token using client credentials flow.

    Handles token caching and refresh automatically.
    """
    import time

    if not auth.oauth2:
        raise ValueError("OAuth2 config not provided")

    oauth2 = auth.oauth2

    # Check if we have a cached, valid token
    if oauth2._access_token and oauth2._token_expiry:
        if time.time() < oauth2._token_expiry - 60:  # 60s buffer
            return oauth2._access_token

    # Fetch new token
    async with httpx.AsyncClient() as client:
        data = {
            "grant_type": "client_credentials",
            "client_id": oauth2.client_id,
            "client_secret": oauth2.client_secret,
        }
        if oauth2.scope:
            data["scope"] = oauth2.scope
        if oauth2.audience:
            data["audience"] = oauth2.audience

        response = await client.post(
            oauth2.token_url,
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"}
        )
        response.raise_for_status()
        token_data = response.json()

        # Cache the token
        oauth2._access_token = token_data["access_token"]
        expires_in = token_data.get("expires_in", 3600)
        oauth2._token_expiry = time.time() + expires_in

        logger.info(f"Fetched new OAuth2 token, expires in {expires_in}s")
        return oauth2._access_token


async def get_auth_headers(auth: AuthConfig) -> Dict[str, str]:
    """Get authentication headers based on auth config."""
    headers = {}

    if auth.type == AuthType.BEARER:
        headers["Authorization"] = f"Bearer {auth.token}"
    elif auth.type == AuthType.BASIC:
        import base64
        credentials = base64.b64encode(
            f"{auth.username}:{auth.password}".encode()
        ).decode()
        headers["Authorization"] = f"Basic {credentials}"
    elif auth.type == AuthType.API_KEY:
        headers[auth.api_key_header] = auth.api_key
    elif auth.type == AuthType.OAUTH2_CLIENT:
        token = await get_oauth2_token(auth)
        headers["Authorization"] = f"Bearer {token}"
    elif auth.type == AuthType.OAUTH2_TOKEN:
        if auth.oauth2 and auth.oauth2._access_token:
            headers["Authorization"] = f"Bearer {auth.oauth2._access_token}"
        elif auth.token:
            headers["Authorization"] = f"Bearer {auth.token}"

    return headers


class MCPConnection(ABC):
    """Abstract base class for MCP server connections"""

    @abstractmethod
    async def initialize(self) -> None:
        """Initialize the connection"""
        pass

    @abstractmethod
    async def close(self) -> None:
        """Close the connection"""
        pass

    @abstractmethod
    async def list_tools(self) -> List[Dict[str, Any]]:
        """List available tools on the server"""
        pass

    @abstractmethod
    async def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Any:
        """Call a tool on the server"""
        pass

    @abstractmethod
    async def list_resources(self) -> List[Dict[str, Any]]:
        """List available resources on the server"""
        pass

    @abstractmethod
    async def read_resource(self, uri: str) -> Any:
        """Read a resource from the server"""
        pass


class StdioConnection(MCPConnection):
    """Connection to a local STDIO MCP server"""

    def __init__(self, config: StdioServerConfig):
        self.config = config
        self._session = None
        self._read = None
        self._write = None
        self._context = None

    async def initialize(self) -> None:
        """Initialize STDIO connection by spawning the server process"""
        from mcp.client.stdio import stdio_client, StdioServerParameters
        from mcp import ClientSession
        import os

        # Merge environment
        env = {**os.environ, **self.config.env}

        params = StdioServerParameters(
            command=self.config.command,
            args=self.config.args,
            env=env,
            cwd=self.config.cwd,
        )

        logger.info(f"Connecting to STDIO server: {self.config.name}")

        # We need to keep the context alive
        self._stdio_context = stdio_client(server=params)
        self._read, self._write = await self._stdio_context.__aenter__()

        self._session_context = ClientSession(self._read, self._write)
        self._session = await self._session_context.__aenter__()

        await self._session.initialize()
        logger.info(f"Connected to STDIO server: {self.config.name}")

    async def close(self) -> None:
        """Close the STDIO connection"""
        if self._session_context:
            await self._session_context.__aexit__(None, None, None)
        if self._stdio_context:
            await self._stdio_context.__aexit__(None, None, None)

    async def list_tools(self) -> List[Dict[str, Any]]:
        """List tools from STDIO server"""
        if not self._session:
            raise RuntimeError("Connection not initialized")

        response = await self._session.list_tools()
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.inputSchema,
            }
            for tool in response.tools
        ]

    async def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Any:
        """Call a tool on STDIO server"""
        if not self._session:
            raise RuntimeError("Connection not initialized")

        result = await self._session.call_tool(tool_name, arguments)

        if result.content:
            if isinstance(result.content, list) and len(result.content) > 0:
                content = result.content[0]
                return content.text if hasattr(content, 'text') else str(content)
            return str(result.content)
        return None

    async def list_resources(self) -> List[Dict[str, Any]]:
        """List resources from STDIO server"""
        if not self._session:
            raise RuntimeError("Connection not initialized")

        response = await self._session.list_resources()
        return [
            {
                "uri": res.uri,
                "name": res.name,
                "description": getattr(res, "description", None),
                "mime_type": getattr(res, "mimeType", None),
            }
            for res in response.resources
        ]

    async def read_resource(self, uri: str) -> Any:
        """Read a resource from STDIO server"""
        if not self._session:
            raise RuntimeError("Connection not initialized")

        result = await self._session.read_resource(uri)
        if result.contents:
            content = result.contents[0]
            return content.text if hasattr(content, 'text') else str(content)
        return None


class HttpConnection(MCPConnection):
    """Connection to a remote HTTP MCP server"""

    def __init__(self, config: HttpServerConfig):
        self.config = config
        self._client: Optional[httpx.AsyncClient] = None

    async def initialize(self) -> None:
        """Initialize HTTP connection with OAuth 2.0 support"""
        headers = dict(self.config.headers)

        # Add authentication headers (supports OAuth 2.0)
        auth_headers = await get_auth_headers(self.config.auth)
        headers.update(auth_headers)

        self._client = httpx.AsyncClient(
            base_url=self.config.url,
            headers=headers,
            timeout=self.config.timeout,
            verify=self.config.verify_ssl,
        )

        logger.info(f"Connected to HTTP server: {self.config.name} at {self.config.url}")

    async def close(self) -> None:
        """Close HTTP connection"""
        if self._client:
            await self._client.aclose()

    async def list_tools(self) -> List[Dict[str, Any]]:
        """List tools from HTTP server"""
        if not self._client:
            raise RuntimeError("Connection not initialized")

        response = await self._client.get("/tools")
        response.raise_for_status()
        data = response.json()
        return data.get("tools", [])

    async def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Any:
        """Call a tool on HTTP server"""
        if not self._client:
            raise RuntimeError("Connection not initialized")

        response = await self._client.post(
            f"/tools/{tool_name}",
            json={"arguments": arguments}
        )
        response.raise_for_status()
        data = response.json()

        if not data.get("success"):
            raise RuntimeError(data.get("error", "Unknown error"))

        return data.get("result")

    async def list_resources(self) -> List[Dict[str, Any]]:
        """List resources from HTTP server"""
        if not self._client:
            raise RuntimeError("Connection not initialized")

        response = await self._client.get("/resources")
        response.raise_for_status()
        data = response.json()
        return data.get("resources", [])

    async def read_resource(self, uri: str) -> Any:
        """Read a resource from HTTP server"""
        if not self._client:
            raise RuntimeError("Connection not initialized")

        response = await self._client.get(
            "/resources/read",
            params={"uri": uri}
        )
        response.raise_for_status()
        data = response.json()
        return data.get("content")


class SseConnection(MCPConnection):
    """Connection to a remote SSE MCP server"""

    def __init__(self, config: SseServerConfig):
        self.config = config
        self._session = None
        self._context = None

    async def initialize(self) -> None:
        """Initialize SSE connection with OAuth 2.0 support"""
        try:
            from mcp.client.sse import sse_client
            from mcp import ClientSession

            headers = dict(self.config.headers)
            # Add authentication headers (supports OAuth 2.0)
            auth_headers = await get_auth_headers(self.config.auth)
            headers.update(auth_headers)

            self._sse_context = sse_client(
                url=self.config.url,
                headers=headers,
            )
            self._read, self._write = await self._sse_context.__aenter__()

            self._session_context = ClientSession(self._read, self._write)
            self._session = await self._session_context.__aenter__()

            await self._session.initialize()
            logger.info(f"Connected to SSE server: {self.config.name} at {self.config.url}")

        except ImportError:
            raise RuntimeError("SSE client not available. Install mcp with SSE support.")

    async def close(self) -> None:
        """Close SSE connection"""
        if self._session_context:
            await self._session_context.__aexit__(None, None, None)
        if self._sse_context:
            await self._sse_context.__aexit__(None, None, None)

    async def list_tools(self) -> List[Dict[str, Any]]:
        """List tools from SSE server"""
        if not self._session:
            raise RuntimeError("Connection not initialized")

        response = await self._session.list_tools()
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.inputSchema,
            }
            for tool in response.tools
        ]

    async def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Any:
        """Call a tool on SSE server"""
        if not self._session:
            raise RuntimeError("Connection not initialized")

        result = await self._session.call_tool(tool_name, arguments)

        if result.content:
            if isinstance(result.content, list) and len(result.content) > 0:
                content = result.content[0]
                return content.text if hasattr(content, 'text') else str(content)
            return str(result.content)
        return None

    async def list_resources(self) -> List[Dict[str, Any]]:
        """List resources from SSE server"""
        if not self._session:
            raise RuntimeError("Connection not initialized")

        response = await self._session.list_resources()
        return [
            {
                "uri": res.uri,
                "name": res.name,
            }
            for res in response.resources
        ]

    async def read_resource(self, uri: str) -> Any:
        """Read a resource from SSE server"""
        if not self._session:
            raise RuntimeError("Connection not initialized")

        result = await self._session.read_resource(uri)
        if result.contents:
            content = result.contents[0]
            return content.text if hasattr(content, 'text') else str(content)
        return None


class GatewayConnection(MCPConnection):
    """Connection to MCP server proxied through HTTP gateway"""

    def __init__(self, config: GatewayServerConfig):
        self.config = config
        self._client: Optional[httpx.AsyncClient] = None

    async def initialize(self) -> None:
        """Initialize gateway connection with OAuth 2.0 support"""
        # Add authentication headers (supports OAuth 2.0)
        headers = await get_auth_headers(self.config.auth)

        self._client = httpx.AsyncClient(
            base_url=self.config.gateway_url,
            headers=headers,
            timeout=self.config.timeout,
        )

        # Verify connection
        response = await self._client.get("/health")
        response.raise_for_status()

        logger.info(
            f"Connected to gateway: {self.config.gateway_url} "
            f"(server: {self.config.server_name})"
        )

    async def close(self) -> None:
        """Close gateway connection"""
        if self._client:
            await self._client.aclose()

    async def list_tools(self) -> List[Dict[str, Any]]:
        """List tools via gateway"""
        if not self._client:
            raise RuntimeError("Connection not initialized")

        response = await self._client.get(
            f"/servers/{self.config.server_name}/tools"
        )
        response.raise_for_status()
        data = response.json()
        return data.get("tools", [])

    async def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Any:
        """Call tool via gateway"""
        if not self._client:
            raise RuntimeError("Connection not initialized")

        response = await self._client.post(
            f"/servers/{self.config.server_name}/tools/{tool_name}",
            json={"arguments": arguments}
        )
        response.raise_for_status()
        data = response.json()

        if not data.get("success"):
            raise RuntimeError(data.get("error", "Unknown error"))

        return data.get("result")

    async def list_resources(self) -> List[Dict[str, Any]]:
        """List resources via gateway"""
        if not self._client:
            raise RuntimeError("Connection not initialized")

        response = await self._client.get(
            f"/servers/{self.config.server_name}/resources"
        )
        response.raise_for_status()
        data = response.json()
        return data.get("resources", [])

    async def read_resource(self, uri: str) -> Any:
        """Read resource via gateway"""
        if not self._client:
            raise RuntimeError("Connection not initialized")

        response = await self._client.get(
            f"/servers/{self.config.server_name}/resources/read",
            params={"uri": uri}
        )
        response.raise_for_status()
        data = response.json()
        return data.get("content")


class MCPConnectionFactory:
    """Factory for creating MCP connections based on server type"""

    @staticmethod
    def create(config: ServerConfig) -> MCPConnection:
        """Create appropriate connection for server config"""
        if isinstance(config, StdioServerConfig):
            return StdioConnection(config)
        elif isinstance(config, HttpServerConfig):
            return HttpConnection(config)
        elif isinstance(config, SseServerConfig):
            return SseConnection(config)
        elif isinstance(config, GatewayServerConfig):
            return GatewayConnection(config)
        else:
            raise ValueError(f"Unknown server config type: {type(config)}")


@asynccontextmanager
async def connect_to_server(
    server_name: str,
    registry: Optional[MCPServerRegistry] = None
):
    """
    Context manager for connecting to an MCP server

    Usage:
        async with connect_to_server("oci-cost") as conn:
            tools = await conn.list_tools()
    """
    if registry is None:
        registry = get_registry()

    config = registry.get_server(server_name)
    if not config:
        raise ValueError(f"Unknown server: {server_name}")

    connection = MCPConnectionFactory.create(config)

    try:
        await connection.initialize()
        yield connection
    finally:
        await connection.close()


class MCPConnectionManager:
    """
    Manages multiple MCP server connections

    Provides a unified interface for calling tools across multiple servers,
    with connection pooling and automatic reconnection.

    Usage:
        manager = MCPConnectionManager()
        manager.configure_from_yaml("servers.yaml")
        await manager.initialize()

        result = await manager.call_tool("oci-cost", "healthcheck", {})
        all_tools = await manager.list_all_tools()
    """

    def __init__(self, registry: Optional[MCPServerRegistry] = None):
        self.registry = registry or get_registry()
        self._connections: Dict[str, MCPConnection] = {}
        self._initialized = False

    def configure_from_yaml(self, path: str) -> None:
        """Load server configuration from YAML file"""
        self.registry.load_from_yaml(path)

    def configure_auto_discovery(self, mcp_base_path: str) -> int:
        """Auto-discover local MCP servers"""
        return self.registry.auto_discover_local_servers(mcp_base_path)

    def add_gateway(
        self,
        name: str,
        url: str,
        is_default: bool = False
    ) -> None:
        """Add a gateway configuration"""
        self.registry.add_gateway(name, url, is_default=is_default)

    def add_gateway_server(
        self,
        name: str,
        gateway_url: str,
        server_name: Optional[str] = None
    ) -> None:
        """Add a server that connects through gateway"""
        self.registry.add_gateway_server(name, gateway_url, server_name)

    async def initialize(self, server_names: Optional[List[str]] = None) -> None:
        """
        Initialize connections to specified servers (or all if not specified)

        Note: For STDIO servers, this spawns processes. Consider using
        lazy initialization for large numbers of servers.
        """
        if server_names is None:
            server_names = self.registry.list_servers()

        for name in server_names:
            if name not in self._connections:
                config = self.registry.get_server(name)
                if config:
                    conn = MCPConnectionFactory.create(config)
                    await conn.initialize()
                    self._connections[name] = conn
                    logger.info(f"Initialized connection to: {name}")

        self._initialized = True

    async def get_connection(self, server_name: str) -> MCPConnection:
        """
        Get connection to a server, initializing if needed

        Supports lazy initialization for servers not yet connected.
        """
        if server_name not in self._connections:
            config = self.registry.get_server(server_name)
            if not config:
                raise ValueError(f"Unknown server: {server_name}")

            conn = MCPConnectionFactory.create(config)
            await conn.initialize()
            self._connections[server_name] = conn

        return self._connections[server_name]

    async def call_tool(
        self,
        server_name: str,
        tool_name: str,
        arguments: Dict[str, Any]
    ) -> Any:
        """Call a tool on a specific server"""
        conn = await self.get_connection(server_name)
        return await conn.call_tool(tool_name, arguments)

    async def list_tools(self, server_name: str) -> List[Dict[str, Any]]:
        """List tools on a specific server"""
        conn = await self.get_connection(server_name)
        return await conn.list_tools()

    async def list_resources(self, server_name: str) -> List[Dict[str, Any]]:
        """List resources on a specific server"""
        conn = await self.get_connection(server_name)
        return await conn.list_resources()

    async def read_resource(self, server_name: str, uri: str) -> Any:
        """Read a resource from a specific server"""
        conn = await self.get_connection(server_name)
        return await conn.read_resource(uri)

    async def list_all_tools(self) -> Dict[str, List[Dict[str, Any]]]:
        """List tools across all configured servers"""
        all_tools = {}
        for name in self.registry.list_servers():
            try:
                tools = await self.list_tools(name)
                all_tools[name] = tools
            except Exception as e:
                logger.warning(f"Failed to list tools for {name}: {e}")
                all_tools[name] = []
        return all_tools

    async def close(self) -> None:
        """Close all connections"""
        for name, conn in self._connections.items():
            try:
                await conn.close()
                logger.info(f"Closed connection to: {name}")
            except Exception as e:
                logger.warning(f"Error closing connection to {name}: {e}")

        self._connections.clear()
        self._initialized = False

    async def __aenter__(self):
        """Async context manager entry"""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit"""
        await self.close()


# Convenience function for quick tool invocation
async def invoke_tool(
    server_name: str,
    tool_name: str,
    arguments: Optional[Dict[str, Any]] = None,
    registry: Optional[MCPServerRegistry] = None
) -> Any:
    """
    Quick one-shot tool invocation

    Usage:
        result = await invoke_tool("oci-cost", "healthcheck")
    """
    async with connect_to_server(server_name, registry) as conn:
        return await conn.call_tool(tool_name, arguments or {})
