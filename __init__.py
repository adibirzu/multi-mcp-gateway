"""
Shared Test Infrastructure for MCP Projects

This module provides:
- MCP HTTP Gateway: Exposes MCP tools as HTTP endpoints for OCI GenAI Agent integration
- Server Configuration: Support for local STDIO, remote HTTP/SSE, and gateway-proxied servers
- Server Connection: Factory and management for all server types
- Agentic Platform: Unified interface for multi-strategy connections
- Tool Registration: Scripts to register MCP tools with OCI GenAI Agent
- Integration Tests: Pytest fixtures and tests using real OCI GenAI Agent Runtime

Connection Types:
- STDIO: Local process via stdin/stdout (same host)
- HTTP: Remote HTTP endpoint (distributed)
- SSE: Remote SSE endpoint (streaming)
- Gateway: Proxy through another MCP HTTP gateway (multi-gateway)
"""

__version__ = "2.0.0"

# Core configuration
from server_config import (
    MCPServerRegistry,
    ServerType,
    AuthType,
    AuthConfig,
    StdioServerConfig,
    HttpServerConfig,
    SseServerConfig,
    GatewayServerConfig,
    get_registry,
    configure_from_yaml,
    configure_from_env,
)

# Connection management
from server_connection import (
    MCPConnection,
    StdioConnection,
    HttpConnection,
    SseConnection,
    GatewayConnection,
    MCPConnectionFactory,
    MCPConnectionManager,
    connect_to_server,
    invoke_tool,
)

# Agentic platform
from agentic_platform import (
    AgenticPlatform,
    PlatformConfig,
    ConnectionStrategy,
    create_platform,
    quick_tool_call,
)

__all__ = [
    # Version
    "__version__",
    # Server configuration
    "MCPServerRegistry",
    "ServerType",
    "AuthType",
    "AuthConfig",
    "StdioServerConfig",
    "HttpServerConfig",
    "SseServerConfig",
    "GatewayServerConfig",
    "get_registry",
    "configure_from_yaml",
    "configure_from_env",
    # Connection management
    "MCPConnection",
    "StdioConnection",
    "HttpConnection",
    "SseConnection",
    "GatewayConnection",
    "MCPConnectionFactory",
    "MCPConnectionManager",
    "connect_to_server",
    "invoke_tool",
    # Agentic platform
    "AgenticPlatform",
    "PlatformConfig",
    "ConnectionStrategy",
    "create_platform",
    "quick_tool_call",
]
