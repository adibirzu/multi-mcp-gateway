#!/usr/bin/env python
"""
Performance test to verify connection pooling optimization.

Expected behavior:
- First call: ~1000ms (server startup)
- Subsequent calls: ~5-50ms (connection reuse)
"""
import asyncio
import time
import httpx

GATEWAY_URL = "http://localhost:8080"

async def test_connection_pooling():
    """Test that connection pooling is working by measuring repeated calls."""

    async with httpx.AsyncClient(base_url=GATEWAY_URL, timeout=30.0) as client:
        print("=" * 60)
        print("CONNECTION POOLING PERFORMANCE TEST")
        print("=" * 60)

        # Test 1: First call to a server (should spawn process)
        print("\n1. Testing FIRST call to oci-agents/healthcheck...")
        start = time.time()
        response = await client.post(
            "/servers/oci-agents/tools/healthcheck",
            json={"arguments": {}}
        )
        first_call_time = (time.time() - start) * 1000
        print(f"   First call: {first_call_time:.0f}ms (includes server startup)")

        # Test 2: Repeated calls to the same server (should reuse connection)
        print("\n2. Testing SUBSEQUENT calls (should reuse connection)...")
        times = []
        for i in range(5):
            start = time.time()
            response = await client.post(
                "/servers/oci-agents/tools/healthcheck",
                json={"arguments": {}}
            )
            elapsed = (time.time() - start) * 1000
            times.append(elapsed)
            print(f"   Call {i+2}: {elapsed:.0f}ms")

        avg_subsequent = sum(times) / len(times)

        # Test 3: First call to a different server
        print("\n3. Testing FIRST call to different server (opsi/ping)...")
        start = time.time()
        response = await client.post(
            "/servers/opsi/tools/ping",
            json={"arguments": {}}
        )
        opsi_first = (time.time() - start) * 1000
        print(f"   First call: {opsi_first:.0f}ms (includes server startup)")

        # Test 4: Repeated calls to opsi
        print("\n4. Testing SUBSEQUENT calls to opsi...")
        opsi_times = []
        for i in range(3):
            start = time.time()
            response = await client.post(
                "/servers/opsi/tools/ping",
                json={"arguments": {}}
            )
            elapsed = (time.time() - start) * 1000
            opsi_times.append(elapsed)
            print(f"   Call {i+2}: {elapsed:.0f}ms")

        avg_opsi = sum(opsi_times) / len(opsi_times)

        # Summary
        print("\n" + "=" * 60)
        print("RESULTS SUMMARY")
        print("=" * 60)
        print(f"  First call (oci-agents):     {first_call_time:>6.0f}ms")
        print(f"  Avg subsequent (oci-agents): {avg_subsequent:>6.0f}ms")
        print(f"  First call (opsi):           {opsi_first:>6.0f}ms")
        print(f"  Avg subsequent (opsi):       {avg_opsi:>6.0f}ms")
        print()

        # Improvement calculation
        if first_call_time > avg_subsequent * 2:
            improvement = first_call_time / avg_subsequent
            print(f"  IMPROVEMENT: {improvement:.1f}x faster after first call!")
            print("  [OK] Connection pooling is WORKING!")
        else:
            print("  [WARNING] Connection pooling may not be working correctly")
            print(f"  First call should be significantly slower than subsequent calls")

        print("=" * 60)

if __name__ == "__main__":
    asyncio.run(test_connection_pooling())
