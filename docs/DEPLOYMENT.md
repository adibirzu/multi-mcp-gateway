# Multi-MCP Gateway - Deployment Guide

This guide covers all deployment options for the Multi-MCP Gateway, from local development to production cloud environments.

## Table of Contents

1. [Prerequisites](#prerequisites)
2. [Quick Start](#quick-start)
3. [Local Development](#local-development)
4. [Docker Deployment](#docker-deployment)
5. [Production Deployment](#production-deployment)
6. [OCI (Oracle Cloud) Deployment](#oci-oracle-cloud-deployment)
7. [Kubernetes Deployment](#kubernetes-deployment)
8. [Security Configuration](#security-configuration)
9. [Monitoring & Observability](#monitoring--observability)
10. [Troubleshooting](#troubleshooting)

---

## Prerequisites

### Automated Installation

Use our setup script for automated prerequisite installation:

```bash
# Full installation (interactive)
./scripts/setup.sh

# Check prerequisites only
./scripts/setup.sh --check

# Install gateway only (no OCI)
./scripts/setup.sh --gateway

# Install OCI CLI only
./scripts/setup.sh --oci
```

### Manual Installation

#### Required

| Prerequisite | Version | Installation |
|-------------|---------|--------------|
| Python | 3.11+ | See below |
| pip | Latest | Included with Python |
| Git | Any | See below |

#### Optional

| Prerequisite | Version | Purpose |
|-------------|---------|---------|
| OCI CLI | Latest | OCI MCP servers |
| Docker | 20.10+ | Containerized deployment |
| Node.js | 18+ | MCP Inspector |

### OS-Specific Installation

<details>
<summary><strong>macOS</strong></summary>

```bash
# Install Homebrew (if not installed)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# Install Python 3.11
brew install python@3.11

# Install Git
brew install git

# Install OCI CLI (optional)
brew install oci-cli

# Install Docker (optional)
brew install --cask docker

# Install Node.js (optional, for MCP Inspector)
brew install node
```
</details>

<details>
<summary><strong>Ubuntu/Debian</strong></summary>

```bash
# Update package list
sudo apt-get update

# Install Python 3.11
sudo add-apt-repository ppa:deadsnakes/ppa
sudo apt-get update
sudo apt-get install -y python3.11 python3.11-venv python3.11-dev python3-pip

# Install Git
sudo apt-get install -y git curl

# Install OCI CLI (optional)
bash -c "$(curl -L https://raw.githubusercontent.com/oracle/oci-cli/master/scripts/install/install.sh)"

# Install Docker (optional)
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER

# Install Node.js (optional)
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt-get install -y nodejs
```
</details>

<details>
<summary><strong>RHEL/CentOS/Fedora</strong></summary>

```bash
# Install Python 3.11
sudo dnf install -y python3.11 python3.11-pip python3-devel

# Install Git
sudo dnf install -y git curl

# Install OCI CLI (optional)
bash -c "$(curl -L https://raw.githubusercontent.com/oracle/oci-cli/master/scripts/install/install.sh)"

# Install Docker (optional)
sudo dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo
sudo dnf install -y docker-ce docker-ce-cli containerd.io
sudo systemctl start docker
sudo systemctl enable docker
```
</details>

<details>
<summary><strong>Windows</strong></summary>

**Recommended: Use WSL2**

```powershell
# Install WSL2
wsl --install

# Install Ubuntu
wsl --install -d Ubuntu

# Then follow Ubuntu instructions inside WSL2
```

**Native Windows:**

1. Download Python 3.11+ from [python.org](https://www.python.org/downloads/)
2. Download Git from [git-scm.com](https://git-scm.com/download/win)
3. Download OCI CLI from [Oracle docs](https://docs.oracle.com/en-us/iaas/Content/API/SDKDocs/cliinstall.htm)
4. Download Docker Desktop from [docker.com](https://www.docker.com/products/docker-desktop/)
</details>

---

## Quick Start

```bash
# 1. Clone the repository
git clone https://github.com/adibirzu/multi-mcp-gateway.git
cd multi-mcp-gateway

# 2. Run setup script
./scripts/setup.sh

# 3. Activate virtual environment
source .venv/bin/activate

# 4. Configure servers
cp config/servers.yaml.example config/servers.yaml
# Edit config/servers.yaml with your servers

# 5. Start the gateway
python mcp_http_gateway.py

# 6. Test
curl http://localhost:8080/health
```

---

## Local Development

### Step 1: Clone and Setup

```bash
git clone https://github.com/adibirzu/multi-mcp-gateway.git
cd multi-mcp-gateway

# Create virtual environment
python3.11 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Install development dependencies
pip install -e ".[dev]"
```

### Step 2: Configure Servers

```bash
# Copy example configuration
cp config/servers.yaml.example config/servers.yaml
cp config/.env.example config/.env
```

Edit `config/servers.yaml`:

```yaml
servers:
  # Example: Local Python MCP server
  my-server:
    type: stdio
    command: python
    args: ["-m", "my_mcp_package.server"]
    cwd: /path/to/your/project
    timeout: 60
```

### Step 3: Start the Gateway

```bash
# Using config file
MCP_CONFIG_PATH=config/servers.yaml python mcp_http_gateway.py

# Using auto-discovery
MCP_BASE_PATH=/path/to/mcp/projects python mcp_http_gateway.py

# With custom port
MCP_GATEWAY_PORT=9000 python mcp_http_gateway.py
```

### Step 4: Test with MCP Inspector

```bash
# Install MCP Inspector
npm install -g @modelcontextprotocol/inspector

# Test a server directly
npx @modelcontextprotocol/inspector python -m my_mcp_server

# Test through gateway
curl http://localhost:8080/servers
curl http://localhost:8080/servers/my-server/tools
```

---

## Docker Deployment

### Build the Image

```bash
# Build
docker build -t multi-mcp-gateway:latest .

# Build with specific tag
docker build -t multi-mcp-gateway:1.0.0 .
```

### Run with Docker

```bash
# Basic run
docker run -p 8080:8080 multi-mcp-gateway

# With configuration
docker run -p 8080:8080 \
  -v $(pwd)/config:/config:ro \
  -e MCP_CONFIG_PATH=/config/servers.yaml \
  multi-mcp-gateway

# With environment variables
docker run -p 8080:8080 \
  -e MCP_GATEWAY_PORT=8080 \
  -e MCP_OAUTH_ENABLED=false \
  multi-mcp-gateway
```

### Docker Compose

```bash
# Start services
docker-compose up -d

# View logs
docker-compose logs -f mcp-gateway

# Stop services
docker-compose down
```

#### docker-compose.yml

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
    restart: unless-stopped
```

---

## Production Deployment

### Systemd Service (Linux)

Create `/etc/systemd/system/mcp-gateway.service`:

```ini
[Unit]
Description=Multi-MCP Gateway
After=network.target

[Service]
Type=simple
User=mcp-gateway
Group=mcp-gateway
WorkingDirectory=/opt/mcp-gateway
Environment="PATH=/opt/mcp-gateway/.venv/bin"
Environment="MCP_CONFIG_PATH=/opt/mcp-gateway/config/servers.yaml"
Environment="MCP_OAUTH_ENABLED=true"
Environment="MCP_OAUTH_ISSUER=https://identity.example.com/"
ExecStart=/opt/mcp-gateway/.venv/bin/python mcp_http_gateway.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

Enable and start:

```bash
sudo systemctl daemon-reload
sudo systemctl enable mcp-gateway
sudo systemctl start mcp-gateway
sudo systemctl status mcp-gateway
```

### Nginx Reverse Proxy

```nginx
upstream mcp_gateway {
    server 127.0.0.1:8080;
    keepalive 32;
}

server {
    listen 443 ssl http2;
    server_name mcp-gateway.example.com;

    ssl_certificate /etc/letsencrypt/live/mcp-gateway.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/mcp-gateway.example.com/privkey.pem;

    location / {
        proxy_pass http://mcp_gateway;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 86400;
    }

    location /health {
        proxy_pass http://mcp_gateway/health;
        access_log off;
    }
}
```

---

## OCI (Oracle Cloud) Deployment

### Prerequisites

1. OCI CLI configured:
```bash
oci setup config
```

2. Required OCI resources:
   - Compartment
   - VCN with public subnet
   - Compute instance or Container Engine for Kubernetes (OKE)

### Option 1: OCI Compute Instance

```bash
# Create compute instance
oci compute instance launch \
  --compartment-id $COMPARTMENT_ID \
  --availability-domain $AD \
  --shape "VM.Standard.E4.Flex" \
  --shape-config '{"ocpus":2,"memoryInGBs":16}' \
  --image-id $ORACLE_LINUX_IMAGE_ID \
  --subnet-id $SUBNET_ID \
  --ssh-authorized-keys-file ~/.ssh/id_rsa.pub \
  --display-name "mcp-gateway"
```

Then SSH and install:

```bash
# SSH to instance
ssh opc@<instance-ip>

# Install prerequisites
sudo dnf install -y python3.11 git

# Clone and setup
git clone https://github.com/adibirzu/multi-mcp-gateway.git
cd multi-mcp-gateway
./scripts/setup.sh
```

### Option 2: OCI Container Instances

```bash
# Push image to OCIR
docker tag multi-mcp-gateway:latest <region>.ocir.io/<tenancy>/multi-mcp-gateway:latest
docker push <region>.ocir.io/<tenancy>/multi-mcp-gateway:latest

# Create container instance
oci container-instances container-instance create \
  --compartment-id $COMPARTMENT_ID \
  --availability-domain $AD \
  --display-name "mcp-gateway" \
  --shape "CI.Standard.E4.Flex" \
  --shape-config '{"ocpus":2,"memoryInGBs":16}' \
  --containers '[{
    "imageUrl":"<region>.ocir.io/<tenancy>/multi-mcp-gateway:latest",
    "displayName":"gateway"
  }]' \
  --vnics '[{"subnetId":"'$SUBNET_ID'"}]'
```

### Option 3: OKE (Kubernetes)

See [Kubernetes Deployment](#kubernetes-deployment) section.

### OCI-Specific Configuration

For OCI MCP servers, mount OCI config:

```yaml
# docker-compose.yml for OCI
services:
  mcp-gateway:
    volumes:
      - ./config:/config:ro
      - ~/.oci:/home/appuser/.oci:ro  # Mount OCI config
    environment:
      - OCI_CONFIG_FILE=/home/appuser/.oci/config
```

---

## Kubernetes Deployment

### Kubernetes Manifests

#### Namespace

```yaml
# k8s/namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: mcp-gateway
```

#### ConfigMap

```yaml
# k8s/configmap.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: mcp-gateway-config
  namespace: mcp-gateway
data:
  servers.yaml: |
    servers:
      example-server:
        type: stdio
        command: python
        args: ["-m", "example_server"]
```

#### Secret

```yaml
# k8s/secret.yaml
apiVersion: v1
kind: Secret
metadata:
  name: mcp-gateway-secrets
  namespace: mcp-gateway
type: Opaque
stringData:
  OAUTH_CLIENT_SECRET: "your-secret"
```

#### Deployment

```yaml
# k8s/deployment.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: mcp-gateway
  namespace: mcp-gateway
spec:
  replicas: 2
  selector:
    matchLabels:
      app: mcp-gateway
  template:
    metadata:
      labels:
        app: mcp-gateway
    spec:
      containers:
      - name: gateway
        image: multi-mcp-gateway:latest
        ports:
        - containerPort: 8080
        env:
        - name: MCP_CONFIG_PATH
          value: /config/servers.yaml
        - name: MCP_OAUTH_ENABLED
          value: "true"
        envFrom:
        - secretRef:
            name: mcp-gateway-secrets
        volumeMounts:
        - name: config
          mountPath: /config
        resources:
          requests:
            memory: "256Mi"
            cpu: "250m"
          limits:
            memory: "512Mi"
            cpu: "500m"
        livenessProbe:
          httpGet:
            path: /health
            port: 8080
          initialDelaySeconds: 10
          periodSeconds: 30
        readinessProbe:
          httpGet:
            path: /health
            port: 8080
          initialDelaySeconds: 5
          periodSeconds: 10
      volumes:
      - name: config
        configMap:
          name: mcp-gateway-config
```

#### Service

```yaml
# k8s/service.yaml
apiVersion: v1
kind: Service
metadata:
  name: mcp-gateway
  namespace: mcp-gateway
spec:
  selector:
    app: mcp-gateway
  ports:
  - port: 80
    targetPort: 8080
  type: ClusterIP
```

#### Ingress

```yaml
# k8s/ingress.yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: mcp-gateway
  namespace: mcp-gateway
  annotations:
    kubernetes.io/ingress.class: nginx
    cert-manager.io/cluster-issuer: letsencrypt-prod
spec:
  tls:
  - hosts:
    - mcp-gateway.example.com
    secretName: mcp-gateway-tls
  rules:
  - host: mcp-gateway.example.com
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: mcp-gateway
            port:
              number: 80
```

### Deploy to Kubernetes

```bash
# Apply all manifests
kubectl apply -f k8s/

# Check status
kubectl get pods -n mcp-gateway
kubectl logs -n mcp-gateway -l app=mcp-gateway

# Port forward for testing
kubectl port-forward -n mcp-gateway svc/mcp-gateway 8080:80
```

---

## Security Configuration

### Enable OAuth 2.0

```bash
# Environment variables
export MCP_OAUTH_ENABLED=true
export MCP_OAUTH_ISSUER=https://identity.oraclecloud.com/
export MCP_OAUTH_AUDIENCE=https://mcp-gateway.example.com
export MCP_OAUTH_JWKS_URL=https://identity.oraclecloud.com/.well-known/jwks.json
```

### OCI IDCS Configuration

1. Create IDCS Application:
   - Type: Confidential Application
   - Grant Types: Client Credentials, Authorization Code
   - Scope: Define custom scopes (e.g., `mcp:read`, `mcp:write`)

2. Configure Gateway:
```bash
export MCP_OAUTH_ISSUER=https://idcs-<tenancy>.identity.oraclecloud.com/
export MCP_OAUTH_AUDIENCE=<your-app-client-id>
export MCP_OAUTH_JWKS_URL=https://idcs-<tenancy>.identity.oraclecloud.com/admin/v1/SigningCert/jwk
```

### TLS/SSL

For production, always use HTTPS:

```bash
# Using reverse proxy (recommended)
# Configure Nginx/Traefik with TLS termination

# Or direct TLS (requires uvicorn SSL config)
# Not recommended - use reverse proxy instead
```

---

## Monitoring & Observability

### Health Checks

```bash
# Basic health
curl http://localhost:8080/health

# Detailed health with server status
curl http://localhost:8080/health?detailed=true
```

### OpenTelemetry

```bash
# Enable tracing
export OTEL_SERVICE_NAME=multi-mcp-gateway
export OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4317
export OTEL_TRACES_EXPORTER=otlp
```

### Prometheus Metrics

```bash
# Scrape endpoint
curl http://localhost:8081/metrics
```

### Logging

```bash
# Set log level
export LOG_LEVEL=INFO  # DEBUG, INFO, WARNING, ERROR

# JSON logging for production
export LOG_FORMAT=json
```

---

## Troubleshooting

### Common Issues

#### Gateway won't start

```bash
# Check Python version
python3 --version  # Should be 3.11+

# Check dependencies
pip list | grep -E "fastapi|uvicorn|mcp"

# Check config file
python -c "import yaml; yaml.safe_load(open('config/servers.yaml'))"
```

#### Server connection failures

```bash
# Test server directly with MCP Inspector
npx @modelcontextprotocol/inspector python -m your_server

# Check server logs
tail -f /var/log/mcp-gateway.log

# Test specific server
curl http://localhost:8080/servers/server-name/tools
```

#### OCI authentication errors

```bash
# Verify OCI config
oci iam region list

# Check config file permissions
ls -la ~/.oci/config  # Should be 600

# Test OCI connectivity
oci os ns get
```

#### Docker issues

```bash
# Check container logs
docker logs mcp-gateway

# Shell into container
docker exec -it mcp-gateway /bin/bash

# Check mounted volumes
docker inspect mcp-gateway | jq '.[0].Mounts'
```

### Debug Mode

```bash
# Enable debug logging
LOG_LEVEL=DEBUG python mcp_http_gateway.py

# Verbose curl
curl -v http://localhost:8080/health
```

### Getting Help

- **GitHub Issues**: [Report bugs](https://github.com/adibirzu/multi-mcp-gateway/issues)
- **Discussions**: [Ask questions](https://github.com/adibirzu/multi-mcp-gateway/discussions)

---

## Next Steps

1. **Configure your MCP servers** in `config/servers.yaml`
2. **Enable OAuth** for production security
3. **Set up monitoring** with OpenTelemetry
4. **Deploy to production** using your preferred method

See the main [README.md](../README.md) for API reference and usage examples.
