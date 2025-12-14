"""
Setup script for shared_test_infra package
"""
from setuptools import setup, find_packages

setup(
    name="shared_test_infra",
    version="1.0.0",
    description="Shared test infrastructure for MCP projects",
    author="MCP Team",
    packages=find_packages(),
    python_requires=">=3.11",
    install_requires=[
        "fastapi>=0.109.0",
        "uvicorn>=0.27.0",
        "pydantic>=2.0.0",
        "httpx>=0.26.0",
        "mcp>=1.0.0",
        "oci>=2.120.0",
        "pytest>=7.0.0",
        "pytest-asyncio>=0.21.0",
        "python-dotenv>=1.0.0",
    ],
    extras_require={
        "dev": [
            "pytest-mock>=3.10.0",
            "pytest-cov>=4.0.0",
        ]
    },
    entry_points={
        "console_scripts": [
            "mcp-gateway=mcp_http_gateway:main",
            "register-mcp-tools=register_tools_with_agent:main",
        ],
    },
)
