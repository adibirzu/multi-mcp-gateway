#!/usr/bin/env python
"""Quick test for all new infrastructure modules."""
import sys

print('Testing all new infrastructure modules...')
print('=' * 50)

# Test observability
print('\n1. Testing observability module...')
try:
    from observability import get_logger, metrics, tracer, health, trace_request, get_observability_report

    # Test logger
    logger = get_logger('test-server', server='oci-cost')
    print('   [OK] Logger created')

    # Test metrics
    metrics.increment('tool.calls', tags={'server': 'oci-cost', 'tool': 'healthcheck'})
    metrics.histogram('tool.duration_ms', 25.5, tags={'tool': 'healthcheck'})
    metrics.gauge('server.active', 14)
    print('   [OK] Metrics recorded')

    # Test tracing
    with trace_request('test_operation', server='oci-cost') as span:
        span.add_event('test_event', data='test')
    print('   [OK] Tracing working')

    # Test health
    health.register('oci-cost')
    health.update('oci-cost', 'healthy', latency_ms=5.0)
    overall = health.get_overall_health()
    print(f'   [OK] Health aggregation: {overall["status"]}')

    # Get full report
    report = get_observability_report()
    print(f'   [OK] Observability report generated with {len(report)} sections')

except Exception as e:
    print(f'   [FAIL] {e}')
    import traceback
    traceback.print_exc()
    sys.exit(1)

# Test agent_providers
print('\n2. Testing agent_providers module...')
try:
    from agent_providers import (
        ProviderFactory, ProviderConfig, ProviderType,
        MockAgentProvider, get_mock_provider
    )

    provider = get_mock_provider()
    print(f'   [OK] MockProvider created: {provider.provider_name}')

except Exception as e:
    print(f'   [FAIL] {e}')
    sys.exit(1)

# Test tool_discovery
print('\n3. Testing tool_discovery module...')
try:
    from tool_discovery import ToolDiscovery, ToolTier, ToolDefinition

    discovery = ToolDiscovery(gateway_url='http://localhost:8080')
    print(f'   [OK] ToolDiscovery created')

    # Test tier classification
    tier = discovery._classify_tier('healthcheck')
    print(f'   [OK] Tier classification: healthcheck -> {tier.value}')

except Exception as e:
    print(f'   [FAIL] {e}')
    sys.exit(1)

# Test resilience
print('\n4. Testing resilience module...')
try:
    from resilience import (
        CircuitBreaker, CircuitState, RateLimiter,
        Bulkhead, retry_with_backoff, get_resilient_invoker
    )

    breaker = CircuitBreaker('test-tool')
    print(f'   [OK] CircuitBreaker created: state={breaker.state.value}')

    limiter = RateLimiter(max_requests=100)
    print(f'   [OK] RateLimiter created: {limiter.max_requests}/s')

    invoker = get_resilient_invoker()
    print(f'   [OK] ResilientToolInvoker created')

except Exception as e:
    print(f'   [FAIL] {e}')
    sys.exit(1)

print('\n' + '=' * 50)
print('All module tests passed!')
print('=' * 50)
