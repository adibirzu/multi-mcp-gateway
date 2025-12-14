"""
Agent Provider Abstraction Layer

Provides a unified interface for integrating with different LLM providers
(OCI GenAI Agent, Anthropic Claude, OpenAI, etc.) while maintaining
consistent tool invocation and chat patterns.

This abstraction allows the MCP infrastructure to work with any LLM provider
that supports tool use, enabling multi-provider deployments and easy switching
between providers.

Usage:
    # OCI GenAI Agent
    provider = OCIAgentProvider(endpoint_id="ocid1...", region="us-phoenix-1")

    # Future: Anthropic Claude
    provider = AnthropicProvider(api_key="sk-...")

    # Use through AgenticPlatform
    platform = AgenticPlatform()
    platform.set_agent_provider(provider)
    response = await platform.agent_chat("What are my costs?")
"""
import asyncio
import logging
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional, Callable

logger = logging.getLogger(__name__)


class ProviderType(Enum):
    """Supported LLM provider types"""
    OCI_GENAI = "oci_genai"
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    LOCAL = "local"  # For testing with mock provider


@dataclass
class ToolCall:
    """Represents a tool call made by the LLM"""
    tool_name: str
    arguments: Dict[str, Any]
    result: Optional[Any] = None
    duration_ms: float = 0
    success: bool = True
    error: Optional[str] = None


@dataclass
class AgentResponse:
    """Unified response from any agent provider"""
    text: str
    session_id: Optional[str] = None
    tool_calls: List[ToolCall] = field(default_factory=list)
    provider: str = ""
    model: str = ""
    latency_ms: float = 0
    tokens_used: Optional[int] = None
    finish_reason: str = "complete"
    raw_response: Optional[Dict[str, Any]] = None

    @property
    def has_tool_calls(self) -> bool:
        return len(self.tool_calls) > 0


@dataclass
class ProviderConfig:
    """Configuration for an agent provider"""
    provider_type: ProviderType
    # Common settings
    timeout: float = 120.0
    max_retries: int = 3
    retry_delay: float = 1.0

    # OCI-specific
    oci_endpoint_id: Optional[str] = None
    oci_region: Optional[str] = None
    oci_profile: str = "DEFAULT"
    oci_agent_id: Optional[str] = None

    # Anthropic-specific
    anthropic_api_key: Optional[str] = None
    anthropic_model: str = "claude-sonnet-4-20250514"

    # OpenAI-specific
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4"

    @classmethod
    def from_env(cls, provider_type: ProviderType) -> "ProviderConfig":
        """Create config from environment variables"""
        config = cls(provider_type=provider_type)

        if provider_type == ProviderType.OCI_GENAI:
            config.oci_endpoint_id = os.getenv("FINOPS_AGENT_ENDPOINT_ID")
            config.oci_region = os.getenv("OCI_REGION", "us-phoenix-1")
            config.oci_profile = os.getenv("OCI_PROFILE", "DEFAULT")
            config.oci_agent_id = os.getenv("FINOPS_AGENT_ID")
        elif provider_type == ProviderType.ANTHROPIC:
            config.anthropic_api_key = os.getenv("ANTHROPIC_API_KEY")
            config.anthropic_model = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-20250514")
        elif provider_type == ProviderType.OPENAI:
            config.openai_api_key = os.getenv("OPENAI_API_KEY")
            config.openai_model = os.getenv("OPENAI_MODEL", "gpt-4")

        return config


class AgentProvider(ABC):
    """
    Abstract base class for LLM agent providers.

    Implement this interface to add support for new LLM providers.
    """

    def __init__(self, config: ProviderConfig):
        self.config = config
        self._tool_executor: Optional[Callable] = None
        self._available_tools: List[Dict[str, Any]] = []

    @property
    @abstractmethod
    def provider_type(self) -> ProviderType:
        """Return the provider type"""
        pass

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Human-readable provider name"""
        pass

    @abstractmethod
    async def initialize(self) -> None:
        """Initialize the provider (lazy loading of clients)"""
        pass

    @abstractmethod
    async def create_session(self, metadata: Optional[Dict[str, Any]] = None) -> str:
        """
        Create a new conversation session.

        Returns:
            Session ID for multi-turn conversations
        """
        pass

    @abstractmethod
    async def chat(
        self,
        message: str,
        session_id: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        system_prompt: Optional[str] = None,
    ) -> AgentResponse:
        """
        Send a message and get a response.

        Args:
            message: User message
            session_id: Optional session for context
            tools: Optional tool definitions to provide
            system_prompt: Optional system prompt override

        Returns:
            AgentResponse with text and any tool calls
        """
        pass

    @abstractmethod
    async def healthcheck(self) -> Dict[str, Any]:
        """Check provider health and connectivity"""
        pass

    def set_tool_executor(self, executor: Callable) -> None:
        """
        Set the function to call when the LLM wants to use a tool.

        Args:
            executor: async function(tool_name, arguments) -> result
        """
        self._tool_executor = executor

    def set_available_tools(self, tools: List[Dict[str, Any]]) -> None:
        """Set the list of available tools for this provider"""
        self._available_tools = tools

    async def execute_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Any:
        """Execute a tool using the registered executor"""
        if self._tool_executor is None:
            raise RuntimeError("No tool executor registered")
        return await self._tool_executor(tool_name, arguments)


class OCIAgentProvider(AgentProvider):
    """
    OCI Generative AI Agent provider implementation.

    Uses OCI's GenAI Agent Runtime for chat and tool orchestration.
    """

    def __init__(self, config: ProviderConfig):
        super().__init__(config)
        self._runtime_client = None
        self._admin_client = None
        self._initialized = False

    @property
    def provider_type(self) -> ProviderType:
        return ProviderType.OCI_GENAI

    @property
    def provider_name(self) -> str:
        return "OCI GenAI Agent"

    async def initialize(self) -> None:
        """Initialize OCI clients"""
        if self._initialized:
            return

        try:
            import oci
            from oci.generative_ai_agent_runtime import GenerativeAiAgentRuntimeClient
            from oci.generative_ai_agent import GenerativeAiAgentClient

            oci_config = oci.config.from_file(profile_name=self.config.oci_profile)
            signer = oci.signer.Signer(
                tenancy=oci_config["tenancy"],
                user=oci_config["user"],
                fingerprint=oci_config["fingerprint"],
                private_key_file_location=oci_config["key_file"],
                pass_phrase=oci_config.get("pass_phrase"),
            )

            self._runtime_client = GenerativeAiAgentRuntimeClient(
                config=oci_config, signer=signer
            )
            self._runtime_client.base_client.set_region(self.config.oci_region)
            self._runtime_client.base_client.timeout = (10, self.config.timeout)

            self._admin_client = GenerativeAiAgentClient(
                config=oci_config, signer=signer
            )
            self._admin_client.base_client.set_region(self.config.oci_region)

            self._initialized = True
            logger.info(f"OCI Agent provider initialized for region {self.config.oci_region}")

        except ImportError:
            raise RuntimeError("OCI SDK not installed. Run: pip install oci")
        except Exception as e:
            raise RuntimeError(f"Failed to initialize OCI client: {e}")

    async def create_session(self, metadata: Optional[Dict[str, Any]] = None) -> str:
        """Create a new OCI Agent session"""
        await self.initialize()

        from oci.generative_ai_agent_runtime.models import CreateSessionDetails

        display_name = f"mcp-session-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        if metadata and "name" in metadata:
            display_name = metadata["name"]

        details = CreateSessionDetails(
            display_name=display_name,
            description="MCP Integration Session"
        )

        response = self._runtime_client.create_session(
            agent_endpoint_id=self.config.oci_endpoint_id,
            create_session_details=details
        )

        return response.data.id

    async def chat(
        self,
        message: str,
        session_id: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        system_prompt: Optional[str] = None,
    ) -> AgentResponse:
        """Send a chat message to OCI Agent"""
        await self.initialize()

        start_time = time.time()

        # Create session if not provided
        if session_id is None:
            session_id = await self.create_session()

        from oci.generative_ai_agent_runtime.models import ChatDetails

        chat_details = ChatDetails(
            user_message=message,
            should_stream=False
        )

        response = self._runtime_client.chat(
            agent_endpoint_id=self.config.oci_endpoint_id,
            session_id=session_id,
            chat_details=chat_details
        )

        latency_ms = (time.time() - start_time) * 1000

        # Extract response text
        text = ""
        if response.data.message and response.data.message.content:
            content = response.data.message.content
            if hasattr(content, 'text'):
                text = content.text
            elif isinstance(content, str):
                text = content

        # Extract tool calls from traces
        tool_calls = []
        if response.data.trace:
            traces = response.data.trace
            for trace in (traces if isinstance(traces, list) else [traces]):
                if hasattr(trace, 'tool_invocation_trace'):
                    for invocation in (trace.tool_invocation_trace or []):
                        tool_calls.append(ToolCall(
                            tool_name=invocation.tool_name if hasattr(invocation, 'tool_name') else "unknown",
                            arguments=invocation.input if hasattr(invocation, 'input') else {},
                            result=invocation.output if hasattr(invocation, 'output') else None,
                            success=True
                        ))

        return AgentResponse(
            text=text,
            session_id=session_id,
            tool_calls=tool_calls,
            provider=self.provider_name,
            model="oci-genai-agent",
            latency_ms=latency_ms,
            raw_response={"response_id": response.request_id}
        )

    async def healthcheck(self) -> Dict[str, Any]:
        """Check OCI Agent health"""
        try:
            await self.initialize()

            # Try to get agent endpoint details
            response = self._admin_client.get_agent_endpoint(
                agent_endpoint_id=self.config.oci_endpoint_id
            )

            return {
                "status": "healthy",
                "provider": self.provider_name,
                "endpoint_id": self.config.oci_endpoint_id,
                "region": self.config.oci_region,
                "lifecycle_state": response.data.lifecycle_state
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "provider": self.provider_name,
                "error": str(e)
            }


class MockAgentProvider(AgentProvider):
    """
    Mock provider for testing without real LLM calls.

    Useful for:
    - Unit tests
    - Local development without API keys
    - Simulating specific response patterns
    """

    def __init__(self, config: ProviderConfig):
        super().__init__(config)
        self._sessions: Dict[str, List[Dict[str, str]]] = {}
        self._response_handlers: Dict[str, Callable] = {}
        self._default_response = "This is a mock response from the test agent."

    @property
    def provider_type(self) -> ProviderType:
        return ProviderType.LOCAL

    @property
    def provider_name(self) -> str:
        return "Mock Agent (Testing)"

    async def initialize(self) -> None:
        """No initialization needed for mock"""
        pass

    async def create_session(self, metadata: Optional[Dict[str, Any]] = None) -> str:
        """Create a mock session"""
        session_id = f"mock-session-{len(self._sessions)}"
        self._sessions[session_id] = []
        return session_id

    async def chat(
        self,
        message: str,
        session_id: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        system_prompt: Optional[str] = None,
    ) -> AgentResponse:
        """Return a mock response, optionally with simulated tool calls"""
        start_time = time.time()

        if session_id is None:
            session_id = await self.create_session()

        # Store message in session history
        if session_id in self._sessions:
            self._sessions[session_id].append({"role": "user", "content": message})

        # Check for custom response handler
        response_text = self._default_response
        tool_calls = []

        for pattern, handler in self._response_handlers.items():
            if pattern.lower() in message.lower():
                result = handler(message, tools)
                if isinstance(result, tuple):
                    response_text, tool_calls = result
                else:
                    response_text = result
                break

        # Simulate tool usage if tools provided and message seems to need them
        if tools and not tool_calls:
            for tool in tools[:1]:  # Use first matching tool
                if tool.get("name", "").lower() in message.lower():
                    tool_calls.append(ToolCall(
                        tool_name=tool["name"],
                        arguments={},
                        result={"mock": True, "data": "simulated tool result"},
                        success=True
                    ))
                    response_text = f"I used the {tool['name']} tool. {response_text}"
                    break

        latency_ms = (time.time() - start_time) * 1000 + 50  # Add simulated latency

        return AgentResponse(
            text=response_text,
            session_id=session_id,
            tool_calls=tool_calls,
            provider=self.provider_name,
            model="mock-1.0",
            latency_ms=latency_ms,
        )

    async def healthcheck(self) -> Dict[str, Any]:
        """Mock is always healthy"""
        return {
            "status": "healthy",
            "provider": self.provider_name,
            "sessions_active": len(self._sessions)
        }

    def set_response_handler(self, pattern: str, handler: Callable) -> None:
        """
        Set a custom response handler for messages matching a pattern.

        Args:
            pattern: String pattern to match in messages
            handler: Function(message, tools) -> response_text or (response_text, tool_calls)
        """
        self._response_handlers[pattern] = handler

    def set_default_response(self, response: str) -> None:
        """Set the default response for unmatched messages"""
        self._default_response = response


class ProviderFactory:
    """Factory for creating agent providers"""

    _providers: Dict[ProviderType, type] = {
        ProviderType.OCI_GENAI: OCIAgentProvider,
        ProviderType.LOCAL: MockAgentProvider,
    }

    @classmethod
    def register_provider(cls, provider_type: ProviderType, provider_class: type) -> None:
        """Register a new provider type"""
        cls._providers[provider_type] = provider_class

    @classmethod
    def create(cls, config: ProviderConfig) -> AgentProvider:
        """Create a provider instance from config"""
        provider_class = cls._providers.get(config.provider_type)
        if provider_class is None:
            raise ValueError(f"Unknown provider type: {config.provider_type}")
        return provider_class(config)

    @classmethod
    def create_from_env(cls, provider_type: ProviderType) -> AgentProvider:
        """Create a provider with configuration from environment variables"""
        config = ProviderConfig.from_env(provider_type)
        return cls.create(config)

    @classmethod
    def available_providers(cls) -> List[ProviderType]:
        """List available provider types"""
        return list(cls._providers.keys())


# Convenience functions
def get_oci_provider(
    endpoint_id: Optional[str] = None,
    region: Optional[str] = None,
    profile: str = "DEFAULT"
) -> OCIAgentProvider:
    """Quick helper to get an OCI provider"""
    config = ProviderConfig(
        provider_type=ProviderType.OCI_GENAI,
        oci_endpoint_id=endpoint_id or os.getenv("FINOPS_AGENT_ENDPOINT_ID"),
        oci_region=region or os.getenv("OCI_REGION", "us-phoenix-1"),
        oci_profile=profile
    )
    return OCIAgentProvider(config)


def get_mock_provider() -> MockAgentProvider:
    """Quick helper to get a mock provider for testing"""
    config = ProviderConfig(provider_type=ProviderType.LOCAL)
    return MockAgentProvider(config)
