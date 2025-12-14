"""
Dynamic Tool Discovery Module

Provides automatic discovery, validation, and registration of MCP tools
with agent providers. This eliminates the need for hardcoded tool definitions
and ensures tools stay in sync with their implementations.

Features:
- Auto-discover tools from MCP servers
- Validate tool schemas
- Generate agent-compatible tool definitions
- Track tool versions and changes
- Support batch registration

Usage:
    discovery = ToolDiscovery(gateway_url="http://localhost:8080")

    # Discover all tools
    tools = await discovery.discover_all_tools()

    # Get tools for registration with agent
    agent_tools = await discovery.get_agent_tools(server_name="oci-cost")
"""
import asyncio
import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional, Set

import httpx

logger = logging.getLogger(__name__)


class ToolTier(Enum):
    """Tool execution tiers based on latency"""
    INSTANT = "instant"      # < 100ms - no external calls
    FAST = "fast"            # < 1000ms - cached or simple API
    STANDARD = "standard"    # < 5000ms - typical API calls
    SLOW = "slow"            # < 30000ms - complex queries
    BACKGROUND = "background"  # > 30s - async execution


@dataclass
class ToolDefinition:
    """Complete tool definition with metadata"""
    name: str
    description: str
    server: str
    input_schema: Dict[str, Any]
    tier: ToolTier = ToolTier.STANDARD
    version: str = "1.0.0"
    tags: List[str] = field(default_factory=list)
    requires_auth: bool = True
    idempotent: bool = True

    # Discovery metadata
    discovered_at: Optional[datetime] = None
    schema_hash: Optional[str] = None

    def __post_init__(self):
        if self.discovered_at is None:
            self.discovered_at = datetime.now()
        if self.schema_hash is None:
            self.schema_hash = self._compute_hash()

    def _compute_hash(self) -> str:
        """Compute hash of tool schema for change detection"""
        schema_str = json.dumps({
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema
        }, sort_keys=True)
        return hashlib.sha256(schema_str.encode()).hexdigest()[:16]

    def to_agent_format(self, gateway_url: str) -> Dict[str, Any]:
        """Convert to format suitable for agent registration"""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
            "endpoint_url": f"{gateway_url}/servers/{self.server}/tools/{self.name}",
            "method": "POST",
            "tier": self.tier.value,
            "version": self.version,
            "tags": self.tags,
        }

    def to_mcp_format(self) -> Dict[str, Any]:
        """Convert to MCP tool format"""
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }


@dataclass
class ServerDiscoveryResult:
    """Results from discovering a server's tools"""
    server: str
    status: str
    tool_count: int
    tools: List[ToolDefinition]
    duration_ms: float
    error: Optional[str] = None


@dataclass
class DiscoveryReport:
    """Complete discovery report"""
    timestamp: datetime
    total_servers: int
    total_tools: int
    servers: Dict[str, ServerDiscoveryResult]
    duration_ms: float
    errors: List[str] = field(default_factory=list)


class ToolDiscovery:
    """
    Dynamic tool discovery from MCP servers.

    Connects to MCP HTTP Gateway to discover available tools,
    validate their schemas, and prepare them for agent registration.
    """

    # Tool tier classification based on name patterns
    TIER_PATTERNS = {
        ToolTier.INSTANT: [
            "healthcheck", "doctor", "ping", "whoami", "templates",
            "list_oci_profiles", "get_profile_info"
        ],
        ToolTier.FAST: [
            "list_", "get_cache", "describe_"
        ],
        ToolTier.SLOW: [
            "analyze_", "comprehensive_", "full_scan", "deep_"
        ],
        ToolTier.BACKGROUND: [
            "build_cache", "rebuild_", "refresh_all", "bulk_"
        ]
    }

    # Tag classification based on server name
    SERVER_TAGS = {
        "oci-cost": ["cost", "finops", "billing"],
        "oci-compute": ["compute", "instances", "infrastructure"],
        "oci-network": ["network", "vcn", "security"],
        "oci-security": ["security", "iam", "compliance"],
        "oci-db": ["database", "adb", "dbcs"],
        "oci-observability": ["monitoring", "logging", "metrics"],
        "oci-inventory": ["inventory", "discovery", "audit"],
        "finopsai": ["finops", "cost", "analytics"],
        "opsi": ["opsi", "performance", "database"],
    }

    def __init__(
        self,
        gateway_url: str = "http://localhost:8080",
        timeout: float = 30.0,
        cache_ttl: float = 300.0  # 5 minutes
    ):
        self.gateway_url = gateway_url.rstrip("/")
        self.timeout = timeout
        self.cache_ttl = cache_ttl

        self._client: Optional[httpx.AsyncClient] = None
        self._tool_cache: Dict[str, List[ToolDefinition]] = {}
        self._cache_times: Dict[str, float] = {}

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client"""
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.gateway_url,
                timeout=self.timeout
            )
        return self._client

    async def close(self) -> None:
        """Close HTTP client"""
        if self._client:
            await self._client.aclose()
            self._client = None

    def _classify_tier(self, tool_name: str) -> ToolTier:
        """Classify tool tier based on name patterns"""
        name_lower = tool_name.lower()

        for tier, patterns in self.TIER_PATTERNS.items():
            for pattern in patterns:
                if pattern in name_lower:
                    return tier

        return ToolTier.STANDARD

    def _get_tags(self, server: str, tool_name: str) -> List[str]:
        """Get tags for a tool based on server and name"""
        tags = list(self.SERVER_TAGS.get(server, []))

        # Add name-based tags
        name_lower = tool_name.lower()
        if "cost" in name_lower:
            tags.append("cost")
        if "security" in name_lower:
            tags.append("security")
        if "list" in name_lower:
            tags.append("read-only")
        if "create" in name_lower or "update" in name_lower or "delete" in name_lower:
            tags.append("write")

        return list(set(tags))

    async def discover_server_tools(self, server: str) -> ServerDiscoveryResult:
        """Discover tools from a specific server"""
        start_time = time.time()
        client = await self._get_client()

        try:
            response = await client.get(f"/servers/{server}/tools")
            response.raise_for_status()
            data = response.json()

            tools = []
            for tool_data in data.get("tools", []):
                tool = ToolDefinition(
                    name=tool_data["name"],
                    description=tool_data.get("description", ""),
                    server=server,
                    input_schema=tool_data.get("input_schema", {"type": "object", "properties": {}}),
                    tier=self._classify_tier(tool_data["name"]),
                    tags=self._get_tags(server, tool_data["name"]),
                )
                tools.append(tool)

            duration_ms = (time.time() - start_time) * 1000

            # Update cache
            self._tool_cache[server] = tools
            self._cache_times[server] = time.time()

            return ServerDiscoveryResult(
                server=server,
                status="success",
                tool_count=len(tools),
                tools=tools,
                duration_ms=duration_ms
            )

        except Exception as e:
            duration_ms = (time.time() - start_time) * 1000
            logger.error(f"Failed to discover tools from {server}: {e}")
            return ServerDiscoveryResult(
                server=server,
                status="error",
                tool_count=0,
                tools=[],
                duration_ms=duration_ms,
                error=str(e)
            )

    async def discover_all_tools(self, servers: Optional[List[str]] = None) -> DiscoveryReport:
        """Discover tools from all or specified servers"""
        start_time = time.time()
        client = await self._get_client()

        # Get list of servers if not provided
        if servers is None:
            try:
                response = await client.get("/health")
                response.raise_for_status()
                servers = response.json().get("servers", [])
            except Exception as e:
                logger.error(f"Failed to get server list: {e}")
                return DiscoveryReport(
                    timestamp=datetime.now(),
                    total_servers=0,
                    total_tools=0,
                    servers={},
                    duration_ms=(time.time() - start_time) * 1000,
                    errors=[str(e)]
                )

        # Discover tools from each server concurrently
        tasks = [self.discover_server_tools(server) for server in servers]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        server_results = {}
        total_tools = 0
        errors = []

        for result in results:
            if isinstance(result, Exception):
                errors.append(str(result))
            elif isinstance(result, ServerDiscoveryResult):
                server_results[result.server] = result
                total_tools += result.tool_count
                if result.error:
                    errors.append(f"{result.server}: {result.error}")

        duration_ms = (time.time() - start_time) * 1000

        return DiscoveryReport(
            timestamp=datetime.now(),
            total_servers=len(servers),
            total_tools=total_tools,
            servers=server_results,
            duration_ms=duration_ms,
            errors=errors
        )

    async def get_server_tools(
        self,
        server: str,
        use_cache: bool = True
    ) -> List[ToolDefinition]:
        """Get tools for a specific server"""
        # Check cache
        if use_cache and server in self._tool_cache:
            cache_age = time.time() - self._cache_times.get(server, 0)
            if cache_age < self.cache_ttl:
                return self._tool_cache[server]

        result = await self.discover_server_tools(server)
        return result.tools

    async def get_all_tools(self, use_cache: bool = True) -> Dict[str, List[ToolDefinition]]:
        """Get all tools organized by server"""
        report = await self.discover_all_tools()
        return {
            server: result.tools
            for server, result in report.servers.items()
        }

    async def get_tools_by_tier(self, tier: ToolTier) -> List[ToolDefinition]:
        """Get all tools of a specific tier"""
        all_tools = await self.get_all_tools()
        return [
            tool
            for tools in all_tools.values()
            for tool in tools
            if tool.tier == tier
        ]

    async def get_tools_by_tag(self, tag: str) -> List[ToolDefinition]:
        """Get all tools with a specific tag"""
        all_tools = await self.get_all_tools()
        return [
            tool
            for tools in all_tools.values()
            for tool in tools
            if tag in tool.tags
        ]

    async def get_agent_tools(
        self,
        server: Optional[str] = None,
        tiers: Optional[List[ToolTier]] = None,
        tags: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Get tools formatted for agent registration.

        Args:
            server: Optional filter by server
            tiers: Optional filter by tiers
            tags: Optional filter by tags

        Returns:
            List of tool definitions ready for agent registration
        """
        if server:
            tools = await self.get_server_tools(server)
        else:
            all_tools = await self.get_all_tools()
            tools = [tool for server_tools in all_tools.values() for tool in server_tools]

        # Apply filters
        if tiers:
            tools = [t for t in tools if t.tier in tiers]

        if tags:
            tag_set = set(tags)
            tools = [t for t in tools if tag_set.intersection(t.tags)]

        return [tool.to_agent_format(self.gateway_url) for tool in tools]

    async def detect_changes(
        self,
        previous_hashes: Dict[str, Dict[str, str]]
    ) -> Dict[str, Dict[str, str]]:
        """
        Detect tool changes since last discovery.

        Args:
            previous_hashes: Dict of server -> tool_name -> schema_hash

        Returns:
            Dict of changes: {server: {"added": [...], "removed": [...], "modified": [...]}}
        """
        all_tools = await self.get_all_tools()
        changes = {}

        for server, tools in all_tools.items():
            prev_server = previous_hashes.get(server, {})
            current_hashes = {t.name: t.schema_hash for t in tools}

            added = set(current_hashes.keys()) - set(prev_server.keys())
            removed = set(prev_server.keys()) - set(current_hashes.keys())
            modified = {
                name for name in set(current_hashes.keys()) & set(prev_server.keys())
                if current_hashes[name] != prev_server[name]
            }

            if added or removed or modified:
                changes[server] = {
                    "added": list(added),
                    "removed": list(removed),
                    "modified": list(modified),
                }

        return changes

    def get_current_hashes(self) -> Dict[str, Dict[str, str]]:
        """Get current schema hashes from cache"""
        return {
            server: {tool.name: tool.schema_hash for tool in tools}
            for server, tools in self._tool_cache.items()
        }

    async def generate_discovery_report(self) -> str:
        """Generate a human-readable discovery report"""
        report = await self.discover_all_tools()

        lines = [
            "# Tool Discovery Report",
            f"",
            f"**Generated:** {report.timestamp.isoformat()}",
            f"**Duration:** {report.duration_ms:.0f}ms",
            f"**Servers:** {report.total_servers}",
            f"**Tools:** {report.total_tools}",
            "",
            "## Servers",
            "",
        ]

        for server, result in sorted(report.servers.items()):
            status_icon = "OK" if result.status == "success" else "FAIL"
            lines.append(f"### {server} [{status_icon}]")
            lines.append(f"- Tools: {result.tool_count}")
            lines.append(f"- Discovery time: {result.duration_ms:.0f}ms")

            if result.tools:
                lines.append("- Tool list:")
                for tool in sorted(result.tools, key=lambda t: t.name):
                    tier_badge = f"[{tool.tier.value}]"
                    lines.append(f"  - `{tool.name}` {tier_badge}")

            if result.error:
                lines.append(f"- Error: {result.error}")

            lines.append("")

        if report.errors:
            lines.extend([
                "## Errors",
                "",
            ])
            for error in report.errors:
                lines.append(f"- {error}")

        return "\n".join(lines)


# Convenience function
async def discover_tools(gateway_url: str = "http://localhost:8080") -> DiscoveryReport:
    """Quick function to discover all tools"""
    discovery = ToolDiscovery(gateway_url)
    try:
        return await discovery.discover_all_tools()
    finally:
        await discovery.close()
