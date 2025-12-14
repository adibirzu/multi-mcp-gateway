"""
Shared pytest fixtures for MCP-Agent integration testing

Uses REAL OCI GenAI Agent - no mocks!

These fixtures provide:
- OCI configuration and clients
- Agent session management
- Common test utilities

Usage in tests:
    def test_example(agent_runtime_client, agent_endpoint_id, agent_session):
        # Use fixtures directly in test functions
        pass
"""
import os
import sys
import pytest
import logging
from pathlib import Path
from typing import Generator, Any

import oci
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configure logging for tests
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


# ============================================================================
# OCI Configuration Fixtures
# ============================================================================

@pytest.fixture(scope="session")
def oci_profile() -> str:
    """Get OCI CLI profile name"""
    return os.getenv("OCI_PROFILE", "DEFAULT")


@pytest.fixture(scope="session")
def oci_region() -> str:
    """Get OCI region"""
    return os.getenv("OCI_REGION", "uk-london-1")


@pytest.fixture(scope="session")
def oci_config(oci_profile: str) -> dict:
    """Load OCI configuration from CLI config file"""
    try:
        config = oci.config.from_file(profile_name=oci_profile)
        logger.info(f"Loaded OCI config for profile: {oci_profile}")
        return config
    except Exception as e:
        pytest.skip(f"Could not load OCI config: {e}")


@pytest.fixture(scope="session")
def oci_signer(oci_config: dict) -> oci.signer.Signer:
    """Create OCI request signer"""
    return oci.signer.Signer(
        tenancy=oci_config["tenancy"],
        user=oci_config["user"],
        fingerprint=oci_config["fingerprint"],
        private_key_file_location=oci_config["key_file"],
        pass_phrase=oci_config.get("pass_phrase"),
    )


# ============================================================================
# Agent Configuration Fixtures
# ============================================================================

@pytest.fixture(scope="session")
def agent_id() -> str:
    """Get the GenAI Agent ID"""
    agent_id = os.getenv("FINOPS_AGENT_ID")
    if not agent_id:
        pytest.skip("FINOPS_AGENT_ID not set - skipping agent tests")
    return agent_id


@pytest.fixture(scope="session")
def agent_endpoint_id() -> str:
    """Get the GenAI Agent Endpoint ID"""
    endpoint_id = os.getenv("FINOPS_AGENT_ENDPOINT_ID")
    if not endpoint_id:
        pytest.skip("FINOPS_AGENT_ENDPOINT_ID not set - skipping agent tests")
    return endpoint_id


@pytest.fixture(scope="session")
def compartment_id() -> str:
    """Get the compartment OCID"""
    compartment_id = os.getenv("FINOPS_COMPARTMENT_OCID")
    if not compartment_id:
        pytest.skip("FINOPS_COMPARTMENT_OCID not set")
    return compartment_id


# ============================================================================
# OCI Client Fixtures
# ============================================================================

@pytest.fixture(scope="session")
def agent_runtime_client(
    oci_config: dict,
    oci_signer: oci.signer.Signer,
    oci_region: str
) -> oci.generative_ai_agent_runtime.GenerativeAiAgentRuntimeClient:
    """Create OCI GenAI Agent Runtime client"""
    client = oci.generative_ai_agent_runtime.GenerativeAiAgentRuntimeClient(
        config=oci_config,
        signer=oci_signer
    )
    client.base_client.set_region(oci_region)
    # Increase timeout for agent responses
    client.base_client.timeout = (10, 120)  # (connection, read) timeouts
    logger.info(f"Created Agent Runtime client for region: {oci_region}")
    return client


@pytest.fixture(scope="session")
def agent_admin_client(
    oci_config: dict,
    oci_signer: oci.signer.Signer,
    oci_region: str
) -> oci.generative_ai_agent.GenerativeAiAgentClient:
    """Create OCI GenAI Agent Admin client (for agent management)"""
    client = oci.generative_ai_agent.GenerativeAiAgentClient(
        config=oci_config,
        signer=oci_signer
    )
    client.base_client.set_region(oci_region)
    return client


# ============================================================================
# Agent Session Fixtures
# ============================================================================

@pytest.fixture
def agent_session(
    agent_runtime_client: oci.generative_ai_agent_runtime.GenerativeAiAgentRuntimeClient,
    agent_endpoint_id: str
) -> str:
    """
    Create a new agent session for testing

    Each test gets a fresh session to avoid context pollution.
    Session is created before the test and cleaned up after.
    """
    session_details = oci.generative_ai_agent_runtime.models.CreateSessionDetails(
        display_name="pytest-session"
    )

    try:
        response = agent_runtime_client.create_session(
            agent_endpoint_id=agent_endpoint_id,
            create_session_details=session_details
        )
        session_id = response.data.id
        logger.info(f"Created test session: {session_id[:30]}...")
        return session_id
    except oci.exceptions.ServiceError as e:
        pytest.fail(f"Failed to create agent session: {e.message}")


@pytest.fixture(scope="class")
def shared_agent_session(
    agent_runtime_client: oci.generative_ai_agent_runtime.GenerativeAiAgentRuntimeClient,
    agent_endpoint_id: str
) -> str:
    """
    Create a shared agent session for a test class

    Use this when you want to test multi-turn conversations
    where context should be preserved across tests.
    """
    session_details = oci.generative_ai_agent_runtime.models.CreateSessionDetails(
        display_name="pytest-shared-session"
    )

    try:
        response = agent_runtime_client.create_session(
            agent_endpoint_id=agent_endpoint_id,
            create_session_details=session_details
        )
        session_id = response.data.id
        logger.info(f"Created shared test session: {session_id[:30]}...")
        return session_id
    except oci.exceptions.ServiceError as e:
        pytest.fail(f"Failed to create shared agent session: {e.message}")


# ============================================================================
# MCP Gateway Fixtures
# ============================================================================

@pytest.fixture(scope="session")
def mcp_gateway_url() -> str:
    """Get MCP HTTP Gateway URL"""
    return os.getenv("MCP_GATEWAY_URL", "http://localhost:8080")


@pytest.fixture(scope="session")
def mcp_gateway_available(mcp_gateway_url: str) -> bool:
    """Check if MCP HTTP Gateway is running"""
    import httpx

    try:
        response = httpx.get(f"{mcp_gateway_url}/health", timeout=5.0)
        return response.status_code == 200
    except Exception:
        return False


# ============================================================================
# Utility Functions
# ============================================================================

def send_chat_message(
    client: oci.generative_ai_agent_runtime.GenerativeAiAgentRuntimeClient,
    endpoint_id: str,
    session_id: str,
    message: str,
    stream: bool = False
) -> dict:
    """
    Send a chat message to the agent and return the response

    Args:
        client: Agent runtime client
        endpoint_id: Agent endpoint OCID
        session_id: Session ID
        message: User message
        stream: Whether to stream the response

    Returns:
        Dict with response text and metadata
    """
    chat_details = oci.generative_ai_agent_runtime.models.ChatDetails(
        user_message=message,
        session_id=session_id,
        should_stream=stream
    )

    response = client.chat(
        agent_endpoint_id=endpoint_id,
        chat_details=chat_details
    )

    # Extract response text
    content = response.data.message.content
    if isinstance(content, list) and len(content) > 0:
        response_text = content[0].text
    else:
        response_text = content.text if hasattr(content, 'text') else str(content)

    return {
        "text": response_text,
        "session_id": response.data.session_id,
        "traces": getattr(response.data, 'traces', None),
        "citations": getattr(response.data, 'citations', None)
    }


@pytest.fixture
def chat_helper(agent_runtime_client, agent_endpoint_id):
    """Provide a helper function for sending chat messages"""
    def _send(session_id: str, message: str) -> dict:
        return send_chat_message(
            agent_runtime_client,
            agent_endpoint_id,
            session_id,
            message
        )
    return _send


# ============================================================================
# Test Markers
# ============================================================================

def pytest_configure(config):
    """Register custom markers"""
    config.addinivalue_line(
        "markers",
        "requires_agent: mark test as requiring OCI GenAI Agent connection"
    )
    config.addinivalue_line(
        "markers",
        "requires_gateway: mark test as requiring MCP HTTP Gateway"
    )
    config.addinivalue_line(
        "markers",
        "slow: mark test as slow running"
    )


def pytest_collection_modifyitems(config, items):
    """Automatically apply markers based on fixture usage"""
    for item in items:
        # Check if test uses agent fixtures
        if "agent_session" in item.fixturenames or "agent_runtime_client" in item.fixturenames:
            item.add_marker(pytest.mark.requires_agent)

        # Check if test uses gateway fixtures
        if "mcp_gateway_url" in item.fixturenames:
            item.add_marker(pytest.mark.requires_gateway)
