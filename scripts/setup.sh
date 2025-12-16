#!/usr/bin/env bash
#
# Multi-MCP Gateway - Setup Script
# Installs all prerequisites based on the detected OS
#
# Usage:
#   ./scripts/setup.sh              # Full installation
#   ./scripts/setup.sh --check      # Check prerequisites only
#   ./scripts/setup.sh --gateway    # Install gateway only (skip OCI)
#   ./scripts/setup.sh --oci        # Install OCI CLI only
#
# Supported OS:
#   - macOS (Intel & Apple Silicon)
#   - Ubuntu/Debian
#   - RHEL/CentOS/Fedora
#   - Windows (via WSL2 or manual instructions)
#

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration
PYTHON_MIN_VERSION="3.11"
OCI_CLI_VERSION="latest"
VENV_DIR=".venv"

# =============================================================================
# Helper Functions
# =============================================================================

print_header() {
    echo ""
    echo -e "${BLUE}============================================${NC}"
    echo -e "${BLUE}  $1${NC}"
    echo -e "${BLUE}============================================${NC}"
    echo ""
}

print_success() {
    echo -e "${GREEN}[OK]${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

print_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

command_exists() {
    command -v "$1" >/dev/null 2>&1
}

version_gte() {
    # Returns 0 if $1 >= $2
    printf '%s\n%s' "$2" "$1" | sort -V -C
}

detect_os() {
    if [[ "$OSTYPE" == "darwin"* ]]; then
        OS="macos"
        if [[ $(uname -m) == "arm64" ]]; then
            ARCH="arm64"
        else
            ARCH="x86_64"
        fi
    elif [[ -f /etc/os-release ]]; then
        . /etc/os-release
        case "$ID" in
            ubuntu|debian|linuxmint)
                OS="debian"
                ;;
            rhel|centos|rocky|almalinux)
                OS="rhel"
                ;;
            fedora)
                OS="fedora"
                ;;
            *)
                OS="linux"
                ;;
        esac
        ARCH=$(uname -m)
    elif [[ "$OSTYPE" == "msys" || "$OSTYPE" == "cygwin" ]]; then
        OS="windows"
        ARCH=$(uname -m)
    else
        OS="unknown"
        ARCH=$(uname -m)
    fi
}

# =============================================================================
# Prerequisite Checks
# =============================================================================

check_python() {
    print_info "Checking Python installation..."

    if command_exists python3; then
        PYTHON_VERSION=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
        if version_gte "$PYTHON_VERSION" "$PYTHON_MIN_VERSION"; then
            print_success "Python $PYTHON_VERSION found (>= $PYTHON_MIN_VERSION required)"
            return 0
        else
            print_warning "Python $PYTHON_VERSION found, but $PYTHON_MIN_VERSION+ required"
            return 1
        fi
    else
        print_warning "Python 3 not found"
        return 1
    fi
}

check_pip() {
    print_info "Checking pip installation..."

    if command_exists pip3 || python3 -m pip --version >/dev/null 2>&1; then
        print_success "pip found"
        return 0
    else
        print_warning "pip not found"
        return 1
    fi
}

check_git() {
    print_info "Checking git installation..."

    if command_exists git; then
        GIT_VERSION=$(git --version | awk '{print $3}')
        print_success "git $GIT_VERSION found"
        return 0
    else
        print_warning "git not found"
        return 1
    fi
}

check_curl() {
    print_info "Checking curl installation..."

    if command_exists curl; then
        print_success "curl found"
        return 0
    else
        print_warning "curl not found"
        return 1
    fi
}

check_oci_cli() {
    print_info "Checking OCI CLI installation..."

    if command_exists oci; then
        OCI_VERSION=$(oci --version 2>/dev/null || echo "unknown")
        print_success "OCI CLI $OCI_VERSION found"
        return 0
    else
        print_warning "OCI CLI not found"
        return 1
    fi
}

check_oci_config() {
    print_info "Checking OCI configuration..."

    OCI_CONFIG="${OCI_CONFIG_FILE:-$HOME/.oci/config}"
    if [[ -f "$OCI_CONFIG" ]]; then
        print_success "OCI config found at $OCI_CONFIG"
        return 0
    else
        print_warning "OCI config not found at $OCI_CONFIG"
        return 1
    fi
}

check_docker() {
    print_info "Checking Docker installation (optional)..."

    if command_exists docker; then
        DOCKER_VERSION=$(docker --version | awk '{print $3}' | tr -d ',')
        print_success "Docker $DOCKER_VERSION found"
        return 0
    else
        print_warning "Docker not found (optional - needed for containerized deployment)"
        return 1
    fi
}

check_node() {
    print_info "Checking Node.js installation (optional for MCP Inspector)..."

    if command_exists node; then
        NODE_VERSION=$(node --version)
        print_success "Node.js $NODE_VERSION found"
        return 0
    else
        print_warning "Node.js not found (optional - needed for MCP Inspector)"
        return 1
    fi
}

# =============================================================================
# Installation Functions
# =============================================================================

install_homebrew() {
    if ! command_exists brew; then
        print_info "Installing Homebrew..."
        /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

        # Add to PATH for Apple Silicon
        if [[ "$ARCH" == "arm64" ]]; then
            echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile
            eval "$(/opt/homebrew/bin/brew shellenv)"
        fi
    fi
}

install_python_macos() {
    print_info "Installing Python $PYTHON_MIN_VERSION on macOS..."
    install_homebrew
    brew install python@3.11

    # Link python3.11
    brew link python@3.11
}

install_python_debian() {
    print_info "Installing Python $PYTHON_MIN_VERSION on Debian/Ubuntu..."

    # Add deadsnakes PPA for newer Python versions
    sudo apt-get update
    sudo apt-get install -y software-properties-common
    sudo add-apt-repository -y ppa:deadsnakes/ppa
    sudo apt-get update
    sudo apt-get install -y python3.11 python3.11-venv python3.11-dev python3-pip

    # Set python3.11 as default
    sudo update-alternatives --install /usr/bin/python3 python3 /usr/bin/python3.11 1
}

install_python_rhel() {
    print_info "Installing Python $PYTHON_MIN_VERSION on RHEL/CentOS..."

    sudo dnf install -y python3.11 python3.11-pip python3.11-devel
}

install_python_fedora() {
    print_info "Installing Python $PYTHON_MIN_VERSION on Fedora..."

    sudo dnf install -y python3.11 python3-pip python3-devel
}

install_git_macos() {
    print_info "Installing git on macOS..."
    install_homebrew
    brew install git
}

install_git_debian() {
    print_info "Installing git on Debian/Ubuntu..."
    sudo apt-get update
    sudo apt-get install -y git
}

install_git_rhel() {
    print_info "Installing git on RHEL/CentOS..."
    sudo dnf install -y git
}

install_curl_macos() {
    # curl is typically pre-installed on macOS
    print_info "curl should be pre-installed on macOS"
}

install_curl_debian() {
    print_info "Installing curl on Debian/Ubuntu..."
    sudo apt-get update
    sudo apt-get install -y curl
}

install_curl_rhel() {
    print_info "Installing curl on RHEL/CentOS..."
    sudo dnf install -y curl
}

install_oci_cli() {
    print_info "Installing OCI CLI..."

    if [[ "$OS" == "macos" ]]; then
        install_homebrew
        brew install oci-cli
    else
        # Universal installation via bash script
        bash -c "$(curl -L https://raw.githubusercontent.com/oracle/oci-cli/master/scripts/install/install.sh)" -- --accept-all-defaults

        # Add to PATH
        echo 'export PATH="$HOME/bin:$PATH"' >> ~/.bashrc
        export PATH="$HOME/bin:$PATH"
    fi
}

install_docker_macos() {
    print_info "Installing Docker on macOS..."
    install_homebrew
    brew install --cask docker
    print_warning "Please start Docker Desktop from Applications"
}

install_docker_debian() {
    print_info "Installing Docker on Debian/Ubuntu..."

    # Remove old versions
    sudo apt-get remove -y docker docker-engine docker.io containerd runc 2>/dev/null || true

    # Install prerequisites
    sudo apt-get update
    sudo apt-get install -y ca-certificates curl gnupg lsb-release

    # Add Docker's official GPG key
    sudo mkdir -p /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg

    # Set up repository
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

    # Install Docker
    sudo apt-get update
    sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin

    # Add user to docker group
    sudo usermod -aG docker $USER
    print_warning "Please log out and back in for docker group changes to take effect"
}

install_docker_rhel() {
    print_info "Installing Docker on RHEL/CentOS..."

    sudo dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo
    sudo dnf install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
    sudo systemctl start docker
    sudo systemctl enable docker
    sudo usermod -aG docker $USER
}

install_node_macos() {
    print_info "Installing Node.js on macOS..."
    install_homebrew
    brew install node
}

install_node_debian() {
    print_info "Installing Node.js on Debian/Ubuntu..."

    curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
    sudo apt-get install -y nodejs
}

install_node_rhel() {
    print_info "Installing Node.js on RHEL/CentOS..."

    curl -fsSL https://rpm.nodesource.com/setup_20.x | sudo bash -
    sudo dnf install -y nodejs
}

# =============================================================================
# Setup Functions
# =============================================================================

setup_virtual_environment() {
    print_header "Setting up Python Virtual Environment"

    if [[ -d "$VENV_DIR" ]]; then
        print_info "Virtual environment already exists at $VENV_DIR"
        read -p "Do you want to recreate it? (y/N): " recreate
        if [[ "$recreate" =~ ^[Yy]$ ]]; then
            rm -rf "$VENV_DIR"
        else
            return 0
        fi
    fi

    print_info "Creating virtual environment..."
    python3.11 -m venv "$VENV_DIR" || python3 -m venv "$VENV_DIR"

    print_info "Activating virtual environment..."
    source "$VENV_DIR/bin/activate"

    print_info "Upgrading pip..."
    pip install --upgrade pip

    print_success "Virtual environment created at $VENV_DIR"
}

install_python_dependencies() {
    print_header "Installing Python Dependencies"

    source "$VENV_DIR/bin/activate"

    if [[ -f "requirements.txt" ]]; then
        print_info "Installing from requirements.txt..."
        pip install -r requirements.txt
    else
        print_info "Installing core dependencies..."
        pip install fastapi uvicorn pydantic httpx PyYAML python-jose mcp anyio
    fi

    # Install optional OCI dependencies
    read -p "Install OCI SDK for OCI MCP servers? (Y/n): " install_oci
    if [[ ! "$install_oci" =~ ^[Nn]$ ]]; then
        print_info "Installing OCI SDK..."
        pip install oci
    fi

    # Install development dependencies
    read -p "Install development dependencies? (y/N): " install_dev
    if [[ "$install_dev" =~ ^[Yy]$ ]]; then
        print_info "Installing development dependencies..."
        pip install pytest pytest-asyncio pytest-cov black ruff mypy
    fi

    print_success "Python dependencies installed"
}

setup_oci_config() {
    print_header "Setting up OCI Configuration"

    OCI_CONFIG="${OCI_CONFIG_FILE:-$HOME/.oci/config}"

    if [[ -f "$OCI_CONFIG" ]]; then
        print_success "OCI config already exists at $OCI_CONFIG"
        return 0
    fi

    print_info "OCI configuration not found."
    echo ""
    echo "To configure OCI CLI, you'll need:"
    echo "  1. Your OCI tenancy OCID"
    echo "  2. Your user OCID"
    echo "  3. Your compartment OCID"
    echo "  4. An API key pair"
    echo ""
    echo "You can find these in the OCI Console under:"
    echo "  Profile -> User Settings -> API Keys"
    echo ""

    read -p "Would you like to run 'oci setup config' now? (Y/n): " setup_oci
    if [[ ! "$setup_oci" =~ ^[Nn]$ ]]; then
        oci setup config
    else
        print_warning "You'll need to configure OCI later before using OCI MCP servers"
        print_info "Run: oci setup config"
    fi
}

setup_gateway_config() {
    print_header "Setting up Gateway Configuration"

    # Create config directory
    mkdir -p config

    # Copy example config if not exists
    if [[ ! -f "config/servers.yaml" ]]; then
        if [[ -f "config/servers.yaml.example" ]]; then
            cp config/servers.yaml.example config/servers.yaml
            print_success "Created config/servers.yaml from example"
        else
            print_warning "No example config found. You'll need to create config/servers.yaml"
        fi
    else
        print_info "config/servers.yaml already exists"
    fi

    # Copy .env example if not exists
    if [[ ! -f "config/.env" ]]; then
        if [[ -f "config/.env.example" ]]; then
            cp config/.env.example config/.env
            print_success "Created config/.env from example"
        fi
    fi

    print_info "Edit config/servers.yaml to configure your MCP servers"
}

install_mcp_inspector() {
    print_header "Installing MCP Inspector"

    if ! command_exists node; then
        print_warning "Node.js not installed. Skipping MCP Inspector."
        return 1
    fi

    read -p "Install MCP Inspector globally? (Y/n): " install_inspector
    if [[ ! "$install_inspector" =~ ^[Nn]$ ]]; then
        npm install -g @modelcontextprotocol/inspector
        print_success "MCP Inspector installed"
        print_info "Usage: npx @modelcontextprotocol/inspector python -m your_mcp_server"
    fi
}

# =============================================================================
# Main Functions
# =============================================================================

check_all_prerequisites() {
    print_header "Checking Prerequisites"

    local all_ok=true

    check_python || all_ok=false
    check_pip || all_ok=false
    check_git || all_ok=false
    check_curl || all_ok=false
    check_oci_cli || all_ok=false
    check_oci_config || all_ok=false
    check_docker || true  # Optional
    check_node || true    # Optional

    echo ""
    if $all_ok; then
        print_success "All required prerequisites are installed!"
    else
        print_warning "Some prerequisites are missing. Run without --check to install them."
    fi
}

install_prerequisites() {
    print_header "Installing Prerequisites for $OS ($ARCH)"

    # Install based on OS
    case "$OS" in
        macos)
            check_git || install_git_macos
            check_curl || install_curl_macos
            check_python || install_python_macos
            ;;
        debian)
            check_git || install_git_debian
            check_curl || install_curl_debian
            check_python || install_python_debian
            ;;
        rhel)
            check_git || install_git_rhel
            check_curl || install_curl_rhel
            check_python || install_python_rhel
            ;;
        fedora)
            check_git || install_git_rhel
            check_curl || install_curl_rhel
            check_python || install_python_fedora
            ;;
        windows)
            print_error "Windows detected. Please use WSL2 or install manually."
            echo ""
            echo "For Windows, we recommend:"
            echo "  1. Install WSL2: wsl --install"
            echo "  2. Install Ubuntu from Microsoft Store"
            echo "  3. Run this script inside WSL2"
            echo ""
            echo "Or install manually:"
            echo "  - Python 3.11+: https://www.python.org/downloads/"
            echo "  - Git: https://git-scm.com/download/win"
            echo "  - OCI CLI: https://docs.oracle.com/en-us/iaas/Content/API/SDKDocs/cliinstall.htm"
            exit 1
            ;;
        *)
            print_warning "Unknown OS. Attempting generic installation..."
            ;;
    esac
}

install_oci_prerequisites() {
    print_header "Installing OCI Prerequisites"

    check_oci_cli || install_oci_cli
    check_oci_config || setup_oci_config
}

install_optional_tools() {
    print_header "Installing Optional Tools"

    # Docker
    read -p "Install Docker for containerized deployment? (y/N): " install_docker_opt
    if [[ "$install_docker_opt" =~ ^[Yy]$ ]]; then
        case "$OS" in
            macos) install_docker_macos ;;
            debian) install_docker_debian ;;
            rhel|fedora) install_docker_rhel ;;
        esac
    fi

    # Node.js for MCP Inspector
    if ! check_node; then
        read -p "Install Node.js for MCP Inspector? (y/N): " install_node_opt
        if [[ "$install_node_opt" =~ ^[Yy]$ ]]; then
            case "$OS" in
                macos) install_node_macos ;;
                debian) install_node_debian ;;
                rhel|fedora) install_node_rhel ;;
            esac
        fi
    fi
}

full_installation() {
    print_header "Multi-MCP Gateway - Full Installation"

    echo "This script will install:"
    echo "  - Python $PYTHON_MIN_VERSION+"
    echo "  - Git"
    echo "  - curl"
    echo "  - OCI CLI (optional)"
    echo "  - Docker (optional)"
    echo "  - Node.js & MCP Inspector (optional)"
    echo ""

    read -p "Continue with installation? (Y/n): " continue_install
    if [[ "$continue_install" =~ ^[Nn]$ ]]; then
        print_info "Installation cancelled."
        exit 0
    fi

    # Install core prerequisites
    install_prerequisites

    # Install OCI prerequisites
    read -p "Install OCI CLI for OCI MCP servers? (Y/n): " install_oci_opt
    if [[ ! "$install_oci_opt" =~ ^[Nn]$ ]]; then
        install_oci_prerequisites
    fi

    # Install optional tools
    install_optional_tools

    # Setup Python environment
    setup_virtual_environment
    install_python_dependencies

    # Setup gateway configuration
    setup_gateway_config

    # Install MCP Inspector
    install_mcp_inspector

    # Final summary
    print_header "Installation Complete!"

    echo "To get started:"
    echo ""
    echo "  1. Activate the virtual environment:"
    echo "     source $VENV_DIR/bin/activate"
    echo ""
    echo "  2. Configure your MCP servers:"
    echo "     Edit config/servers.yaml"
    echo ""
    echo "  3. Start the gateway:"
    echo "     python mcp_http_gateway.py"
    echo ""
    echo "  4. Test the gateway:"
    echo "     curl http://localhost:8080/health"
    echo ""

    if check_oci_cli >/dev/null 2>&1; then
        echo "  For OCI MCP servers, ensure your OCI config is set up:"
        echo "     cat ~/.oci/config"
        echo ""
    fi

    print_success "Setup complete! Happy building!"
}

# =============================================================================
# Main Entry Point
# =============================================================================

main() {
    # Detect OS
    detect_os
    print_info "Detected OS: $OS ($ARCH)"

    # Parse arguments
    case "${1:-}" in
        --check)
            check_all_prerequisites
            ;;
        --gateway)
            install_prerequisites
            setup_virtual_environment
            install_python_dependencies
            setup_gateway_config
            ;;
        --oci)
            install_oci_prerequisites
            ;;
        --help|-h)
            echo "Multi-MCP Gateway Setup Script"
            echo ""
            echo "Usage: $0 [OPTIONS]"
            echo ""
            echo "Options:"
            echo "  (none)      Full installation"
            echo "  --check     Check prerequisites only"
            echo "  --gateway   Install gateway only (skip OCI)"
            echo "  --oci       Install OCI CLI only"
            echo "  --help      Show this help message"
            echo ""
            ;;
        *)
            full_installation
            ;;
    esac
}

# Run main function
main "$@"
