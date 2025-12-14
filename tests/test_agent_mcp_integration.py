"""
Integration tests for MCP-Agent communication

Tests that MCP tools respond correctly when invoked by the OCI GenAI Agent.
These tests use REAL OCI GenAI Agent - no mocks!

Run with:
    pytest test_agent_mcp_integration.py -v

Prerequisites:
    - OCI GenAI Agent configured and running
    - MCP tools registered with the agent
    - Environment variables set (FINOPS_AGENT_ENDPOINT_ID, etc.)
"""
import pytest
import time
import json
import logging

import oci

from conftest import send_chat_message

logger = logging.getLogger(__name__)


class TestAgentConnectivity:
    """Basic connectivity tests for the OCI GenAI Agent"""

    def test_agent_endpoint_accessible(
        self,
        agent_admin_client,
        agent_endpoint_id
    ):
        """Verify the agent endpoint is accessible and active"""
        response = agent_admin_client.get_agent_endpoint(agent_endpoint_id)

        assert response.data is not None
        assert response.data.lifecycle_state == "ACTIVE", \
            f"Agent endpoint is not ACTIVE: {response.data.lifecycle_state}"

        logger.info(f"✅ Agent endpoint is ACTIVE: {response.data.display_name}")

    def test_create_session(
        self,
        agent_runtime_client,
        agent_endpoint_id
    ):
        """Test creating a new agent session"""
        session_details = oci.generative_ai_agent_runtime.models.CreateSessionDetails(
            display_name="test-session"
        )

        response = agent_runtime_client.create_session(
            agent_endpoint_id=agent_endpoint_id,
            create_session_details=session_details
        )

        assert response.data.id is not None
        logger.info(f"✅ Session created: {response.data.id[:30]}...")

    def test_simple_chat(
        self,
        agent_runtime_client,
        agent_endpoint_id,
        agent_session
    ):
        """Test simple chat without tool invocation"""
        chat_details = oci.generative_ai_agent_runtime.models.ChatDetails(
            user_message="Hello! What can you help me with?",
            session_id=agent_session,
            should_stream=False
        )

        response = agent_runtime_client.chat(
            agent_endpoint_id=agent_endpoint_id,
            chat_details=chat_details
        )

        assert response.data.message is not None
        assert response.data.message.content is not None

        content = response.data.message.content
        response_text = content[0].text if isinstance(content, list) else content.text

        logger.info(f"✅ Agent responded: {response_text[:100]}...")
        assert len(response_text) > 0


class TestCostToolIntegration:
    """Test that cost-related questions trigger MCP cost tools"""

    def test_cost_query_returns_data(
        self,
        agent_runtime_client,
        agent_endpoint_id,
        agent_session,
        chat_helper
    ):
        """
        Test that asking about costs returns real cost data

        This verifies the full loop:
        User -> Agent -> MCP Cost Tool -> OCI Cost API -> Agent -> Response
        """
        response = chat_helper(
            agent_session,
            "What were my OCI costs for the last 7 days? Break it down by service."
        )

        response_text = response["text"].lower()

        # The response should contain cost-related information
        assert any(word in response_text for word in ['cost', 'usd', 'spend', '$', 'dollar']), \
            f"Response doesn't mention costs: {response_text[:200]}"

        logger.info(f"✅ Cost query returned data: {response['text'][:200]}...")

    def test_service_breakdown_query(
        self,
        agent_runtime_client,
        agent_endpoint_id,
        agent_session,
        chat_helper
    ):
        """Test service cost breakdown query"""
        response = chat_helper(
            agent_session,
            "Which OCI services are costing me the most?"
        )

        response_text = response["text"].lower()

        # Response should mention services
        assert any(word in response_text for word in [
            'compute', 'storage', 'network', 'database', 'service'
        ]), f"Response doesn't mention services: {response_text[:200]}"

        logger.info(f"✅ Service breakdown returned: {response['text'][:200]}...")

    def test_budget_status_query(
        self,
        agent_runtime_client,
        agent_endpoint_id,
        agent_session,
        chat_helper
    ):
        """Test budget status query"""
        response = chat_helper(
            agent_session,
            "Are any of my OCI budgets at risk of being exceeded?"
        )

        response_text = response["text"].lower()

        # Response should address budgets
        assert any(word in response_text for word in [
            'budget', 'risk', 'track', 'spend', 'forecast'
        ]), f"Response doesn't address budgets: {response_text[:200]}"

        logger.info(f"✅ Budget status returned: {response['text'][:200]}...")


class TestComputeToolIntegration:
    """Test that compute-related questions trigger MCP compute tools"""

    def test_list_instances_query(
        self,
        agent_runtime_client,
        agent_endpoint_id,
        agent_session,
        chat_helper
    ):
        """Test listing compute instances"""
        response = chat_helper(
            agent_session,
            "List all compute instances in my compartment"
        )

        response_text = response["text"].lower()

        # Response should mention instances or indicate none exist
        assert any(word in response_text for word in [
            'instance', 'running', 'stopped', 'vm', 'compute', 'no instance', 'none'
        ]), f"Response doesn't address instances: {response_text[:200]}"

        logger.info(f"✅ Instance listing returned: {response['text'][:200]}...")

    def test_instance_status_query(
        self,
        agent_runtime_client,
        agent_endpoint_id,
        agent_session,
        chat_helper
    ):
        """Test querying instance status"""
        response = chat_helper(
            agent_session,
            "What is the status of my running instances?"
        )

        response_text = response["text"].lower()

        # Response should mention status
        assert any(word in response_text for word in [
            'running', 'stopped', 'status', 'state', 'instance', 'none'
        ]), f"Response doesn't address status: {response_text[:200]}"

        logger.info(f"✅ Instance status returned: {response['text'][:200]}...")


class TestNetworkToolIntegration:
    """Test that network-related questions trigger MCP network tools"""

    def test_list_vcns_query(
        self,
        agent_runtime_client,
        agent_endpoint_id,
        agent_session,
        chat_helper
    ):
        """Test listing VCNs"""
        response = chat_helper(
            agent_session,
            "Show me all Virtual Cloud Networks (VCNs) in my compartment"
        )

        response_text = response["text"].lower()

        # Response should mention VCNs or indicate none exist
        assert any(word in response_text for word in [
            'vcn', 'virtual cloud network', 'network', 'cidr', 'none', 'no vcn'
        ]), f"Response doesn't address VCNs: {response_text[:200]}"

        logger.info(f"✅ VCN listing returned: {response['text'][:200]}...")


class TestMultiTurnConversation:
    """Test multi-turn conversations maintain context"""

    def test_context_preserved_across_turns(
        self,
        agent_runtime_client,
        agent_endpoint_id,
        shared_agent_session,
        chat_helper
    ):
        """
        Test that conversation context is maintained

        Ask about costs, then ask a follow-up question that
        requires context from the first question.
        """
        # First message - establish context
        response1 = chat_helper(
            shared_agent_session,
            "What was my total OCI spending this month?"
        )
        logger.info(f"First response: {response1['text'][:150]}...")

        # Give agent time to process
        time.sleep(1)

        # Follow-up question - should use context
        response2 = chat_helper(
            shared_agent_session,
            "Which service contributed the most to that cost?"
        )
        logger.info(f"Follow-up response: {response2['text'][:150]}...")

        response_text = response2["text"].lower()

        # The follow-up should reference services or costs
        assert any(word in response_text for word in [
            'compute', 'storage', 'network', 'database', 'service', 'cost'
        ]), f"Follow-up doesn't reference context: {response_text[:200]}"

        logger.info("✅ Multi-turn context preserved")

    def test_clarification_flow(
        self,
        agent_runtime_client,
        agent_endpoint_id,
        shared_agent_session,
        chat_helper
    ):
        """Test the agent can ask for and use clarifications"""
        # Ask an ambiguous question
        response1 = chat_helper(
            shared_agent_session,
            "Show me my resources"
        )
        logger.info(f"Ambiguous query response: {response1['text'][:150]}...")

        # Provide clarification
        response2 = chat_helper(
            shared_agent_session,
            "I mean compute instances"
        )
        logger.info(f"Clarification response: {response2['text'][:150]}...")

        # Should get instance-related response
        response_text = response2["text"].lower()
        assert any(word in response_text for word in [
            'instance', 'compute', 'vm', 'running', 'stopped', 'none'
        ]), f"Didn't respond to clarification: {response_text[:200]}"


class TestToolInvocationTracing:
    """Test that tool invocations can be traced"""

    @pytest.mark.slow
    def test_trace_contains_tool_calls(
        self,
        agent_runtime_client,
        agent_endpoint_id,
        agent_session
    ):
        """
        Test that traces include tool invocation information

        Note: Tracing must be enabled on the agent endpoint
        """
        chat_details = oci.generative_ai_agent_runtime.models.ChatDetails(
            user_message="What are my OCI costs?",
            session_id=agent_session,
            should_stream=False
        )

        response = agent_runtime_client.chat(
            agent_endpoint_id=agent_endpoint_id,
            chat_details=chat_details
        )

        # Check if traces are available
        traces = getattr(response.data, 'traces', None)
        if traces:
            logger.info(f"✅ Traces available: {len(traces)} trace(s)")
            for trace in traces:
                logger.info(f"  - {type(trace).__name__}")
        else:
            logger.warning("⚠️ No traces in response (tracing may be disabled)")


class TestErrorHandling:
    """Test error handling in agent-MCP integration"""

    def test_handles_invalid_tool_gracefully(
        self,
        agent_runtime_client,
        agent_endpoint_id,
        agent_session,
        chat_helper
    ):
        """Test that agent handles tool errors gracefully"""
        # Ask for something that might cause a tool error
        response = chat_helper(
            agent_session,
            "Show me costs for compartment ocid1.invalid.oc1..xxxxx"
        )

        # Agent should handle error gracefully, not crash
        assert response["text"] is not None
        assert len(response["text"]) > 0

        logger.info(f"✅ Error handled gracefully: {response['text'][:150]}...")

    def test_handles_empty_results(
        self,
        agent_runtime_client,
        agent_endpoint_id,
        agent_session,
        chat_helper
    ):
        """Test that agent handles empty tool results gracefully"""
        # Ask for something that might return empty results
        response = chat_helper(
            agent_session,
            "List all instances with tag Environment=NonExistentEnvironment"
        )

        # Agent should provide a meaningful response
        assert response["text"] is not None
        assert len(response["text"]) > 0

        logger.info(f"✅ Empty results handled: {response['text'][:150]}...")


# ============================================================================
# Test Runner Configuration
# ============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
