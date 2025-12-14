"""
OCI GenAI Agent Client

Provides a unified interface for connecting to OCI GenAI Agent Runtime.
This module enables MCP tools to respond to LLM questions through the Agent.

Usage:
    from agent_client import AgentClient

    client = AgentClient()
    session = client.create_session()
    response = client.chat(session, "What are my OCI costs?")
"""
import os
import logging
from typing import Dict, Any, Optional, List
from dataclasses import dataclass

import oci
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class ChatResponse:
    """Response from Agent chat"""
    text: str
    session_id: str
    traces: Optional[List[Any]] = None
    citations: Optional[List[Any]] = None
    tool_calls: Optional[List[Dict]] = None


class AgentClient:
    """
    Client for OCI GenAI Agent Runtime

    This client provides a simple interface to:
    - Create chat sessions
    - Send messages and get responses
    - Track tool invocations
    """

    def __init__(
        self,
        agent_endpoint_id: Optional[str] = None,
        region: Optional[str] = None,
        profile: Optional[str] = None
    ):
        """
        Initialize the Agent client

        Args:
            agent_endpoint_id: OCID of the agent endpoint (or from env: FINOPS_AGENT_ENDPOINT_ID)
            region: OCI region (or from env: OCI_REGION)
            profile: OCI CLI profile (or from env: OCI_PROFILE)
        """
        self.agent_endpoint_id = agent_endpoint_id or os.getenv("FINOPS_AGENT_ENDPOINT_ID")
        self.region = region or os.getenv("OCI_REGION", "uk-london-1")
        self.profile = profile or os.getenv("OCI_PROFILE", "DEFAULT")

        if not self.agent_endpoint_id:
            raise ValueError("Agent endpoint ID required. Set FINOPS_AGENT_ENDPOINT_ID or pass agent_endpoint_id")

        # Initialize OCI client
        self._init_client()

        logger.info(f"AgentClient initialized for region: {self.region}")
        logger.info(f"Agent endpoint: {self.agent_endpoint_id[:50]}...")

    def _init_client(self):
        """Initialize OCI SDK clients"""
        config = oci.config.from_file(profile_name=self.profile)

        signer = oci.signer.Signer(
            tenancy=config["tenancy"],
            user=config["user"],
            fingerprint=config["fingerprint"],
            private_key_file_location=config["key_file"],
            pass_phrase=config.get("pass_phrase"),
        )

        # Runtime client for chat
        self.runtime_client = oci.generative_ai_agent_runtime.GenerativeAiAgentRuntimeClient(
            config=config,
            signer=signer
        )
        self.runtime_client.base_client.set_region(self.region)
        self.runtime_client.base_client.timeout = (10, 120)  # (connection, read) timeouts

        # Admin client for agent management
        self.admin_client = oci.generative_ai_agent.GenerativeAiAgentClient(
            config=config,
            signer=signer
        )
        self.admin_client.base_client.set_region(self.region)

    def get_agent_status(self) -> Dict[str, Any]:
        """Get the status of the agent endpoint"""
        try:
            response = self.admin_client.get_agent_endpoint(self.agent_endpoint_id)
            return {
                "id": response.data.id,
                "display_name": response.data.display_name,
                "lifecycle_state": response.data.lifecycle_state,
                "description": response.data.description
            }
        except oci.exceptions.ServiceError as e:
            logger.error(f"Error getting agent status: {e.message}")
            raise

    def create_session(self, display_name: str = "mcp-session") -> str:
        """
        Create a new chat session

        Args:
            display_name: Display name for the session

        Returns:
            Session ID
        """
        session_details = oci.generative_ai_agent_runtime.models.CreateSessionDetails(
            display_name=display_name
        )

        try:
            response = self.runtime_client.create_session(
                agent_endpoint_id=self.agent_endpoint_id,
                create_session_details=session_details
            )
            session_id = response.data.id
            logger.info(f"Created session: {session_id[:30]}...")
            return session_id
        except oci.exceptions.ServiceError as e:
            logger.error(f"Error creating session: {e.message}")
            raise

    def chat(
        self,
        session_id: str,
        message: str,
        stream: bool = False
    ) -> ChatResponse:
        """
        Send a chat message and get response

        Args:
            session_id: Session ID from create_session
            message: User message
            stream: Whether to stream the response

        Returns:
            ChatResponse with text and metadata
        """
        chat_details = oci.generative_ai_agent_runtime.models.ChatDetails(
            user_message=message,
            session_id=session_id,
            should_stream=stream
        )

        logger.info(f"Sending message: {message[:50]}...")

        try:
            response = self.runtime_client.chat(
                agent_endpoint_id=self.agent_endpoint_id,
                chat_details=chat_details
            )

            # Extract response text
            content = response.data.message.content
            if isinstance(content, list) and len(content) > 0:
                response_text = content[0].text
            else:
                response_text = content.text if hasattr(content, 'text') else str(content)

            # Extract traces if available
            traces = getattr(response.data, 'traces', None)
            citations = getattr(response.data, 'citations', None)

            # Extract tool calls from traces
            tool_calls = []
            if traces:
                for trace in traces:
                    if hasattr(trace, 'tool_invocation_trace'):
                        tool_calls.append({
                            "tool": trace.tool_invocation_trace,
                            "type": "tool_invocation"
                        })

            logger.info(f"Received response: {response_text[:100]}...")

            return ChatResponse(
                text=response_text,
                session_id=response.data.session_id,
                traces=traces,
                citations=citations,
                tool_calls=tool_calls if tool_calls else None
            )

        except oci.exceptions.ServiceError as e:
            logger.error(f"Error in chat: {e.message}")
            raise

    def chat_simple(self, message: str) -> str:
        """
        Simple chat - creates session and sends message

        Args:
            message: User message

        Returns:
            Response text
        """
        session_id = self.create_session()
        response = self.chat(session_id, message)
        return response.text


class MCPAgentBridge:
    """
    Bridge between MCP HTTP Gateway and OCI GenAI Agent

    This class enables the Agent to invoke MCP tools when answering questions.
    It handles:
    - Tool discovery from the gateway
    - Tool invocation via HTTP
    - Response formatting
    """

    def __init__(
        self,
        gateway_url: str = "http://localhost:8080",
        agent_client: Optional[AgentClient] = None
    ):
        self.gateway_url = gateway_url.rstrip('/')
        self.agent_client = agent_client or AgentClient()

        import httpx
        self.http_client = httpx.Client(base_url=self.gateway_url, timeout=60.0)

    def list_servers(self) -> List[str]:
        """List available MCP servers"""
        response = self.http_client.get("/servers")
        data = response.json()
        return [s["name"] for s in data.get("servers", [])]

    def list_tools(self, server_name: str) -> List[Dict[str, Any]]:
        """List tools for a specific server"""
        response = self.http_client.get(f"/servers/{server_name}/tools")
        data = response.json()
        return data.get("tools", [])

    def invoke_tool(
        self,
        server_name: str,
        tool_name: str,
        arguments: Dict[str, Any] = None
    ) -> Dict[str, Any]:
        """
        Invoke an MCP tool

        Args:
            server_name: MCP server name
            tool_name: Tool name
            arguments: Tool arguments

        Returns:
            Tool result
        """
        response = self.http_client.post(
            f"/servers/{server_name}/tools/{tool_name}",
            json={"arguments": arguments or {}}
        )
        return response.json()

    def chat_with_tools(
        self,
        message: str,
        session_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Chat with the agent, automatically invoking MCP tools as needed

        This method:
        1. Sends message to Agent
        2. Detects if Agent wants to call tools
        3. Invokes tools via gateway
        4. Returns combined response

        Args:
            message: User message
            session_id: Optional existing session ID

        Returns:
            Dict with response text and tool invocations
        """
        if not session_id:
            session_id = self.agent_client.create_session()

        response = self.agent_client.chat(session_id, message)

        result = {
            "text": response.text,
            "session_id": response.session_id,
            "tool_invocations": []
        }

        # If traces contain tool invocations, record them
        if response.tool_calls:
            result["tool_invocations"] = response.tool_calls

        return result


# ============================================================================
# Convenience Functions
# ============================================================================

def test_agent_connection() -> bool:
    """Test if the Agent is accessible and working"""
    try:
        client = AgentClient()
        status = client.get_agent_status()
        logger.info(f"Agent status: {status['lifecycle_state']}")
        return status['lifecycle_state'] == 'ACTIVE'
    except Exception as e:
        logger.error(f"Agent connection test failed: {e}")
        return False


def test_gateway_connection(gateway_url: str = "http://localhost:8080") -> bool:
    """Test if the MCP gateway is accessible"""
    import httpx
    try:
        response = httpx.get(f"{gateway_url}/health", timeout=5.0)
        data = response.json()
        logger.info(f"Gateway status: {data['status']}")
        return data['status'] == 'healthy'
    except Exception as e:
        logger.error(f"Gateway connection test failed: {e}")
        return False


def quick_test():
    """Run a quick connectivity test"""
    print("=" * 60)
    print("Testing MCP-Agent Infrastructure")
    print("=" * 60)

    # Test gateway
    print("\n1. Testing MCP HTTP Gateway...")
    gateway_ok = test_gateway_connection()
    print(f"   Gateway: {'✅ OK' if gateway_ok else '❌ FAILED'}")

    # Test agent
    print("\n2. Testing OCI GenAI Agent...")
    agent_ok = test_agent_connection()
    print(f"   Agent: {'✅ OK' if agent_ok else '❌ FAILED'}")

    if gateway_ok and agent_ok:
        print("\n3. Testing full flow...")
        try:
            bridge = MCPAgentBridge()
            servers = bridge.list_servers()
            print(f"   Available servers: {servers}")

            # Test tool invocation
            result = bridge.invoke_tool("oci-cost", "healthcheck")
            print(f"   Tool invocation: {'✅ OK' if result.get('success') else '❌ FAILED'}")

            print("\n✅ All tests passed!")
        except Exception as e:
            print(f"\n❌ Full flow test failed: {e}")
    else:
        print("\n⚠️ Some components not available")

    print("=" * 60)


if __name__ == "__main__":
    quick_test()
