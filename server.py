"""
Serper Discover MCP server — Korean-aware Google search + place discovery.

Tools:
  web_search           일반 구글 검색 (site filter 옵션)
  naver_blog_search    네이버 블로그 전문
  naver_cafe_search    네이버 카페 전문
  discover_places      지역+카테고리 → 한국어 장소명 정규식 추출
  fetch_page           URL 본문 텍스트 추출
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from typing import Any

from mcp.server import Server, NotificationOptions
from mcp.server.models import InitializationOptions
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

from serper_client import SerperClient


logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="[serper-mcp] %(message)s")
log = logging.getLogger("serper-mcp")

app = Server("serper-discover")
_client: SerperClient | None = None


def _get_client() -> SerperClient:
    global _client
    if _client is None:
        _client = SerperClient()
    return _client


TOOLS: list[Tool] = [
    Tool(
        name="web_search",
        description=(
            "Google web search via Serper. Korean results prioritized (gl=kr). "
            "Optional `site` filter for domain-scoped search (e.g. site='blog.naver.com')."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
                "num": {"type": "integer", "description": "Result count (1-20)", "default": 10},
                "site": {"type": "string", "description": "Optional domain filter (e.g. 'blog.naver.com')"},
            },
            "required": ["query"],
        },
    ),
    Tool(
        name="naver_blog_search",
        description=(
            "Site-filtered Naver Blog search via Serper. Strong for Korean local reviews, "
            "real visit experiences, new cafes/restaurants not yet in official directories."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "num": {"type": "integer", "default": 10},
            },
            "required": ["query"],
        },
    ),
    Tool(
        name="naver_cafe_search",
        description=(
            "Naver Cafe (community forum) search. Useful for discovering local residents' or "
            "regulars' recommendations — content not surfaced in Blog/News."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "num": {"type": "integer", "default": 10},
            },
            "required": ["query"],
        },
    ),
    Tool(
        name="discover_places",
        description=(
            "Korean-aware place discovery. Generates multiple Google queries from (area, place_type) "
            "and extracts Korean place names from snippets/titles using suffix-based regex "
            "(공원/박물관/미술관/카페/식당/호텔/etc.). Returns: queries used, raw results, "
            "and candidate places with occurrence count. Verify candidates against an authoritative "
            "source (e.g. Kakao Local) before using."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "area": {"type": "string", "description": "Area name in Korean (e.g. '성수동', '잠실', '강남')"},
                "place_type": {
                    "type": "string",
                    "enum": ["attraction", "restaurant", "cafe", "hotel", "bar", "shopping"],
                },
                "distinction": {
                    "type": "string",
                    "description": "Optional refinement — 'michelin', 'bluer', 'family', 'couple', 'rooftop', 'luxury', 'budget' …",
                },
                "num": {"type": "integer", "default": 20},
            },
            "required": ["area", "place_type"],
        },
    ),
    Tool(
        name="fetch_page",
        description=(
            "Extract page body text from a URL (strips HTML tags, scripts, styles). "
            "Use for reading long blog posts/articles to find exact addresses, prices, hours."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "max_chars": {"type": "integer", "description": "Max body length", "default": 4000},
            },
            "required": ["url"],
        },
    ),
]


@app.list_tools()
async def list_tools() -> list[Tool]:
    return TOOLS


@app.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    client = _get_client()
    log.info(f"call: {name} {json.dumps(arguments, ensure_ascii=False)[:120]}")

    try:
        if name == "web_search":
            result = await client.web_search(
                query=arguments["query"],
                num=arguments.get("num", 10),
                site=arguments.get("site"),
            )
        elif name == "naver_blog_search":
            result = await client.naver_blog_search(arguments["query"], num=arguments.get("num", 10))
        elif name == "naver_cafe_search":
            result = await client.naver_cafe_search(arguments["query"], num=arguments.get("num", 10))
        elif name == "discover_places":
            result = await client.discover_places(
                area=arguments["area"],
                place_type=arguments["place_type"],
                distinction=arguments.get("distinction"),
                num=arguments.get("num", 20),
            )
        elif name == "fetch_page":
            result = await client.fetch_page(
                url=arguments["url"],
                max_chars=arguments.get("max_chars", 4000),
            )
        else:
            raise ValueError(f"unknown tool: {name}")

    except Exception as e:
        log.exception(f"tool error: {name}")
        result = {"error": str(e)}

    return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False))]


async def main():
    async with stdio_server() as (read, write):
        await app.run(
            read,
            write,
            InitializationOptions(
                server_name="serper-discover",
                server_version="0.1.0",
                capabilities=app.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            ),
        )


if __name__ == "__main__":
    asyncio.run(main())
