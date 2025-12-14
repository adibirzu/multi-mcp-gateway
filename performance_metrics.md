# MCP Server Performance Metrics

**Benchmark Date:** 2025-12-14T02:25:38.098275
**Total Duration:** 24.0 seconds

---

## Summary

| Metric | Value |
|--------|-------|
| Servers Benchmarked | 14 |
| Servers Loaded | 14 |
| Servers Failed | 0 |
| Total Tools | 235 |
| Avg Server Load Time | 911ms |
| Min Server Load Time | 609ms |
| Max Server Load Time | 1523ms |
| Avg Tool Response Time | 25ms |

---

## Server Load Times

| Server | Project | Status | Load Time (ms) | Tools Listing (ms) | Tool Count |
|--------|---------|--------|----------------|-------------------|------------|
| oci-agents | mcp-oci | OK | 609 | 4 | 18 |
| oci-inventory | mcp-oci | OK | 623 | 2 | 13 |
| oci-loganalytics | mcp-oci | OK | 633 | 1 | 2 |
| oci-blockstorage | mcp-oci | OK | 699 | 1 | 4 |
| oci-loadbalancer | mcp-oci | OK | 709 | 1 | 4 |
| finopsai | finopsai-mcp | OK | 761 | 2 | 12 |
| oci-compute | mcp-oci | OK | 817 | 61 | 9 |
| oci-unified | mcp-oci | OK | 848 | 3 | 37 |
| oci-db | mcp-oci | OK | 895 | 9 | 27 |
| oci-network | mcp-oci | OK | 1023 | 2 | 9 |
| oci-observability | mcp-oci | OK | 1116 | 3 | 29 |
| opsi | opsi | OK | 1219 | 2 | 39 |
| oci-security | mcp-oci | OK | 1278 | 2 | 8 |
| oci-cost | mcp-oci | OK | 1523 | 2 | 24 |

---

## Tool Response Times

| Server | Tool | Avg (ms) | Min (ms) | Max (ms) | Std Dev | Calls | Success | Category |
|--------|------|----------|----------|----------|---------|-------|---------|----------|
| finopsai | templates | 4 | 3 | 5 | 1 | 3 | 3/3 | Instant |
| oci-agents | healthcheck | 2 | 1 | 4 | 1 | 3 | 3/3 | Instant |
| oci-agents | doctor | 1 | 1 | 1 | 0 | 3 | 3/3 | Instant |
| oci-blockstorage | doctor | 1 | 1 | 2 | 0 | 3 | 3/3 | Instant |
| oci-blockstorage | healthcheck | 1 | 1 | 1 | 0 | 3 | 3/3 | Instant |
| oci-compute | list_instances | 273 | 37 | 640 | 322 | 3 | 3/3 | Fast |
| oci-compute | healthcheck | 5 | 3 | 7 | 2 | 3 | 3/3 | Instant |
| oci-compute | doctor | 5 | 4 | 5 | 1 | 3 | 3/3 | Instant |
| oci-cost | doctor | 183 | 2 | 545 | 314 | 3 | 3/3 | Fast |
| oci-cost | cost_by_compartment_daily | 4 | 3 | 6 | 1 | 3 | 3/3 | Instant |
| oci-cost | healthcheck | 2 | 2 | 2 | 0 | 3 | 3/3 | Instant |
| oci-db | list_db_systems | 161 | 42 | 398 | 205 | 3 | 3/3 | Fast |
| oci-db | healthcheck | 4 | 3 | 5 | 1 | 3 | 3/3 | Instant |
| oci-db | doctor | 4 | 2 | 4 | 1 | 3 | 3/3 | Instant |
| oci-inventory | doctor | 35 | 4 | 96 | 52 | 3 | 3/3 | Instant |
| oci-inventory | healthcheck | 2 | 1 | 2 | 0 | 3 | 3/3 | Instant |
| oci-loadbalancer | doctor | 1 | 1 | 1 | 0 | 3 | 3/3 | Instant |
| oci-loadbalancer | healthcheck | 1 | 1 | 1 | 0 | 3 | 3/3 | Instant |
| oci-loganalytics | doctor | 2 | 2 | 2 | 0 | 3 | 3/3 | Instant |
| oci-loganalytics | healthcheck | 2 | 2 | 2 | 0 | 3 | 3/3 | Instant |
| oci-network | list_vcns | 292 | 49 | 645 | 313 | 3 | 3/3 | Fast |
| oci-network | healthcheck | 4 | 2 | 6 | 2 | 3 | 3/3 | Instant |
| oci-network | doctor | 3 | 3 | 4 | 0 | 3 | 3/3 | Instant |
| oci-observability | doctor | 2 | 1 | 2 | 0 | 3 | 3/3 | Instant |
| oci-observability | healthcheck | 1 | 1 | 1 | 0 | 3 | 3/3 | Instant |
| oci-security | healthcheck | 1 | 1 | 2 | 0 | 3 | 3/3 | Instant |
| oci-security | doctor | 1 | 1 | 1 | 0 | 3 | 3/3 | Instant |
| oci-unified | healthcheck | 2 | 1 | 2 | 0 | 3 | 3/3 | Instant |
| oci-unified | doctor | 1 | 1 | 2 | 0 | 3 | 3/3 | Instant |
| opsi | ping | 2 | 2 | 2 | 0 | 3 | 3/3 | Instant |
| opsi | whoami | 2 | 2 | 2 | 0 | 3 | 3/3 | Instant |
| opsi | list_oci_profiles | 2 | 1 | 2 | 0 | 3 | 3/3 | Instant |

---

## OCI Backend Call Analysis

Tools are categorized by whether they make OCI API calls:

### Tier 1: Instant (No OCI Calls) - Target: <100ms

| Server | Tool | Avg (ms) | Status |
|--------|------|----------|--------|
| oci-loadbalancer | healthcheck | 1 | OK |
| oci-loadbalancer | doctor | 1 | OK |
| oci-blockstorage | healthcheck | 1 | OK |
| oci-agents | doctor | 1 | OK |
| oci-security | doctor | 1 | OK |
| oci-observability | healthcheck | 1 | OK |
| oci-security | healthcheck | 1 | OK |
| oci-blockstorage | doctor | 1 | OK |
| oci-unified | doctor | 1 | OK |
| oci-unified | healthcheck | 2 | OK |
| oci-inventory | healthcheck | 2 | OK |
| oci-observability | doctor | 2 | OK |
| opsi | list_oci_profiles | 2 | OK |
| oci-cost | healthcheck | 2 | OK |
| oci-loganalytics | healthcheck | 2 | OK |
| opsi | ping | 2 | OK |
| oci-loganalytics | doctor | 2 | OK |
| oci-agents | healthcheck | 2 | OK |
| oci-network | doctor | 3 | OK |
| oci-db | doctor | 4 | OK |
| oci-network | healthcheck | 4 | OK |
| oci-db | healthcheck | 4 | OK |
| finopsai | templates | 4 | OK |
| oci-compute | doctor | 5 | OK |
| oci-compute | healthcheck | 5 | OK |
| oci-inventory | doctor | 35 | OK |
| oci-cost | doctor | 183 | SLOW |

### Tier 2: Config/Cache Calls - Target: <1000ms

| Server | Tool | Avg (ms) | Status |
|--------|------|----------|--------|
| opsi | whoami | 2 | OK |

### Tier 3: OCI API Calls - Target: <5000ms

| Server | Tool | Avg (ms) | Status |
|--------|------|----------|--------|
| oci-cost | cost_by_compartment_daily | 4 | OK |
| oci-db | list_db_systems | 161 | OK |
| oci-compute | list_instances | 273 | OK |
| oci-network | list_vcns | 292 | OK |

---

## Performance Recommendations

All servers and tools are within acceptable performance thresholds.
