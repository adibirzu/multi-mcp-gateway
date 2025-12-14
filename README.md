# Shared Test Infrastructure for MCP Projects

This module provides integration testing infrastructure for MCP servers with OCI GenAI Agent.

## Overview

The shared test infrastructure solves the problem where **MCP servers cannot respond to LLM questions because they don't connect to the backend**. It provides:

1. **MCP HTTP Gateway** - Exposes MCP tools as HTTP endpoints for OCI GenAI Agent
2. **Server Configuration** - Support for local STDIO, remote HTTP/SSE, and gateway-proxied servers
3. **Agentic Platform** - Unified interface for all connection strategies
4. **Integration Tests** - Pytest fixtures and tests using real OCI GenAI Agent Runtime

## Architecture

### Single Host Deployment
```
User Question → OCI GenAI Agent → MCP HTTP Gateway → MCP Server → Real OCI APIs → Response
```

### Distributed Deployment
```
                                    ┌─────────────────────────────────────────────────┐
                                    │              MCP HTTP Gateway                    │
                                    │         (supports mixed server types)            │
                                    │                                                  │
User Question → OCI GenAI Agent →   │   ┌─── STDIO (local) ─── MCP Server A          │
                                    │   │                                             │
                                    │   ├─── HTTP (remote) ─── MCP Server B          │
                                    │   │                       (different host)      │
                                    │   │                                             │
                                    │   ├─── SSE (remote) ──── MCP Server C          │
                                    │   │                       (streaming)           │
                                    │   │                                             │
                                    │   └─── Gateway ───────── Another Gateway       │
                                    │                          (proxy to remote)      │
                                    └─────────────────────────────────────────────────┘
```

## Quick Start

### 1. Install Dependencies

```bash
cd /Users/abirzu/dev/MCP/shared_test_infra
pip install -r requirements.txt
```

### 2. Set Environment Variables

```bash
# OCI Configuration
export OCI_PROFILE=DEFAULT
export OCI_REGION=uk-london-1

# Agent Configuration (for real LLM testing)
export FINOPS_AGENT_ID=ocid1.genaiagent.oc1.uk-london-1.xxxxx
export FINOPS_AGENT_ENDPOINT_ID=ocid1.genaiagentendpoint.oc1.uk-london-1.xxxxx
export FINOPS_COMPARTMENT_OCID=ocid1.compartment.oc1.xxxxx

# MCP Gateway
export MCP_GATEWAY_URL=http://localhost:8080
```

### 3. Start MCP HTTP Gateway

```bash
# Auto-discover local servers
python mcp_http_gateway.py

# Or with YAML config for distributed setup
MCP_CONFIG_PATH=mcp_servers.yaml python mcp_http_gateway.py
```

### 4. Run Integration Tests

```bash
pytest tests/ -v
```

## Server Configuration

### Configuration Options

1. **Auto-Discovery** (default) - Automatically discovers local MCP servers
2. **YAML Config** - Define servers in `mcp_servers.yaml`
3. **Dynamic** - Add/remove servers at runtime via API
4. **Programmatic** - Configure via Python code

### Server Types

| Type | Description | Use Case |
|------|-------------|----------|
| `stdio` | Local process via stdin/stdout | Local development, same-host deployment |
| `http` | Remote HTTP endpoint | Distributed deployment, microservices |
| `sse` | Remote SSE endpoint | Streaming updates, long-running connections |
| `gateway` | Proxy through another gateway | Multi-gateway, remote access |

### YAML Configuration Example

```yaml
# mcp_servers.yaml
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
    auth:
      type: bearer
      token: ${API_TOKEN}

  # Gateway-proxied server
  gateway-cost:
    type: gateway
    gateway_url: https://gateway.example.com:8080
    server_name: oci-cost

gateways:
  default:
    url: http://localhost:8080
```

### Dynamic Server Addition

```bash
# Add a gateway-proxied server
curl -X POST "http://localhost:8080/servers/add/gateway?name=remote-cost&gateway_url=http://remote:8080&server_name=oci-cost"

# Add an HTTP server
curl -X POST "http://localhost:8080/servers/add/http?name=custom-server&url=http://custom:8080"

# Remove a server
curl -X DELETE "http://localhost:8080/servers/custom-server"
```

## Components

### MCP HTTP Gateway (`mcp_http_gateway.py`)

FastAPI server that exposes MCP tools as HTTP endpoints:

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/health` | GET | Health check with server types |
| `/servers` | GET | List configured servers with types |
| `/servers/{name}` | GET | Server details |
| `/servers/{name}/tools` | GET | List tools |
| `/servers/{name}/tools/{tool}` | POST | Invoke tool |
| `/servers/{name}/resources` | GET | List resources |
| `/config` | GET | View current configuration |
| `/config/reload` | POST | Reload YAML config |
| `/servers/add/stdio` | POST | Add STDIO server |
| `/servers/add/http` | POST | Add HTTP server |
| `/servers/add/gateway` | POST | Add gateway server |

### Server Configuration (`server_config.py`)

Configuration management supporting:
- Multiple server types (STDIO, HTTP, SSE, Gateway)
- Authentication (Bearer, API Key, Basic, OCI)
- Environment variable expansion (`${VAR}`)
- Auto-discovery of local servers
- YAML configuration files

### Server Connection (`server_connection.py`)

Connection factory and management:
- Automatic connection type selection
- Connection pooling
- Async context managers
- Resource/tool operations

### Agentic Platform (`agentic_platform.py`)

Unified platform interface:
- Multi-strategy connection routing
- OCI GenAI Agent integration
- Caching and retry logic
- Tool aggregation across servers

## Usage Examples

### Using Agentic Platform (Python)

```python
from agentic_platform import AgenticPlatform, ConnectionStrategy

async def main():
    platform = AgenticPlatform()

    # Configure
    platform.add_gateway("http://localhost:8080")
    platform.configure_agent("ocid1.genaiagentendpoint...")

    async with platform:
        # List all tools across all servers
        all_tools = await platform.list_all_tools()

        # Call a tool (auto-selects strategy)
        result = await platform.call_tool("oci-cost", "healthcheck", {})

        # Force a specific strategy
        result = await platform.call_tool(
            "oci-cost", "healthcheck", {},
            strategy=ConnectionStrategy.GATEWAY
        )

        # Use OCI GenAI Agent for natural language
        response = await platform.agent_chat(
            "What are my OCI costs for the last 7 days?"
        )
```

### Quick Tool Call

```python
from agentic_platform import quick_tool_call

result = await quick_tool_call(
    "oci-cost", "healthcheck", {},
    gateway_url="http://localhost:8080"
)
```

### Direct Connection

```python
from server_connection import connect_to_server

async with connect_to_server("oci-cost") as conn:
    tools = await conn.list_tools()
    result = await conn.call_tool("healthcheck", {})
```

## Configured MCP Servers

| Server | Description | Default Type |
|--------|-------------|--------------|
| `oci-cost` | Cost analysis and budgets | stdio |
| `oci-compute` | Compute instances | stdio |
| `oci-network` | VCNs and networking | stdio |
| `oci-security` | IAM policies and users | stdio |
| `oci-db` | Databases | stdio |
| `oci-observability` | Monitoring and alarms | stdio |
| `oci-inventory` | Resource inventory | stdio |
| `oci-agents` | GenAI Agents | stdio |
| `finopsai` | FinOps AI analysis | stdio |
| `opsi` | Operations Insights | stdio |

## Test Fixtures

```python
@pytest.fixture
def oci_config():
    """OCI configuration from profile"""

@pytest.fixture
def agent_runtime_client():
    """OCI GenAI Agent Runtime client"""

@pytest.fixture
def agent_session():
    """Fresh agent session per test"""

@pytest.fixture
def chat_helper():
    """Helper for sending chat messages"""
```

## Test Markers

```python
@pytest.mark.requires_agent  # Requires OCI GenAI Agent
@pytest.mark.requires_gateway  # Requires MCP HTTP Gateway
@pytest.mark.slow  # Slow running test
```

## Deployment Scenarios

### Scenario 1: Single Host (Development)

All MCP servers run locally via STDIO:
```bash
python mcp_http_gateway.py
# Auto-discovers all local servers
```

### Scenario 2: Remote Servers

Some servers run on remote hosts:
```yaml
servers:
  local-cost:
    type: stdio
    command: python
    args: ["-m", "mcp_servers.cost.server"]

  remote-compute:
    type: http
    url: https://compute-server.internal:8080
```

### Scenario 3: Multi-Gateway

Multiple gateways in different regions:
```yaml
servers:
  # Connect to US gateway for US resources
  us-cost:
    type: gateway
    gateway_url: https://us-gateway.example.com:8080
    server_name: oci-cost

  # Connect to EU gateway for EU resources
  eu-cost:
    type: gateway
    gateway_url: https://eu-gateway.example.com:8080
    server_name: oci-cost
```

### Scenario 4: Agent Integration

Use OCI GenAI Agent as the orchestrator:
```python
platform = AgenticPlatform()
platform.add_gateway("http://localhost:8080")
platform.configure_agent("ocid1.genaiagentendpoint...")

# Agent selects and calls appropriate tools
response = await platform.agent_chat(
    "Compare my compute costs across regions"
)
```

## New Modules (v2.0)

### Agent Provider Abstraction (`agent_providers.py`)

Multi-LLM provider support for agentic AI integration:

```python
from agent_providers import ProviderFactory, ProviderType, get_mock_provider

# Use OCI GenAI Agent
config = ProviderConfig.from_env(ProviderType.OCI_GENAI)
provider = ProviderFactory.create(config)

# Or use mock provider for testing
provider = get_mock_provider()

# Unified chat interface
await provider.initialize()
session_id = await provider.create_session()
response = await provider.chat("What are my costs?", session_id=session_id)
```

Supported providers:
- **OCI GenAI Agent** - Full OCI integration
- **Mock Provider** - For testing without API calls
- Extensible for Anthropic, OpenAI, etc.

### Dynamic Tool Discovery (`tool_discovery.py`)

Auto-discover tools from MCP servers:

```python
from tool_discovery import ToolDiscovery, ToolTier

discovery = ToolDiscovery(gateway_url="http://localhost:8080")

# Discover all tools
report = await discovery.discover_all_tools()
print(f"Found {report.total_tools} tools across {report.total_servers} servers")

# Get tools by tier
instant_tools = await discovery.get_tools_by_tier(ToolTier.INSTANT)

# Get tools by tag
cost_tools = await discovery.get_tools_by_tag("cost")

# Detect schema changes
changes = await discovery.detect_changes(previous_hashes)
```

Tool tiers:
- **INSTANT** (<100ms): healthcheck, doctor, ping
- **FAST** (<1000ms): list_*, get_cache
- **STANDARD** (<5000ms): typical API calls
- **SLOW** (<30000ms): analyze_*, comprehensive_*
- **BACKGROUND** (>30s): build_cache, rebuild_*

### Resilience Patterns (`resilience.py`)

Circuit breaker, retry, and rate limiting:

```python
from resilience import (
    CircuitBreaker, RateLimiter, Bulkhead,
    retry_with_backoff, get_resilient_invoker
)

# Circuit breaker for a specific tool
breaker = CircuitBreaker("oci-cost/healthcheck")
result = await breaker.call(lambda: call_tool(...))

# Retry with exponential backoff
result = await retry_with_backoff(
    lambda: call_tool(...),
    max_retries=3,
    initial_delay=1.0
)

# Rate limiter (token bucket)
limiter = RateLimiter(max_requests=100, period=1.0)
async with limiter:
    result = await call_tool(...)

# Combined resilient invoker
invoker = get_resilient_invoker()
result = await invoker.invoke(
    server="oci-cost",
    tool="get_costs",
    func=lambda: call_tool(...)
)
```

### Observability (`observability.py`)

Structured logging, metrics, and tracing:

```python
from observability import (
    get_logger, metrics, tracer, health,
    trace_request, get_observability_report
)

# Structured logging
logger = get_logger("oci-cost", server="oci-cost")
logger.info("Processing request", tool="get_costs", compartment="root")

# Metrics collection
metrics.increment("tool.calls", tags={"server": "oci-cost"})
metrics.histogram("tool.duration_ms", 25.5, tags={"tool": "healthcheck"})

# Request tracing
with trace_request("tool_call", tool="healthcheck") as span:
    result = await call_tool(...)
    span.add_event("completed", result_size=len(result))

# Health aggregation
health.register("oci-cost")
health.update("oci-cost", "healthy", latency_ms=5.0)

# Full observability report
report = get_observability_report()
```

### Comprehensive Regression Testing (`comprehensive_regression_test.py`)

Full regression testing for all MCP servers:

```bash
# Run comprehensive tests
python comprehensive_regression_test.py

# Outputs:
# - regression_report_YYYYMMDD_HHMMSS.txt
# - regression_report_YYYYMMDD_HHMMSS.json
```

Tests include:
- Gateway connectivity
- Server health checks
- Tool discovery
- Tool invocation with real arguments
- Performance metrics

### Performance Benchmarking (`performance_benchmark.py`)

Measure load time and response time:

```bash
# Run performance benchmark
python performance_benchmark.py

# Outputs:
# - performance_metrics.json
# - performance_metrics.md
```

Current benchmarks (14 servers, 235 tools):
- Average server load time: 911ms
- Average tool response time: 25ms
- 100% success rate on healthcheck tools

## Performance Reference

| Category | Tool Example | Target | Actual |
|----------|-------------|--------|--------|
| Instant (no OCI) | healthcheck | <100ms | 1-5ms |
| Fast (cache) | list_oci_profiles | <1000ms | 2ms |
| Standard (API) | list_instances | <5000ms | 273ms |
| Slow (complex) | analyze_costs | <30000ms | - |

## Troubleshooting

### Gateway fails to start

Check that all MCP server dependencies are installed:
```bash
cd /Users/abirzu/dev/MCP/mcp-oci
pip install -e .
```

### Tool registration fails

Verify agent endpoint is ACTIVE:
```bash
oci generative-ai-agent agent-endpoint get --agent-endpoint-id $FINOPS_AGENT_ENDPOINT_ID
```

### Tests skip with "not set"

Set required environment variables:
```bash
export FINOPS_AGENT_ENDPOINT_ID=ocid1.genaiagentendpoint...
```

### Remote server connection fails

1. Check network connectivity
2. Verify authentication credentials
3. Check server URL and port
4. Review gateway logs: `curl http://localhost:8080/health`

### YAML config not loading

1. Set `MCP_CONFIG_PATH` environment variable
2. Verify YAML syntax: `python -c "import yaml; yaml.safe_load(open('mcp_servers.yaml'))"`
3. Check environment variable expansion in config

### Circuit breaker is open

Check the circuit breaker stats:
```python
from resilience import get_circuit_breaker
breaker = get_circuit_breaker("oci-cost/healthcheck")
print(f"State: {breaker.state}, Failures: {breaker.stats.consecutive_failures}")
breaker.reset()  # Manual reset if needed
```

## Changelog

### v2.0 (December 2024)
- Added multi-LLM provider abstraction (`agent_providers.py`)
- Added dynamic tool discovery (`tool_discovery.py`)
- Added resilience patterns - circuit breaker, retry, rate limiting (`resilience.py`)
- Added structured logging and observability (`observability.py`)
- Added comprehensive regression testing (`comprehensive_regression_test.py`)
- Added performance benchmarking (`performance_benchmark.py`)
- Fixed oci-loganalytics server connection issues
- Updated server_config.py for better auto-discovery

### v1.0 (Initial Release)
- MCP HTTP Gateway for tool exposure
- Server configuration with YAML support
- OCI GenAI Agent integration
- Basic integration tests
