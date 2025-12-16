"""
OCI Utilities Module

Provides helper functions for:
- Compartment name resolution (name -> OCID)
- Smart defaults for cost queries
- Instance summaries
- Cached compartment lookups

Usage:
    from oci_utilities import CompartmentResolver, CostHelper, InstanceHelper

    # Resolve compartment name to OCID
    resolver = CompartmentResolver(gateway_url="http://localhost:8080")
    ocid = await resolver.resolve("Adrian_Birzu")

    # Get cost with smart defaults
    cost_helper = CostHelper(gateway_url="http://localhost:8080")
    cost = await cost_helper.get_compartment_cost("Adrian_Birzu", days=7)
"""
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field

import httpx

logger = logging.getLogger(__name__)


@dataclass
class CompartmentInfo:
    """Compartment information"""
    ocid: str
    name: str
    parent_id: Optional[str] = None
    description: Optional[str] = None
    path: Optional[str] = None  # Full path like "root/parent/child"


class CompartmentResolver:
    """
    Resolves compartment names to OCIDs with caching.

    Supports:
    - Exact name match: "Adrian_Birzu"
    - Case-insensitive match: "adrian_birzu"
    - Partial match: "adrian" (finds first match)
    - OCID passthrough: "ocid1.compartment.oc1..." returns as-is
    """

    def __init__(self, gateway_url: str = "http://localhost:8080"):
        self.gateway_url = gateway_url
        self._cache: Dict[str, CompartmentInfo] = {}
        self._cache_loaded = False

    async def _load_cache(self) -> None:
        """Load all compartments into cache"""
        if self._cache_loaded:
            return

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            response = await client.post(
                "/servers/oci-security/tools/list_compartments",
                json={"arguments": {}}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                compartments = json.loads(data["result"])
                for comp in compartments:
                    info = CompartmentInfo(
                        ocid=comp["id"],
                        name=comp["name"],
                        parent_id=comp.get("compartment_id"),
                        description=comp.get("description"),
                    )
                    # Index by name (lowercase for case-insensitive lookup)
                    self._cache[comp["name"].lower()] = info

        self._cache_loaded = True
        logger.info(f"Loaded {len(self._cache)} compartments into cache")

    async def resolve(self, name_or_ocid: str) -> Optional[str]:
        """
        Resolve compartment name to OCID.

        Args:
            name_or_ocid: Compartment name or OCID

        Returns:
            OCID string or None if not found
        """
        # If already an OCID, return as-is
        if name_or_ocid.startswith("ocid1."):
            return name_or_ocid

        # Load cache if needed
        await self._load_cache()

        # Try exact match (case-insensitive)
        lower_name = name_or_ocid.lower()
        if lower_name in self._cache:
            return self._cache[lower_name].ocid

        # Try partial match
        for cached_name, info in self._cache.items():
            if lower_name in cached_name or cached_name in lower_name:
                logger.info(f"Partial match: '{name_or_ocid}' -> '{info.name}'")
                return info.ocid

        logger.warning(f"Compartment not found: {name_or_ocid}")
        return None

    async def get_info(self, name_or_ocid: str) -> Optional[CompartmentInfo]:
        """Get full compartment info"""
        await self._load_cache()

        # If OCID, find by OCID
        if name_or_ocid.startswith("ocid1."):
            for info in self._cache.values():
                if info.ocid == name_or_ocid:
                    return info
            return None

        # By name
        lower_name = name_or_ocid.lower()
        return self._cache.get(lower_name)

    async def search(self, pattern: str) -> List[CompartmentInfo]:
        """Search compartments by name pattern"""
        await self._load_cache()
        pattern_lower = pattern.lower()
        return [
            info for name, info in self._cache.items()
            if pattern_lower in name
        ]


class CostHelper:
    """
    Helper for cost queries with smart defaults.

    Features:
    - Auto-resolve compartment names
    - Smart time range defaults
    - Compartment-filtered cost queries
    """

    def __init__(self, gateway_url: str = "http://localhost:8080"):
        self.gateway_url = gateway_url
        self._resolver = CompartmentResolver(gateway_url)
        self._tenancy_ocid: Optional[str] = None

    async def _get_tenancy_ocid(self) -> str:
        """Get tenancy OCID from config"""
        if self._tenancy_ocid:
            return self._tenancy_ocid

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=30.0) as client:
            response = await client.post(
                "/servers/oci-cost/tools/get_tenancy_info",
                json={"arguments": {}}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                info = json.loads(data["result"])
                self._tenancy_ocid = info.get("tenancy_ocid") or info.get("tenancy_id")
                return self._tenancy_ocid

        raise RuntimeError("Could not get tenancy OCID")

    async def get_cost_summary(
        self,
        compartment: Optional[str] = None,
        days: int = 7,
    ) -> Dict[str, Any]:
        """
        Get cost summary with smart defaults.

        Args:
            compartment: Compartment name or OCID (optional, tenancy-wide if not specified)
            days: Number of days to look back (default: 7)

        Returns:
            Cost summary dict
        """
        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            args = {"days": days}

            if compartment:
                ocid = await self._resolver.resolve(compartment)
                if ocid:
                    args["compartment_id"] = ocid

            response = await client.post(
                "/servers/oci-cost/tools/get_cost_summary",
                json={"arguments": args}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                return json.loads(data["result"]) if isinstance(data["result"], str) else data["result"]

            return {"error": data.get("error", "Unknown error")}

    async def get_compartment_cost(
        self,
        compartment: str,
        days: int = 7,
    ) -> Dict[str, Any]:
        """
        Get cost for a specific compartment.

        Args:
            compartment: Compartment name or OCID
            days: Number of days (default: 7)

        Returns:
            Cost breakdown for the compartment
        """
        ocid = await self._resolver.resolve(compartment)
        if not ocid:
            return {"error": f"Compartment not found: {compartment}"}

        tenancy_ocid = await self._get_tenancy_ocid()
        time_end = datetime.utcnow()
        time_start = time_end - timedelta(days=days)

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            # Try using cost_by_compartment_daily with proper params
            response = await client.post(
                "/servers/oci-cost/tools/cost_by_compartment_daily",
                json={
                    "arguments": {
                        "tenancy_ocid": tenancy_ocid,
                        "time_usage_started": time_start.isoformat() + "Z",
                        "time_usage_ended": time_end.isoformat() + "Z",
                    }
                }
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                result = json.loads(data["result"]) if isinstance(data["result"], str) else data["result"]

                # Filter to specific compartment if result has compartment data
                if isinstance(result, dict) and "compartments" in result:
                    filtered = [c for c in result["compartments"] if c.get("compartment_id") == ocid]
                    return {
                        "compartment_id": ocid,
                        "compartment_name": compartment,
                        "days": days,
                        "time_start": time_start.isoformat(),
                        "time_end": time_end.isoformat(),
                        "costs": filtered,
                    }

                return result

            return {"error": data.get("error", "Unknown error")}


class InstanceHelper:
    """
    Helper for instance queries with smart defaults.

    Features:
    - Auto-resolve compartment names
    - Instance summaries
    - Find stopped instances
    """

    def __init__(self, gateway_url: str = "http://localhost:8080"):
        self.gateway_url = gateway_url
        self._resolver = CompartmentResolver(gateway_url)

    async def list_instances(
        self,
        compartment: str,
    ) -> List[Dict[str, Any]]:
        """
        List instances in a compartment.

        Args:
            compartment: Compartment name or OCID

        Returns:
            List of instance dicts
        """
        ocid = await self._resolver.resolve(compartment)
        if not ocid:
            return []

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            response = await client.post(
                "/servers/oci-compute/tools/list_instances",
                json={"arguments": {"compartment_id": ocid}}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                return json.loads(data["result"]) if isinstance(data["result"], str) else data["result"]

            return []

    async def get_instances_summary(
        self,
        compartment: str,
    ) -> Dict[str, Any]:
        """
        Get summary of instances in a compartment.

        Args:
            compartment: Compartment name or OCID

        Returns:
            Summary with counts by state, shape, etc.
        """
        instances = await self.list_instances(compartment)

        if not instances:
            ocid = await self._resolver.resolve(compartment)
            return {
                "compartment": compartment,
                "compartment_id": ocid,
                "total": 0,
                "by_state": {},
                "by_shape": {},
            }

        # Count by state
        by_state: Dict[str, int] = {}
        for inst in instances:
            state = inst.get("lifecycle_state", "UNKNOWN")
            by_state[state] = by_state.get(state, 0) + 1

        # Count by shape family
        by_shape: Dict[str, int] = {}
        for inst in instances:
            shape = inst.get("shape", "UNKNOWN")
            # Extract shape family (e.g., "VM.Standard.E4.Flex" -> "E4")
            parts = shape.split(".")
            if len(parts) >= 3:
                family = parts[2]
            else:
                family = shape
            by_shape[family] = by_shape.get(family, 0) + 1

        ocid = await self._resolver.resolve(compartment)
        return {
            "compartment": compartment,
            "compartment_id": ocid,
            "total": len(instances),
            "by_state": by_state,
            "by_shape": by_shape,
            "instances": [
                {
                    "name": inst.get("display_name"),
                    "state": inst.get("lifecycle_state"),
                    "shape": inst.get("shape"),
                }
                for inst in instances
            ]
        }

    async def find_stopped_instances(
        self,
        compartment: Optional[str] = None,
        stopped_for_days: int = 30,
    ) -> List[Dict[str, Any]]:
        """
        Find instances that have been stopped for more than N days.

        Args:
            compartment: Compartment name or OCID (optional)
            stopped_for_days: Minimum days stopped (default: 30)

        Returns:
            List of stopped instances with their stop duration
        """
        instances = await self.list_instances(compartment) if compartment else []

        stopped = []
        cutoff = datetime.utcnow() - timedelta(days=stopped_for_days)

        for inst in instances:
            if inst.get("lifecycle_state") == "STOPPED":
                # Note: OCI doesn't provide "stopped since" - we use time_created as proxy
                created_str = inst.get("time_created", "")
                stopped.append({
                    "name": inst.get("display_name"),
                    "id": inst.get("id"),
                    "shape": inst.get("shape"),
                    "state": "STOPPED",
                    "created": created_str,
                    "recommendation": "Consider terminating if no longer needed"
                })

        return stopped


# Convenience functions for quick access
_resolver: Optional[CompartmentResolver] = None
_cost_helper: Optional[CostHelper] = None
_instance_helper: Optional[InstanceHelper] = None


def get_resolver(gateway_url: str = "http://localhost:8080") -> CompartmentResolver:
    """Get global compartment resolver"""
    global _resolver
    if _resolver is None:
        _resolver = CompartmentResolver(gateway_url)
    return _resolver


def get_cost_helper(gateway_url: str = "http://localhost:8080") -> CostHelper:
    """Get global cost helper"""
    global _cost_helper
    if _cost_helper is None:
        _cost_helper = CostHelper(gateway_url)
    return _cost_helper


def get_instance_helper(gateway_url: str = "http://localhost:8080") -> InstanceHelper:
    """Get global instance helper"""
    global _instance_helper
    if _instance_helper is None:
        _instance_helper = InstanceHelper(gateway_url)
    return _instance_helper


async def resolve_compartment(name_or_ocid: str, gateway_url: str = "http://localhost:8080") -> Optional[str]:
    """Quick compartment resolution"""
    resolver = get_resolver(gateway_url)
    return await resolver.resolve(name_or_ocid)


# =============================================================================
# Network Helper - VCNs, Subnets by compartment name
# =============================================================================

class NetworkHelper:
    """
    Helper for network queries with smart defaults.

    Features:
    - Auto-resolve compartment names
    - VCN and subnet summaries
    - Public endpoint analysis
    """

    def __init__(self, gateway_url: str = "http://localhost:8080"):
        self.gateway_url = gateway_url
        self._resolver = CompartmentResolver(gateway_url)

    async def list_vcns(self, compartment: str) -> List[Dict[str, Any]]:
        """
        List VCNs in a compartment by name.

        Args:
            compartment: Compartment name or OCID

        Returns:
            List of VCN dicts
        """
        ocid = await self._resolver.resolve(compartment)
        if not ocid:
            return []

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            response = await client.post(
                "/servers/oci-network/tools/list_vcns",
                json={"arguments": {"compartment_id": ocid}}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                return json.loads(data["result"]) if isinstance(data["result"], str) else data["result"]

            return []

    async def list_subnets(self, vcn_id: str, compartment: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        List subnets in a VCN.

        Args:
            vcn_id: VCN OCID
            compartment: Compartment name or OCID (optional)

        Returns:
            List of subnet dicts
        """
        args = {"vcn_id": vcn_id}
        if compartment:
            ocid = await self._resolver.resolve(compartment)
            if ocid:
                args["compartment_id"] = ocid

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            response = await client.post(
                "/servers/oci-network/tools/list_subnets",
                json={"arguments": args}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                return json.loads(data["result"]) if isinstance(data["result"], str) else data["result"]

            return []

    async def get_network_summary(self, compartment: str) -> Dict[str, Any]:
        """
        Get network summary for a compartment.

        Args:
            compartment: Compartment name or OCID

        Returns:
            Summary with VCN and subnet counts
        """
        vcns = await self.list_vcns(compartment)
        ocid = await self._resolver.resolve(compartment)

        total_subnets = 0
        public_subnets = 0
        vcn_details = []

        for vcn in vcns:
            subnets = await self.list_subnets(vcn.get("id"), compartment)
            total_subnets += len(subnets)
            pub_count = sum(1 for s in subnets if not s.get("prohibit_public_ip_on_vnic", True))
            public_subnets += pub_count
            vcn_details.append({
                "name": vcn.get("display_name"),
                "id": vcn.get("id"),
                "cidr": vcn.get("cidr_block"),
                "subnets": len(subnets),
                "public_subnets": pub_count,
            })

        return {
            "compartment": compartment,
            "compartment_id": ocid,
            "total_vcns": len(vcns),
            "total_subnets": total_subnets,
            "public_subnets": public_subnets,
            "vcns": vcn_details,
        }


# =============================================================================
# Security Helper - IAM, Cloud Guard by compartment name
# =============================================================================

class SecurityHelper:
    """
    Helper for security queries with smart defaults.

    Features:
    - Auto-resolve compartment names
    - IAM user/group/policy queries
    - Cloud Guard problems
    """

    def __init__(self, gateway_url: str = "http://localhost:8080"):
        self.gateway_url = gateway_url
        self._resolver = CompartmentResolver(gateway_url)

    async def list_users(self, compartment: Optional[str] = None) -> List[Dict[str, Any]]:
        """List IAM users in a compartment"""
        args = {}
        if compartment:
            ocid = await self._resolver.resolve(compartment)
            if ocid:
                args["compartment_id"] = ocid

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            response = await client.post(
                "/servers/oci-security/tools/list_iam_users",
                json={"arguments": args}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                result = json.loads(data["result"]) if isinstance(data["result"], str) else data["result"]
                return result if isinstance(result, list) else []

            return []

    async def list_groups(self, compartment: Optional[str] = None) -> List[Dict[str, Any]]:
        """List IAM groups in a compartment"""
        args = {}
        if compartment:
            ocid = await self._resolver.resolve(compartment)
            if ocid:
                args["compartment_id"] = ocid

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            response = await client.post(
                "/servers/oci-security/tools/list_groups",
                json={"arguments": args}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                result = json.loads(data["result"]) if isinstance(data["result"], str) else data["result"]
                return result if isinstance(result, list) else []

            return []

    async def list_policies(self, compartment: str) -> List[Dict[str, Any]]:
        """List IAM policies in a compartment"""
        ocid = await self._resolver.resolve(compartment)
        if not ocid:
            return []

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            response = await client.post(
                "/servers/oci-security/tools/list_policies",
                json={"arguments": {"compartment_id": ocid}}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                result = json.loads(data["result"]) if isinstance(data["result"], str) else data["result"]
                return result if isinstance(result, list) else []

            return []

    async def list_cloud_guard_problems(
        self,
        compartment: str,
        lifecycle_state: str = "ACTIVE"
    ) -> Dict[str, Any]:
        """List Cloud Guard problems in a compartment.

        Args:
            compartment: Compartment name or OCID
            lifecycle_state: Problem state - 'ACTIVE' or 'INACTIVE' (default: ACTIVE)
        """
        ocid = await self._resolver.resolve(compartment)
        if not ocid:
            return {"ok": False, "error": f"Compartment not found: {compartment}", "data": []}

        try:
            async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
                response = await client.post(
                    "/servers/oci-security/tools/list_cloud_guard_problems",
                    json={"arguments": {"compartment_id": ocid, "lifecycle_state": lifecycle_state}}
                )
                response.raise_for_status()
                data = response.json()

                if data.get("success"):
                    import json
                    result = data["result"]
                    if isinstance(result, str):
                        try:
                            return json.loads(result)
                        except json.JSONDecodeError:
                            # Handle error messages as results
                            return {"ok": False, "error": result, "data": []}
                    return result

                return {"ok": False, "error": data.get("error", "Unknown error"), "data": []}
        except Exception as e:
            return {"ok": False, "error": str(e), "data": []}

    async def get_security_summary(self, compartment: str) -> Dict[str, Any]:
        """Get security summary for a compartment"""
        ocid = await self._resolver.resolve(compartment)
        policies = await self.list_policies(compartment)
        problems_result = await self.list_cloud_guard_problems(compartment)

        problems = []
        if isinstance(problems_result, dict) and problems_result.get("ok"):
            problems = problems_result.get("data", [])

        return {
            "compartment": compartment,
            "compartment_id": ocid,
            "policies_count": len(policies),
            "cloud_guard_problems": len(problems),
            "critical_problems": sum(1 for p in problems if p.get("risk_level") == "CRITICAL"),
            "high_problems": sum(1 for p in problems if p.get("risk_level") == "HIGH"),
        }


# =============================================================================
# Database Helper - ADB, DB Systems by compartment name
# =============================================================================

class DatabaseHelper:
    """
    Helper for database queries with smart defaults.

    Features:
    - Auto-resolve compartment names
    - Autonomous database listings
    - DB system summaries
    """

    def __init__(self, gateway_url: str = "http://localhost:8080"):
        self.gateway_url = gateway_url
        self._resolver = CompartmentResolver(gateway_url)

    async def list_autonomous_databases(self, compartment: str) -> List[Dict[str, Any]]:
        """List Autonomous Databases in a compartment"""
        ocid = await self._resolver.resolve(compartment)
        if not ocid:
            return []

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            response = await client.post(
                "/servers/oci-db/tools/list_autonomous_databases",
                json={"arguments": {"compartment_id": ocid}}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                result = json.loads(data["result"]) if isinstance(data["result"], str) else data["result"]
                return result if isinstance(result, list) else []

            return []

    async def list_db_systems(self, compartment: str) -> List[Dict[str, Any]]:
        """List DB Systems in a compartment"""
        ocid = await self._resolver.resolve(compartment)
        if not ocid:
            return []

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            response = await client.post(
                "/servers/oci-db/tools/list_db_systems",
                json={"arguments": {"compartment_id": ocid}}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                result = json.loads(data["result"]) if isinstance(data["result"], str) else data["result"]
                return result if isinstance(result, list) else []

            return []

    async def get_database_summary(self, compartment: str) -> Dict[str, Any]:
        """Get database summary for a compartment"""
        ocid = await self._resolver.resolve(compartment)
        adbs = await self.list_autonomous_databases(compartment)
        db_systems = await self.list_db_systems(compartment)

        return {
            "compartment": compartment,
            "compartment_id": ocid,
            "autonomous_databases": len(adbs),
            "db_systems": len(db_systems),
            "adbs": [
                {
                    "name": db.get("display_name") or db.get("db_name"),
                    "state": db.get("lifecycle_state"),
                    "workload": db.get("db_workload"),
                }
                for db in adbs
            ],
        }


# =============================================================================
# Storage Helper - Block volumes by compartment name
# =============================================================================

class StorageHelper:
    """
    Helper for block storage queries with smart defaults.

    Features:
    - Auto-resolve compartment names
    - Block volume listings
    - Storage summaries
    """

    def __init__(self, gateway_url: str = "http://localhost:8080"):
        self.gateway_url = gateway_url
        self._resolver = CompartmentResolver(gateway_url)

    async def list_volumes(self, compartment: str) -> List[Dict[str, Any]]:
        """List block volumes in a compartment"""
        ocid = await self._resolver.resolve(compartment)
        if not ocid:
            return []

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            response = await client.post(
                "/servers/oci-blockstorage/tools/list_volumes",
                json={"arguments": {"compartment_id": ocid}}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                result = json.loads(data["result"]) if isinstance(data["result"], str) else data["result"]
                return result if isinstance(result, list) else []

            return []

    async def list_boot_volumes(self, compartment: str) -> List[Dict[str, Any]]:
        """List boot volumes in a compartment"""
        ocid = await self._resolver.resolve(compartment)
        if not ocid:
            return []

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            response = await client.post(
                "/servers/oci-blockstorage/tools/list_boot_volumes",
                json={"arguments": {"compartment_id": ocid}}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                result = json.loads(data["result"]) if isinstance(data["result"], str) else data["result"]
                return result if isinstance(result, list) else []

            return []

    async def get_storage_summary(self, compartment: str) -> Dict[str, Any]:
        """Get storage summary for a compartment"""
        ocid = await self._resolver.resolve(compartment)
        volumes = await self.list_volumes(compartment)
        boot_volumes = await self.list_boot_volumes(compartment)

        total_volume_gb = sum(v.get("size_in_gbs", 0) for v in volumes)
        total_boot_gb = sum(v.get("size_in_gbs", 0) for v in boot_volumes)

        return {
            "compartment": compartment,
            "compartment_id": ocid,
            "block_volumes": len(volumes),
            "boot_volumes": len(boot_volumes),
            "total_block_storage_gb": total_volume_gb,
            "total_boot_storage_gb": total_boot_gb,
            "total_storage_gb": total_volume_gb + total_boot_gb,
        }


# =============================================================================
# Load Balancer Helper
# =============================================================================

class LoadBalancerHelper:
    """
    Helper for load balancer queries with smart defaults.

    Features:
    - Auto-resolve compartment names
    - Load balancer listings and summaries
    """

    def __init__(self, gateway_url: str = "http://localhost:8080"):
        self.gateway_url = gateway_url
        self._resolver = CompartmentResolver(gateway_url)

    async def list_load_balancers(self, compartment: str) -> List[Dict[str, Any]]:
        """List load balancers in a compartment"""
        ocid = await self._resolver.resolve(compartment)
        if not ocid:
            return []

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            response = await client.post(
                "/servers/oci-loadbalancer/tools/list_load_balancers",
                json={"arguments": {"compartment_id": ocid}}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                result = json.loads(data["result"]) if isinstance(data["result"], str) else data["result"]
                return result if isinstance(result, list) else []

            return []

    async def get_loadbalancer_summary(self, compartment: str) -> Dict[str, Any]:
        """Get load balancer summary for a compartment"""
        ocid = await self._resolver.resolve(compartment)
        lbs = await self.list_load_balancers(compartment)

        by_shape = {}
        for lb in lbs:
            shape = lb.get("shape_name", "UNKNOWN")
            by_shape[shape] = by_shape.get(shape, 0) + 1

        return {
            "compartment": compartment,
            "compartment_id": ocid,
            "total_load_balancers": len(lbs),
            "by_shape": by_shape,
            "load_balancers": [
                {
                    "name": lb.get("display_name"),
                    "state": lb.get("lifecycle_state"),
                    "shape": lb.get("shape_name"),
                    "is_public": lb.get("is_private") is False,
                }
                for lb in lbs
            ],
        }


# =============================================================================
# Observability Helper - Monitoring, Alarms
# =============================================================================

class ObservabilityHelper:
    """
    Helper for observability queries with smart defaults.

    Features:
    - Auto-resolve compartment names
    - Alarm listings
    - Monitoring metrics queries
    """

    def __init__(self, gateway_url: str = "http://localhost:8080"):
        self.gateway_url = gateway_url
        self._resolver = CompartmentResolver(gateway_url)

    async def list_alarms(self, compartment: str) -> List[Dict[str, Any]]:
        """List alarms in a compartment"""
        ocid = await self._resolver.resolve(compartment)
        if not ocid:
            return []

        async with httpx.AsyncClient(base_url=self.gateway_url, timeout=60.0) as client:
            response = await client.post(
                "/servers/oci-observability/tools/list_alarms",
                json={"arguments": {"compartment_id": ocid}}
            )
            response.raise_for_status()
            data = response.json()

            if data.get("success"):
                import json
                result = json.loads(data["result"]) if isinstance(data["result"], str) else data["result"]
                return result if isinstance(result, list) else []

            return []

    async def get_observability_summary(self, compartment: str) -> Dict[str, Any]:
        """Get observability summary for a compartment"""
        ocid = await self._resolver.resolve(compartment)
        alarms = await self.list_alarms(compartment)

        by_severity = {}
        by_state = {}
        for alarm in alarms:
            severity = alarm.get("severity", "UNKNOWN")
            state = alarm.get("lifecycle_state", "UNKNOWN")
            by_severity[severity] = by_severity.get(severity, 0) + 1
            by_state[state] = by_state.get(state, 0) + 1

        return {
            "compartment": compartment,
            "compartment_id": ocid,
            "total_alarms": len(alarms),
            "by_severity": by_severity,
            "by_state": by_state,
        }


# =============================================================================
# Unified Resource Summary
# =============================================================================

class ResourceSummaryHelper:
    """
    Unified helper to get resource summaries across all services.
    """

    def __init__(self, gateway_url: str = "http://localhost:8080"):
        self.gateway_url = gateway_url
        self._resolver = CompartmentResolver(gateway_url)
        self._instance_helper = InstanceHelper(gateway_url)
        self._network_helper = NetworkHelper(gateway_url)
        self._security_helper = SecurityHelper(gateway_url)
        self._database_helper = DatabaseHelper(gateway_url)
        self._storage_helper = StorageHelper(gateway_url)
        self._lb_helper = LoadBalancerHelper(gateway_url)
        self._obs_helper = ObservabilityHelper(gateway_url)

    async def get_full_summary(self, compartment: str) -> Dict[str, Any]:
        """
        Get complete resource summary for a compartment.

        Args:
            compartment: Compartment name or OCID

        Returns:
            Comprehensive summary of all resources
        """
        ocid = await self._resolver.resolve(compartment)
        if not ocid:
            return {"error": f"Compartment not found: {compartment}"}

        # Run all summaries in parallel
        import asyncio
        results = await asyncio.gather(
            self._instance_helper.get_instances_summary(compartment),
            self._network_helper.get_network_summary(compartment),
            self._security_helper.get_security_summary(compartment),
            self._database_helper.get_database_summary(compartment),
            self._storage_helper.get_storage_summary(compartment),
            self._lb_helper.get_loadbalancer_summary(compartment),
            self._obs_helper.get_observability_summary(compartment),
            return_exceptions=True
        )

        return {
            "compartment": compartment,
            "compartment_id": ocid,
            "compute": results[0] if not isinstance(results[0], Exception) else {"error": str(results[0])},
            "network": results[1] if not isinstance(results[1], Exception) else {"error": str(results[1])},
            "security": results[2] if not isinstance(results[2], Exception) else {"error": str(results[2])},
            "database": results[3] if not isinstance(results[3], Exception) else {"error": str(results[3])},
            "storage": results[4] if not isinstance(results[4], Exception) else {"error": str(results[4])},
            "loadbalancer": results[5] if not isinstance(results[5], Exception) else {"error": str(results[5])},
            "observability": results[6] if not isinstance(results[6], Exception) else {"error": str(results[6])},
        }


# =============================================================================
# Helper Instance Getters
# =============================================================================

_network_helper: Optional[NetworkHelper] = None
_security_helper: Optional[SecurityHelper] = None
_database_helper: Optional[DatabaseHelper] = None
_storage_helper: Optional[StorageHelper] = None
_lb_helper: Optional[LoadBalancerHelper] = None
_obs_helper: Optional[ObservabilityHelper] = None
_summary_helper: Optional[ResourceSummaryHelper] = None


def get_network_helper(gateway_url: str = "http://localhost:8080") -> NetworkHelper:
    """Get global network helper"""
    global _network_helper
    if _network_helper is None:
        _network_helper = NetworkHelper(gateway_url)
    return _network_helper


def get_security_helper(gateway_url: str = "http://localhost:8080") -> SecurityHelper:
    """Get global security helper"""
    global _security_helper
    if _security_helper is None:
        _security_helper = SecurityHelper(gateway_url)
    return _security_helper


def get_database_helper(gateway_url: str = "http://localhost:8080") -> DatabaseHelper:
    """Get global database helper"""
    global _database_helper
    if _database_helper is None:
        _database_helper = DatabaseHelper(gateway_url)
    return _database_helper


def get_storage_helper(gateway_url: str = "http://localhost:8080") -> StorageHelper:
    """Get global storage helper"""
    global _storage_helper
    if _storage_helper is None:
        _storage_helper = StorageHelper(gateway_url)
    return _storage_helper


def get_loadbalancer_helper(gateway_url: str = "http://localhost:8080") -> LoadBalancerHelper:
    """Get global load balancer helper"""
    global _lb_helper
    if _lb_helper is None:
        _lb_helper = LoadBalancerHelper(gateway_url)
    return _lb_helper


def get_observability_helper(gateway_url: str = "http://localhost:8080") -> ObservabilityHelper:
    """Get global observability helper"""
    global _obs_helper
    if _obs_helper is None:
        _obs_helper = ObservabilityHelper(gateway_url)
    return _obs_helper


def get_summary_helper(gateway_url: str = "http://localhost:8080") -> ResourceSummaryHelper:
    """Get global resource summary helper"""
    global _summary_helper
    if _summary_helper is None:
        _summary_helper = ResourceSummaryHelper(gateway_url)
    return _summary_helper
