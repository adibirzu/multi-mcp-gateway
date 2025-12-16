"""
MCP Server Configuration Module

Supports multiple server deployment scenarios:
1. Local STDIO servers - spawn process, communicate via stdin/stdout
2. Remote HTTP servers - connect to HTTP endpoint
3. Remote SSE servers - connect to SSE endpoint
4. Gateway-proxied servers - connect through an MCP HTTP gateway

Configuration can be loaded from:
- YAML file (mcp_servers.yaml)
- Environment variables
- Programmatic configuration

Example YAML configuration:
```yaml
servers:
  # Local STDIO server
  oci-cost:
    type: stdio
    command: python
    args: ["-m", "mcp_servers.cost.server"]
    cwd: /path/to/mcp-oci
    env:
      OCI_PROFILE: DEFAULT

  # Remote HTTP server
  remote-cost:
    type: http
    url: https://remote-host:8080/api/mcp
    headers:
      Authorization: Bearer ${API_TOKEN}

  # Remote SSE server
  remote-sse:
    type: sse
    url: https://remote-host:8080/sse

  # Gateway-proxied server
  gateway-cost:
    type: gateway
    gateway_url: https://gateway.example.com:8080
    server_name: oci-cost

gateways:
  default:
    url: http://localhost:8080
    timeout: 60

  production:
    url: https://mcp-gateway.internal:8080
    auth:
      type: bearer
      token: ${GATEWAY_TOKEN}
```
"""
import os
import sys
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List, Union
from dataclasses import dataclass, field
from enum import Enum
import yaml
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)


class ServerType(Enum):
    """Types of MCP server connections"""
    STDIO = "stdio"          # Local process via stdin/stdout
    HTTP = "http"            # Remote HTTP endpoint
    SSE = "sse"              # Remote SSE endpoint
    GATEWAY = "gateway"      # Proxied through MCP HTTP gateway


class AuthType(Enum):
    """Authentication types for remote servers"""
    NONE = "none"
    BEARER = "bearer"
    BASIC = "basic"
    API_KEY = "api_key"
    OCI = "oci"              # OCI Request Signature
    OAUTH2_CLIENT = "oauth2_client"  # OAuth 2.0 Client Credentials
    OAUTH2_TOKEN = "oauth2_token"    # OAuth 2.0 with pre-fetched token


@dataclass
class OAuth2Config:
    """OAuth 2.0 configuration"""
    client_id: Optional[str] = None
    client_secret: Optional[str] = None
    token_url: Optional[str] = None
    scope: Optional[str] = None
    audience: Optional[str] = None
    # Cached token
    _access_token: Optional[str] = None
    _token_expiry: Optional[float] = None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "OAuth2Config":
        if not data:
            return cls()
        return cls(
            client_id=expand_env_vars(data.get("client_id")),
            client_secret=expand_env_vars(data.get("client_secret")),
            token_url=expand_env_vars(data.get("token_url")),
            scope=data.get("scope"),
            audience=data.get("audience"),
        )


@dataclass
class AuthConfig:
    """Authentication configuration"""
    type: AuthType = AuthType.NONE
    token: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    api_key: Optional[str] = None
    api_key_header: str = "X-API-Key"
    oci_profile: str = "DEFAULT"
    oauth2: Optional[OAuth2Config] = None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AuthConfig":
        if not data:
            return cls()
        auth_type = AuthType(data.get("type", "none"))
        oauth2 = None
        if auth_type in (AuthType.OAUTH2_CLIENT, AuthType.OAUTH2_TOKEN):
            oauth2 = OAuth2Config.from_dict(data.get("oauth2", data))
        return cls(
            type=auth_type,
            token=expand_env_vars(data.get("token")),
            username=expand_env_vars(data.get("username")),
            password=expand_env_vars(data.get("password")),
            api_key=expand_env_vars(data.get("api_key")),
            api_key_header=data.get("api_key_header", "X-API-Key"),
            oci_profile=data.get("oci_profile", "DEFAULT"),
            oauth2=oauth2,
        )


@dataclass
class StdioServerConfig:
    """Configuration for local STDIO MCP server"""
    name: str
    type: ServerType = ServerType.STDIO
    command: str = "python"
    args: List[str] = field(default_factory=list)
    cwd: Optional[str] = None
    env: Dict[str, str] = field(default_factory=dict)
    timeout: float = 60.0

    @classmethod
    def from_dict(cls, name: str, data: Dict[str, Any]) -> "StdioServerConfig":
        env = {}
        if "env" in data:
            for k, v in data["env"].items():
                env[k] = expand_env_vars(str(v))

        return cls(
            name=name,
            command=expand_env_vars(data.get("command", "python")),
            args=[expand_env_vars(str(a)) for a in data.get("args", [])],
            cwd=expand_env_vars(data.get("cwd")),
            env=env,
            timeout=data.get("timeout", 60.0),
        )


@dataclass
class HttpServerConfig:
    """Configuration for remote HTTP MCP server"""
    name: str
    type: ServerType = ServerType.HTTP
    url: str = ""
    headers: Dict[str, str] = field(default_factory=dict)
    auth: AuthConfig = field(default_factory=AuthConfig)
    timeout: float = 60.0
    verify_ssl: bool = True

    @classmethod
    def from_dict(cls, name: str, data: Dict[str, Any]) -> "HttpServerConfig":
        headers = {}
        if "headers" in data:
            for k, v in data["headers"].items():
                headers[k] = expand_env_vars(str(v))

        return cls(
            name=name,
            url=expand_env_vars(data.get("url", "")),
            headers=headers,
            auth=AuthConfig.from_dict(data.get("auth", {})),
            timeout=data.get("timeout", 60.0),
            verify_ssl=data.get("verify_ssl", True),
        )


@dataclass
class SseServerConfig:
    """Configuration for remote SSE MCP server"""
    name: str
    type: ServerType = ServerType.SSE
    url: str = ""
    headers: Dict[str, str] = field(default_factory=dict)
    auth: AuthConfig = field(default_factory=AuthConfig)
    timeout: float = 60.0

    @classmethod
    def from_dict(cls, name: str, data: Dict[str, Any]) -> "SseServerConfig":
        headers = {}
        if "headers" in data:
            for k, v in data["headers"].items():
                headers[k] = expand_env_vars(str(v))

        return cls(
            name=name,
            url=expand_env_vars(data.get("url", "")),
            headers=headers,
            auth=AuthConfig.from_dict(data.get("auth", {})),
            timeout=data.get("timeout", 60.0),
        )


@dataclass
class GatewayServerConfig:
    """Configuration for MCP server proxied through gateway"""
    name: str
    type: ServerType = ServerType.GATEWAY
    gateway_url: str = ""
    server_name: str = ""  # Name of server in gateway
    auth: AuthConfig = field(default_factory=AuthConfig)
    timeout: float = 60.0

    @classmethod
    def from_dict(cls, name: str, data: Dict[str, Any]) -> "GatewayServerConfig":
        return cls(
            name=name,
            gateway_url=expand_env_vars(data.get("gateway_url", "")),
            server_name=data.get("server_name", name),
            auth=AuthConfig.from_dict(data.get("auth", {})),
            timeout=data.get("timeout", 60.0),
        )


@dataclass
class GatewayConfig:
    """Configuration for an MCP HTTP gateway"""
    name: str
    url: str
    auth: AuthConfig = field(default_factory=AuthConfig)
    timeout: float = 60.0
    verify_ssl: bool = True

    @classmethod
    def from_dict(cls, name: str, data: Dict[str, Any]) -> "GatewayConfig":
        return cls(
            name=name,
            url=expand_env_vars(data.get("url", "")),
            auth=AuthConfig.from_dict(data.get("auth", {})),
            timeout=data.get("timeout", 60.0),
            verify_ssl=data.get("verify_ssl", True),
        )


ServerConfig = Union[StdioServerConfig, HttpServerConfig, SseServerConfig, GatewayServerConfig]


def expand_env_vars(value: Optional[str]) -> Optional[str]:
    """Expand environment variables in string (${VAR} format)"""
    if value is None:
        return None

    import re

    def replace_var(match):
        var_name = match.group(1)
        return os.environ.get(var_name, "")

    return re.sub(r'\$\{(\w+)\}', replace_var, value)


class MCPServerRegistry:
    """
    Registry of MCP servers supporting multiple deployment scenarios

    Provides a unified interface for:
    - Loading server configurations from YAML/env/code
    - Creating appropriate connections based on server type
    - Managing gateway configurations
    - Auto-discovery of local servers
    """

    def __init__(self):
        self.servers: Dict[str, ServerConfig] = {}
        self.gateways: Dict[str, GatewayConfig] = {}
        self._default_gateway: Optional[str] = None

    def load_from_yaml(self, path: Union[str, Path]) -> None:
        """Load server configurations from YAML file"""
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"Config file not found: {path}")

        with open(path) as f:
            config = yaml.safe_load(f)

        self._load_from_dict(config)

    def load_from_dict(self, config: Dict[str, Any]) -> None:
        """Load server configurations from dictionary"""
        self._load_from_dict(config)

    def _load_from_dict(self, config: Dict[str, Any]) -> None:
        """Internal method to load from dict"""
        # Load gateways
        for name, gateway_data in config.get("gateways", {}).items():
            self.gateways[name] = GatewayConfig.from_dict(name, gateway_data)
            if self._default_gateway is None:
                self._default_gateway = name

        # Load servers
        for name, server_data in config.get("servers", {}).items():
            server_type = ServerType(server_data.get("type", "stdio"))

            if server_type == ServerType.STDIO:
                self.servers[name] = StdioServerConfig.from_dict(name, server_data)
            elif server_type == ServerType.HTTP:
                self.servers[name] = HttpServerConfig.from_dict(name, server_data)
            elif server_type == ServerType.SSE:
                self.servers[name] = SseServerConfig.from_dict(name, server_data)
            elif server_type == ServerType.GATEWAY:
                self.servers[name] = GatewayServerConfig.from_dict(name, server_data)

    def add_stdio_server(
        self,
        name: str,
        command: str,
        args: List[str],
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        timeout: float = 60.0
    ) -> None:
        """Add a local STDIO server programmatically"""
        self.servers[name] = StdioServerConfig(
            name=name,
            command=command,
            args=args,
            cwd=cwd,
            env=env or {},
            timeout=timeout,
        )

    def add_http_server(
        self,
        name: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        auth: Optional[AuthConfig] = None,
        timeout: float = 60.0
    ) -> None:
        """Add a remote HTTP server programmatically"""
        self.servers[name] = HttpServerConfig(
            name=name,
            url=url,
            headers=headers or {},
            auth=auth or AuthConfig(),
            timeout=timeout,
        )

    def add_sse_server(
        self,
        name: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        auth: Optional[AuthConfig] = None,
        timeout: float = 60.0
    ) -> None:
        """Add a remote SSE server programmatically"""
        self.servers[name] = SseServerConfig(
            name=name,
            url=url,
            headers=headers or {},
            auth=auth or AuthConfig(),
            timeout=timeout,
        )

    def add_gateway_server(
        self,
        name: str,
        gateway_url: str,
        server_name: Optional[str] = None,
        auth: Optional[AuthConfig] = None,
        timeout: float = 60.0
    ) -> None:
        """Add a server proxied through gateway"""
        self.servers[name] = GatewayServerConfig(
            name=name,
            gateway_url=gateway_url,
            server_name=server_name or name,
            auth=auth or AuthConfig(),
            timeout=timeout,
        )

    def add_gateway(
        self,
        name: str,
        url: str,
        auth: Optional[AuthConfig] = None,
        timeout: float = 60.0,
        is_default: bool = False
    ) -> None:
        """Add a gateway configuration"""
        self.gateways[name] = GatewayConfig(
            name=name,
            url=url,
            auth=auth or AuthConfig(),
            timeout=timeout,
        )
        if is_default or self._default_gateway is None:
            self._default_gateway = name

    def get_server(self, name: str) -> Optional[ServerConfig]:
        """Get server configuration by name"""
        return self.servers.get(name)

    def get_gateway(self, name: Optional[str] = None) -> Optional[GatewayConfig]:
        """Get gateway configuration by name (or default)"""
        if name is None:
            name = self._default_gateway
        return self.gateways.get(name) if name else None

    def list_servers(self) -> List[str]:
        """List all configured server names"""
        return list(self.servers.keys())

    def list_gateways(self) -> List[str]:
        """List all configured gateway names"""
        return list(self.gateways.keys())

    def auto_discover_local_servers(self, mcp_base_path: Union[str, Path]) -> int:
        """
        Auto-discover local MCP servers in a directory structure

        Looks for projects with:
        - pyproject.toml or setup.py
        - .venv311/bin/python or standard python
        - mcp_servers/ or server.py patterns

        Returns number of servers discovered
        """
        mcp_base = Path(mcp_base_path)
        discovered = 0

        # Discover mcp-oci domain servers
        mcp_oci_path = mcp_base / "mcp-oci"
        if mcp_oci_path.exists():
            servers_dir = mcp_oci_path / "mcp_servers"
            if servers_dir.exists():
                for domain_dir in servers_dir.iterdir():
                    if domain_dir.is_dir() and (domain_dir / "server.py").exists():
                        server_name = f"oci-{domain_dir.name}"
                        python_path = self._find_python(mcp_oci_path)
                        # Check if __main__.py exists (package can be run directly)
                        if (domain_dir / "__main__.py").exists():
                            module_path = f"mcp_servers.{domain_dir.name}"
                        else:
                            module_path = f"mcp_servers.{domain_dir.name}.server"
                        self.add_stdio_server(
                            name=server_name,
                            command=python_path,
                            args=["-m", module_path],
                            cwd=str(mcp_oci_path),
                            env={"OCI_PROFILE": os.getenv("OCI_PROFILE", "DEFAULT")}
                        )
                        discovered += 1

        # Discover finopsai-mcp
        finopsai_path = mcp_base / "finopsai-mcp"
        if finopsai_path.exists() and (finopsai_path / "finopsai_mcp").exists():
            python_path = self._find_python(finopsai_path)
            self.add_stdio_server(
                name="finopsai",
                command=python_path,
                args=["-m", "finopsai_mcp.server"],
                cwd=str(finopsai_path),
                env={"OCI_PROFILE": os.getenv("OCI_PROFILE", "DEFAULT")}
            )
            discovered += 1

        # Discover opsi
        opsi_path = mcp_base / "opsi"
        if opsi_path.exists() and (opsi_path / "mcp_oci_opsi").exists():
            python_path = self._find_python(opsi_path)
            self.add_stdio_server(
                name="opsi",
                command=python_path,
                args=["-m", "mcp_oci_opsi"],
                cwd=str(opsi_path),
                env={"OCI_PROFILE": os.getenv("OCI_PROFILE", "DEFAULT")}
            )
            discovered += 1

        logger.info(f"Auto-discovered {discovered} local MCP servers")
        return discovered

    def _find_python(self, project_path: Path) -> str:
        """Find Python executable for a project"""
        venv_python = project_path / ".venv311" / "bin" / "python"
        if venv_python.exists():
            return str(venv_python)
        venv_python = project_path / ".venv" / "bin" / "python"
        if venv_python.exists():
            return str(venv_python)
        return sys.executable

    def to_dict(self) -> Dict[str, Any]:
        """Export configuration as dictionary"""
        return {
            "servers": {
                name: self._server_to_dict(cfg)
                for name, cfg in self.servers.items()
            },
            "gateways": {
                name: {
                    "url": cfg.url,
                    "timeout": cfg.timeout,
                    "auth": {"type": cfg.auth.type.value}
                }
                for name, cfg in self.gateways.items()
            }
        }

    def _server_to_dict(self, cfg: ServerConfig) -> Dict[str, Any]:
        """Convert server config to dict"""
        if isinstance(cfg, StdioServerConfig):
            return {
                "type": "stdio",
                "command": cfg.command,
                "args": cfg.args,
                "cwd": cfg.cwd,
                "env": cfg.env,
                "timeout": cfg.timeout,
            }
        elif isinstance(cfg, HttpServerConfig):
            return {
                "type": "http",
                "url": cfg.url,
                "headers": cfg.headers,
                "timeout": cfg.timeout,
            }
        elif isinstance(cfg, SseServerConfig):
            return {
                "type": "sse",
                "url": cfg.url,
                "timeout": cfg.timeout,
            }
        elif isinstance(cfg, GatewayServerConfig):
            return {
                "type": "gateway",
                "gateway_url": cfg.gateway_url,
                "server_name": cfg.server_name,
                "timeout": cfg.timeout,
            }
        return {}

    def save_to_yaml(self, path: Union[str, Path]) -> None:
        """Save current configuration to YAML file"""
        with open(path, 'w') as f:
            yaml.dump(self.to_dict(), f, default_flow_style=False)


# Global registry instance
_registry: Optional[MCPServerRegistry] = None


def get_registry() -> MCPServerRegistry:
    """Get the global server registry"""
    global _registry
    if _registry is None:
        _registry = MCPServerRegistry()
    return _registry


def configure_from_yaml(path: Union[str, Path]) -> MCPServerRegistry:
    """Configure the global registry from YAML file"""
    registry = get_registry()
    registry.load_from_yaml(path)
    return registry


def configure_from_env() -> MCPServerRegistry:
    """
    Configure the global registry from environment variables

    Environment variables:
    - MCP_CONFIG_PATH: Path to YAML config file
    - MCP_GATEWAY_URL: Default gateway URL
    - MCP_BASE_PATH: Base path for auto-discovery
    """
    registry = get_registry()

    # Load from config file if specified
    config_path = os.getenv("MCP_CONFIG_PATH")
    if config_path and Path(config_path).exists():
        registry.load_from_yaml(config_path)

    # Add default gateway if specified
    gateway_url = os.getenv("MCP_GATEWAY_URL")
    if gateway_url:
        registry.add_gateway("default", gateway_url, is_default=True)

    # Auto-discover local servers if base path specified
    base_path = os.getenv("MCP_BASE_PATH")
    if base_path:
        registry.auto_discover_local_servers(base_path)

    return registry
