# Multi-MCP Gateway

A unified HTTP gateway for managing and orchestrating multiple Model Context Protocol (MCP) servers. Provides a single API endpoint to interact with any number of MCP servers, whether they're running locally (STDIO), remotely (HTTP/SSE), or through other gateways.

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![MCP Protocol](https://img.shields.io/badge/MCP-Compatible-green.svg)](https://modelcontextprotocol.io/)

## Features

- **Multi-Server Management**: Connect to multiple MCP servers through a single gateway
- **Multiple Transport Types**: Support for STDIO, HTTP, SSE, and gateway-proxied servers
- **Auto-Discovery**: Automatically discover local MCP servers in your project structure
- **OAuth 2.0 Security**: Optional authentication with JWT validation, JWKS, and token introspection
- **OCI Integration**: Built-in utilities for Oracle Cloud Infrastructure operations
- **OpenTelemetry**: Full observability with tracing and metrics
- **CORS Support**: Ready for web UI integration
- **Connection Pooling**: High-performance connection management

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                      Multi-MCP Gateway                          │
│                    (HTTP API - Port 8080)                       │
├─────────────────────────────────────────────────────────────────┤
│  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────────────┐ │
│  │  OAuth   │  │  Server  │  │Connection│  │   OCI Utility    │ │
│  │ Security │  │  Config  │  │  Manager │  │     Helpers      │ │
│  └──────────┘  └──────────┘  └──────────┘  └──────────────────┘ │
└─────────────────────────────────────────────────────────────────┘
                              │
          ┌───────────────────┼───────────────────┐
          ▼                   ▼                   ▼
    ┌──────────┐        ┌──────────┐        ┌──────────┐
    │  STDIO   │        │   HTTP   │        │   SSE    │
    │  Server  │        │  Server  │        │  Server  │
    │ (Local)  │        │ (Remote) │        │ (Remote) │
    └──────────┘        └──────────┘        └──────────┘
```

## Quick Start

### Automated Installation (Recommended)

```bash
# Clone the repository
git clone https://github.com/adibirzu/multi-mcp-gateway.git
cd multi-mcp-gateway

# Run the setup script (installs all prerequisites)
./scripts/setup.sh

# Or check prerequisites first
./scripts/setup.sh --check
```

The setup script automatically:
- Detects your OS (macOS, Ubuntu/Debian, RHEL/CentOS, Fedora)
- Installs Python 3.11+, Git, curl
- Optionally installs OCI CLI, Docker, Node.js
- Creates virtual environment and installs dependencies
- Sets up configuration files

### Manual Installation

```bash
# Clone the repository
git clone https://github.com/adibirzu/multi-mcp-gateway.git
cd multi-mcp-gateway

# Create virtual environment
python3.11 -m venv .venv
source .venv/bin/activate  # Linux/macOS
# .venv\Scripts\activate   # Windows

# Install dependencies
pip install -r requirements.txt

# Copy configuration
cp config/servers.yaml.example config/servers.yaml
```

For detailed installation instructions, see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

### Basic Usage

```bash
# Start with auto-discovery (discovers MCP servers in MCP_BASE_PATH)
MCP_BASE_PATH=/path/to/mcp/projects python mcp_http_gateway.py

# Start with YAML configuration
MCP_CONFIG_PATH=config/servers.yaml python mcp_http_gateway.py

# Start with custom port
MCP_GATEWAY_PORT=9000 python mcp_http_gateway.py
```

### Test the Gateway

```bash
# Health check
curl http://localhost:8080/health

# List configured servers
curl http://localhost:8080/servers

# List tools from a specific server
curl http://localhost:8080/servers/my-server/tools

# Invoke a tool
curl -X POST http://localhost:8080/servers/my-server/tools/my-tool \
  -H "Content-Type: application/json" \
  -d '{"arguments": {"param1": "value1"}}'
```

## Tested OCI MCP Servers

This gateway has been tested with the following OCI MCP server repositories. All servers use environment variables for configuration - **no hardcoded tenancy data**.

### Available Repositories

| Repository | Description | Key Capabilities |
|------------|-------------|------------------|
| [mcp-oci](https://github.com/adibirzu/mcp-oci) | Core OCI MCP Servers | Compute, Storage, Network, Database, Cost, Security |
| [mcp_oci_opsi](https://github.com/adibirzu/mcp_oci_opsi) | Operations Insights | Database performance, SQL insights, capacity planning |
| [mcp-oci-logan-server](https://github.com/adibirzu/mcp-oci-logan-server) | Log Analytics | Log search, queries, dashboards |

### mcp-oci Servers

| Server | Description | Key Tools |
|--------|-------------|-----------|
| **compute** | Manage OCI compute instances | list_instances, start/stop_instance, get_instance_details |
| **objectstorage** | Object Storage operations | list_buckets, get_bucket_usage, list_db_backups, create_par |
| **blockstorage** | Block volume management | list_volumes, create_volume, attach_volume |
| **network** | VCN and networking | list_vcns, list_subnets, list_security_lists |
| **db** | Database operations | list_db_systems, get_db_details, list_backups |
| **loadbalancer** | Load balancer management | list_load_balancers, get_lb_health |
| **cost** | Cost analysis and reporting | get_cost_summary, forecast_costs, get_usage_report |
| **security** | Security and IAM | list_policies, list_users, audit_permissions |

### mcp_oci_opsi Server

| Server | Description | Key Tools |
|--------|-------------|-----------|
| **opsi** | Database Performance Insights | list_database_insights, summarize_sql_insights |
| **dbm** | Database Management | list_managed_databases, get_awr_snapshots, run_addm |
| **cache** | Performance Data Caching | build_database_cache, get_cached_insights |

### mcp-oci-logan-server

| Server | Description | Key Tools |
|--------|-------------|-----------|
| **logan** | Log Analytics | search_logs, list_sources, get_log_groups, run_query |

### Using OCI MCP Servers with the Gateway

```yaml
# config/servers.yaml - OCI Server Configuration
servers:
  # OCI Compute Server
  oci-compute:
    type: stdio
    command: python
    args: ["-m", "mcp_servers.compute.server"]
    cwd: /path/to/mcp-oci
    env:
      OCI_CONFIG_FILE: ~/.oci/config
      OCI_CONFIG_PROFILE: DEFAULT
    timeout: 60

  # OCI Object Storage Server
  oci-objectstorage:
    type: stdio
    command: python
    args: ["-m", "mcp_servers.objectstorage.server"]
    cwd: /path/to/mcp-oci
    timeout: 60

  # OCI Database Server
  oci-db:
    type: stdio
    command: python
    args: ["-m", "mcp_servers.db.server"]
    cwd: /path/to/mcp-oci
    timeout: 120

  # OCI Cost Analysis Server
  oci-cost:
    type: stdio
    command: python
    args: ["-m", "mcp_servers.cost.server"]
    cwd: /path/to/mcp-oci
    timeout: 90

  # OCI Log Analytics Server
  oci-loganalytics:
    type: stdio
    command: python
    args: ["-m", "mcp_servers.loganalytics.server"]
    cwd: /path/to/mcp-oci
    timeout: 120
```

### Example: Query OCI Through Gateway

```bash
# List all OCI compute instances
curl -X POST http://localhost:8080/servers/oci-compute/tools/list_instances \
  -H "Content-Type: application/json" \
  -d '{"arguments": {"compartment_id": "ocid1.compartment.oc1..example"}}'

# Get Object Storage usage report
curl -X POST http://localhost:8080/servers/oci-objectstorage/tools/get_storage_report \
  -H "Content-Type: application/json" \
  -d '{"arguments": {}}'

# Query cost summary
curl -X POST http://localhost:8080/servers/oci-cost/tools/get_cost_summary \
  -H "Content-Type: application/json" \
  -d '{"arguments": {"time_range": "LAST_30_DAYS"}}'
```

### Security: Environment Variables Only

All OCI MCP servers are configured to use environment variables for sensitive data. **Never hardcode tenancy OCIDs or credentials**:

```bash
# .env.local (never committed to git)
OCI_CONFIG_FILE=~/.oci/config
OCI_CONFIG_PROFILE=DEFAULT
OCI_COMPARTMENT_ID=ocid1.compartment.oc1..example  # Set your compartment
OCI_TENANCY_ID=ocid1.tenancy.oc1..example          # Set your tenancy
```

### Installing OCI MCP Servers

```bash
# Core OCI servers (compute, storage, network, db, cost, security)
git clone https://github.com/adibirzu/mcp-oci.git
cd mcp-oci && pip install -e .

# Operations Insights server (OPSI)
git clone https://github.com/adibirzu/mcp_oci_opsi.git
cd mcp_oci_opsi && pip install -e .

# Log Analytics server
git clone https://github.com/adibirzu/mcp-oci-logan-server.git
cd mcp-oci-logan-server && npm install
```

See each repository for detailed documentation.

## Configuration

### Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `MCP_BASE_PATH` | Base path for auto-discovering MCP servers | - |
| `MCP_CONFIG_PATH` | Path to YAML configuration file | - |
| `MCP_GATEWAY_PORT` | Gateway HTTP port | 8080 |
| `MCP_GATEWAY_HOST` | Gateway bind address | 0.0.0.0 |
| `MCP_OAUTH_ENABLED` | Enable OAuth 2.0 authentication | false |
| `MCP_OAUTH_ISSUER` | OAuth issuer URL (IDCS/Auth0/etc.) | - |
| `MCP_OAUTH_AUDIENCE` | Expected JWT audience | - |
| `MCP_OAUTH_JWKS_URL` | JWKS endpoint for token validation | - |

### YAML Configuration

Create a `servers.yaml` file to configure your MCP servers:

```yaml
# Server configurations
servers:
  # Local STDIO server (spawns process)
  my-local-server:
    type: stdio
    command: python
    args: ["-m", "my_mcp_server"]
    cwd: /path/to/server
    env:
      API_KEY: ${MY_API_KEY}
    timeout: 60

  # Remote HTTP server
  remote-api:
    type: http
    url: https://api.example.com/mcp
    headers:
      Authorization: Bearer ${API_TOKEN}
    timeout: 30

  # Remote SSE server
  streaming-server:
    type: sse
    url: https://stream.example.com/events
    auth:
      type: bearer
      token: ${SSE_TOKEN}

  # Gateway-proxied server (through another MCP gateway)
  proxied-server:
    type: gateway
    gateway_url: https://other-gateway.example.com:8080
    server_name: target-server
    auth:
      type: oauth2_client
      client_id: ${CLIENT_ID}
      client_secret: ${CLIENT_SECRET}
      token_url: https://idcs.example.com/oauth2/v1/token

# Gateway configurations (for proxied servers)
gateways:
  production:
    url: https://mcp-gateway.internal:8080
    auth:
      type: bearer
      token: ${GATEWAY_TOKEN}
    timeout: 60
```

### Auto-Discovery

When `MCP_BASE_PATH` is set, the gateway automatically discovers MCP servers:

```
MCP_BASE_PATH/
├── mcp-oci/
│   └── mcp_servers/
│       ├── compute/server.py     → oci-compute
│       ├── objectstorage/server.py → oci-objectstorage
│       ├── db/server.py          → oci-db
│       └── cost/server.py        → oci-cost
├── project-b/
│   └── my_mcp/server.py          → project-b
└── standalone-mcp/
    └── server.py                 → standalone-mcp
```

## API Reference

### Health & Status

```http
GET /health
```
Returns gateway health status, server count, and OAuth status.

```http
GET /servers
```
Lists all configured MCP servers with their type and status.

### Tool Operations

```http
GET /servers/{server_name}/tools
```
Lists all tools available from a specific server.

```http
POST /servers/{server_name}/tools/{tool_name}
Content-Type: application/json

{
  "arguments": {
    "param1": "value1",
    "param2": "value2"
  }
}
```
Invokes a tool and returns the result.

### OAuth Endpoints (when enabled)

```http
GET /auth/status
```
Returns OAuth configuration status.

```http
GET /auth/me
Authorization: Bearer <token>
```
Returns information about the authenticated user.

## OAuth 2.0 Security

Enable OAuth to secure your gateway:

```bash
# Environment configuration
export MCP_OAUTH_ENABLED=true
export MCP_OAUTH_ISSUER=https://identity.oraclecloud.com/
export MCP_OAUTH_AUDIENCE=https://my-gateway.example.com
export MCP_OAUTH_JWKS_URL=https://identity.oraclecloud.com/.well-known/jwks.json
```

Supported authentication methods:
- **JWT Validation**: Validates tokens against JWKS
- **Token Introspection**: Optional active token validation
- **Scope-based Authorization**: Restrict access based on OAuth scopes

## MCP Inspector Integration

[MCP Inspector](https://github.com/modelcontextprotocol/inspector) is the official debugging tool for MCP servers. Use it to troubleshoot and test your MCP servers before adding them to the gateway.

### Using MCP Inspector

```bash
# Install MCP Inspector
npm install -g @modelcontextprotocol/inspector

# Inspect a local STDIO server directly
npx @modelcontextprotocol/inspector python -m my_mcp_server

# Test OCI servers before adding to gateway
npx @modelcontextprotocol/inspector python -m mcp_servers.compute.server
npx @modelcontextprotocol/inspector python -m mcp_servers.objectstorage.server
```

### Why Use MCP Inspector?

1. **Pre-Gateway Testing**: Test each MCP server independently before adding to gateway
2. **Schema Validation**: Verify tool input/output schemas are correct
3. **Error Debugging**: Identify issues in tool implementations
4. **Performance Analysis**: Profile slow tools or operations
5. **Interactive Development**: Execute tools with custom parameters during development

### Inspector + Gateway Workflow

```
1. Develop MCP Server
        │
        ▼
2. Test with MCP Inspector ◄─── Debug & Fix Issues
        │
        ▼
3. Add to Gateway Config
        │
        ▼
4. Test via Gateway API
        │
        ▼
5. Deploy to Production
```

## Docker Deployment

### Build and Run

```bash
# Build
docker build -t multi-mcp-gateway .

# Run with config
docker run -p 8080:8080 \
  -v $(pwd)/config:/config \
  -e MCP_CONFIG_PATH=/config/servers.yaml \
  multi-mcp-gateway
```

### Docker Compose

```yaml
version: '3.8'
services:
  mcp-gateway:
    build: .
    ports:
      - "8080:8080"
    environment:
      - MCP_CONFIG_PATH=/config/servers.yaml
      - MCP_OAUTH_ENABLED=false
    volumes:
      - ./config:/config:ro
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8080/health"]
      interval: 30s
      timeout: 10s
      retries: 3
```

## Observability

### OpenTelemetry Integration

```bash
export OTEL_SERVICE_NAME=multi-mcp-gateway
export OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4317
export OTEL_TRACES_EXPORTER=otlp
```

### Prometheus Metrics

Metrics exposed on configurable port:

```bash
curl http://localhost:8081/metrics
```

Available metrics:
- `mcp_tool_invocations_total` - Total tool invocations
- `mcp_tool_duration_seconds` - Tool execution duration
- `mcp_server_connections_active` - Active connections
- `mcp_errors_total` - Error count by type

## Project Structure

```
multi-mcp-gateway/
├── mcp_http_gateway.py      # Main gateway server
├── server_config.py         # Server configuration management
├── server_connection.py     # MCP connection handling
├── oauth_security.py        # OAuth 2.0 implementation
├── oci_utilities.py         # OCI helper utilities (optional)
├── scripts/
│   └── setup.sh             # Cross-platform setup script
├── docs/
│   └── DEPLOYMENT.md        # Full deployment guide
├── config/
│   ├── servers.yaml.example # Example configuration
│   └── .env.example         # Example environment
├── tests/
│   └── test_gateway.py
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── pyproject.toml
├── LICENSE
└── README.md
```

## Branch Organization

This repository uses a two-branch strategy:

### `main` Branch (Public Release)
Contains only the production-ready gateway code:
- Core gateway modules (`mcp_http_gateway.py`, `server_config.py`, etc.)
- Configuration examples
- Docker support
- Documentation

### `development` Branch
Contains additional development and testing tools:
- Performance benchmarks
- Regression test suites
- Agent integration tests
- Internal analysis reports

## Core Modules

| Module | Description |
|--------|-------------|
| `mcp_http_gateway.py` | FastAPI server exposing MCP tools as HTTP endpoints |
| `server_config.py` | Configuration parsing (YAML, env vars, auto-discovery) |
| `server_connection.py` | MCP protocol handling for STDIO/HTTP/SSE |
| `oauth_security.py` | JWT validation, JWKS, token introspection |
| `oci_utilities.py` | OCI SDK helpers and common utilities |

## Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Test with MCP Inspector
4. Commit your changes (`git commit -m 'Add amazing feature'`)
5. Push to the branch (`git push origin feature/amazing-feature`)
6. Open a Pull Request

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Related Projects

- [Model Context Protocol](https://modelcontextprotocol.io/) - MCP specification
- [MCP Inspector](https://github.com/modelcontextprotocol/inspector) - MCP debugging tool
- [FastMCP](https://github.com/jlowin/fastmcp) - Python MCP framework
- [mcp-oci](https://github.com/adibirzu/mcp-oci) - OCI MCP Servers collection
- [mcp_oci_opsi](https://github.com/adibirzu/mcp_oci_opsi) - OCI Operations Insights MCP Server
- [mcp-oci-logan-server](https://github.com/adibirzu/mcp-oci-logan-server) - OCI Log Analytics MCP Server

## Support

- **Issues**: [GitHub Issues](https://github.com/adibirzu/multi-mcp-gateway/issues)
- **Discussions**: [GitHub Discussions](https://github.com/adibirzu/multi-mcp-gateway/discussions)
