"""
Serper(구글 검색) + 본문 추출 클라이언트.

5분 캐시. site filter 지원 (네이버 블로그·카페 등).
"""
from __future__ import annotations

import os
import re
import time
from typing import Any, Optional

import httpx


SERPER_KEY = os.getenv("SERPER_API_KEY", "")
SERPER_URL = "https://google.serper.dev/search"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

_cache: dict[str, tuple[float, Any]] = {}
_TTL_S = 300


def _cache_get(key: str) -> Optional[Any]:
    if key in _cache:
        ts, data = _cache[key]
        if time.time() - ts < _TTL_S:
            return data
        del _cache[key]
    return None


def _cache_set(key: str, data: Any):
    _cache[key] = (time.time(), data)


# 장소명 추출용 접미사 (한국 관광·식당·호텔에 흔한 끝말)
_PLACE_SUFFIXES = [
    "공원", "박물관", "미술관", "전시관", "기념관", "역사관",
    "타워", "전망대", "광장", "거리", "길", "한옥마을", "마을",
    "궁", "단", "능", "묘", "사찰", "암자",
    "시장", "천", "강", "대교", "다리", "섬",
    "산", "봉", "숲", "정원", "식물원", "동물원", "수족관",
    "문화원", "아트센터", "갤러리", "뮤지엄", "체험관",
    "호텔", "스테이", "리조트", "호스텔",
    "식당", "분식", "집", "옥", "관", "곱창", "갈비",
    "카페", "베이커리", "디저트",
    "바", "펍", "라운지", "클럽",
]
_PLACE_PATTERN = re.compile(
    r"([가-힣A-Za-z][가-힣A-Za-z0-9\-&]{1,18}(?:" + "|".join(_PLACE_SUFFIXES) + r"))"
)
_NOISE_NAMES = {
    "서울", "한국", "대한민국", "코리아", "추천", "베스트",
    "후기", "리뷰", "정보", "안내", "여행기사", "관광재단", "블로그",
}


class SerperClient:
    def __init__(self, key: str | None = None):
        self.key = key or SERPER_KEY
        if not self.key:
            raise RuntimeError("SERPER_API_KEY 환경변수 미설정")
        self._http = httpx.AsyncClient(
            timeout=15.0,
            headers={"X-API-KEY": self.key, "Content-Type": "application/json"},
        )

    async def close(self):
        await self._http.aclose()

    # ─────────────────────────────────────────────
    # Search
    # ─────────────────────────────────────────────
    async def web_search(
        self,
        query: str,
        num: int = 10,
        site: str | None = None,
        gl: str = "kr",
        hl: str = "ko",
    ) -> list[dict]:
        """일반 구글 검색. site 주면 `site:` filter 자동 추가."""
        q = f"site:{site} {query}" if site else query
        cache_key = f"web:{q}:{num}:{gl}:{hl}"
        if cached := _cache_get(cache_key):
            return cached

        r = await self._http.post(
            SERPER_URL,
            json={"q": q, "num": min(num, 20), "gl": gl, "hl": hl},
        )
        r.raise_for_status()
        organic = r.json().get("organic", [])
        result = [
            {
                "title": item.get("title", ""),
                "snippet": item.get("snippet", ""),
                "url": item.get("link", ""),
                "position": item.get("position", 0),
            }
            for item in organic
        ]
        _cache_set(cache_key, result)
        return result

    async def naver_blog_search(self, query: str, num: int = 10) -> list[dict]:
        """네이버 블로그 site filter."""
        return await self.web_search(query, num=num, site="blog.naver.com")

    async def naver_cafe_search(self, query: str, num: int = 10) -> list[dict]:
        """네이버 카페 site filter."""
        return await self.web_search(query, num=num, site="cafe.naver.com")

    async def discover_places(
        self,
        area: str,
        place_type: str,
        distinction: str | None = None,
        num: int = 20,
    ) -> dict:
        """
        지역+카테고리로 다양한 쿼리를 자동 생성·발견.

        place_type 예시:
          attraction (관광지·랜드마크), restaurant (식당), cafe (카페), hotel (숙소),
          bar (술집·나이트), shopping (쇼핑)

        distinction 예시 (옵션):
          michelin (미슐랭), bluer (블루리본), family (가족), couple (커플),
          rooftop (루프탑), 24h (심야)
        """
        # 카테고리별 한국어 검색어
        type_kw = {
            "attraction": ["가볼만한 곳", "관광지", "명소", "랜드마크"],
            "restaurant": ["맛집", "식당", "추천 식당"],
            "cafe": ["카페 추천", "감성 카페", "디저트 카페"],
            "hotel": ["호텔 추천", "숙소", "추천 호텔"],
            "bar": ["술집", "와인바", "칵테일바", "펍"],
            "shopping": ["쇼핑", "쇼핑몰", "편집샵"],
        }.get(place_type, [place_type])

        # distinction 한국어 변환
        dist_kw = {
            "michelin": "미슐랭",
            "bluer": "블루리본",
            "family": "가족",
            "couple": "데이트",
            "rooftop": "루프탑",
            "24h": "심야",
            "luxury": "고급",
            "budget": "가성비",
        }.get(distinction or "", distinction or "")

        # 다양한 쿼리로 결과 누적
        queries = []
        for kw in type_kw[:3]:
            queries.append(f"{area} {kw} {dist_kw}".strip())
        if distinction:
            queries.append(f"{area} {dist_kw} {type_kw[0]}")

        all_results: list[dict] = []
        place_counter: dict[str, int] = {}

        for q in queries:
            items = await self.web_search(q, num=num // len(queries) + 5)
            for it in items:
                all_results.append(it)
                # snippet에서 한국어 장소명 후보 추출
                txt = it["title"] + " " + it["snippet"]
                for m in _PLACE_PATTERN.finditer(txt):
                    name = m.group(1).strip()
                    if len(name) < 3 or name in _NOISE_NAMES:
                        continue
                    place_counter[name] = place_counter.get(name, 0) + 1

        # 빈도 ≥ 2회만 후보로 (한 번만 등장하는 건 노이즈 가능성)
        candidates = sorted(
            [(name, n) for name, n in place_counter.items() if n >= 1],
            key=lambda x: -x[1],
        )[:25]

        return {
            "queries_used": queries,
            "raw_results": all_results[:num],
            "place_candidates": [{"name": n, "frequency": c} for n, c in candidates],
        }

    # ─────────────────────────────────────────────
    # Page fetch
    # ─────────────────────────────────────────────
    async def fetch_page(self, url: str, max_chars: int = 4000) -> dict:
        """페이지 본문 텍스트 추출. HTML 태그 제거, 공백 정규화.
        네이버 블로그 같은 JS 렌더링 페이지는 일부만 보일 수 있음.
        """
        cache_key = f"fetch:{url}:{max_chars}"
        if cached := _cache_get(cache_key):
            return cached

        try:
            r = await self._http.get(
                url,
                headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"},
                follow_redirects=True,
                timeout=15.0,
            )
            r.raise_for_status()
            html = r.text
        except Exception as e:
            return {"error": str(e), "url": url}

        # title
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
        title = (m.group(1) if m else "").strip()[:200]

        # script·style 제거
        html = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
        html = re.sub(r"<style.*?</style>", " ", html, flags=re.S | re.I)
        # 태그 제거
        text = re.sub(r"<[^>]+>", " ", html)
        # 엔티티
        text = (text
                .replace("&nbsp;", " ")
                .replace("&amp;", "&")
                .replace("&lt;", "<")
                .replace("&gt;", ">")
                .replace("&quot;", '"'))
        text = re.sub(r"\s+", " ", text).strip()
        text = text[:max_chars]

        result = {
            "url": url,
            "title": title,
            "text": text,
            "length": len(text),
        }
        _cache_set(cache_key, result)
        return result
