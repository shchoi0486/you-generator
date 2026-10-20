"""상품 페이지 URL → 제품 정보 추출.

왜 필요한가
-----------
쇼핑 쇼츠 대본은 제품명·가격·강점이 정확할수록 좋다. 사람이 손으로 옮겨 적는
단계가 병목이고 틀리기 쉽다. URL 하나를 넣으면 그 자리에서 다 뽑는다.

지원 형태
--------
거의 모든 쇼핑몰이 Open Graph / JSON-LD(Schema.org Product)를 노출한다.
그래서 소스별 셀렉터를 하드코딩하기보다 '공통 규칙 우선 + 소스별 보강' 순서로
읽는다. 새 쇼핑몰을 추가하려면 _SITE_HINTS 에 한 줄만 넣으면 된다.

주의
----
일부 쇼핑몰(쿠팡 등)은 봇을 403으로 막는다. 그럴 때는 조용히 빈 값을 돌려주지
않고 이유를 알려야 한다 — 그래야 UI가 '직접 입력'으로 폴백할 수 있다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, asdict, field
from typing import Optional
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

# 소스별 보강 셀렉터 (공통 OG/JSON-LD 로 안 잡힐 때만 쓴다)
_SITE_HINTS: dict[str, dict] = {
    "coupang.com": {
        "title": [".prod-title", "h2.prod-title", ".productTitle"],
        "price": [".price-value", ".total-price .price-value", "span.origin-price"],
        "image": ["#mainImage", ".prod-img img", ".thumbnail img"],
        "desc": ["#productDescription", ".prod-info .product-description"],
    },
    "danawa.com": {
        "title": [".prod_tit", ".product_top .tit"],
        "price": [".price_sect strong", ".price_sect"],
        "image": [".thumb_img img", "#baseImage"],
    },
    "11st.co.kr": {
        "title": [".prod-title", "h3.prod-title"],
        "price": [".price-wrap .price", ".discount_price"],
        "image": [".prod-img img", "#ocImg"],
    },
    "smartstore.naver.com": {
        "title": [".se-main-container .title", "h3.se-title"],
        "price": [".price_area .price", ".se_price .price"],
        "image": [".se_main_img img", "#main_img"],
    },
    "amazon.com": {
        "title": ["#productTitle", ".a-size-large.product-title-word-break"],
        "price": [".a-price .a-offscreen", "#corePrice_feature_div .a-offscreen"],
        "image": ["#landingImage", "#imgBlkFront"],
    },
    "coupang.com.br": {"title": [".prod-title"], "price": [".price-value"]},
}


class ProductFetchError(RuntimeError):
    """상품 정보를 못 가져옴. reason 으로 UI가 폴백을 결정한다."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason
        self.message = message


@dataclass
class ProductInfo:
    url: str = ""
    site: str = ""
    name: str = ""
    price: str = ""
    currency: str = ""
    images: list[str] = field(default_factory=list)
    highlights: list[str] = field(default_factory=list)
    description: str = ""
    rating: str = ""
    review_count: str = ""
    brand: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _norm_price(text: str) -> tuple[str, str]:
    """'39,900원' → ('39,900원', 'KRW'). 통화만 떼어낸다."""
    t = (text or "").strip()
    if not t:
        return "", ""
    cur = ""
    for c, code in (("₩", "KRW"), ("$", "USD"), ("¥", "JPY"), ("元", "CNY"), ("원", "KRW")):
        if c in t:
            cur = code
            break
    if not cur and re.search(r"\d", t):
        cur = "KRW" if re.search(r"[가-힣]", t) else ""
    return t, cur


def _first_text(soup: BeautifulSoup, selectors: list[str]) -> str:
    for sel in selectors:
        el = soup.select_one(sel)
        if not el:
            continue
        t = el.get_text(" ", strip=True)
        if t:
            return t
    return ""


def _pick_images(soup: BeautifulSoup, base_url: str, limit: int = 6) -> list[str]:
    out: list[str] = []
    for el in soup.select('meta[property="og:image"], link[rel="image_src"]'):
        src = el.get("content") or el.get("href")
        if src:
            out.append(src.strip())
    for el in soup.select("img"):
        for attr in ("data-src", "src"):
            src = el.get(attr)
            if not src or src.startswith("data:"):
                continue
            # 작은 아이콘/스프라이트는 제외
            if re.search(r"(sprite|icon|logo|badge|emoji|placeholder)", src, re.I):
                continue
            out.append(src.strip())
            break
        if len(out) > limit * 4:
            break
    seen, res = set(), []
    for u in out:
        if u.startswith("//"):
            u = "https:" + u
        elif u.startswith("/"):
            from urllib.parse import urljoin
            u = urljoin(base_url, u)
        if u in seen:
            continue
        seen.add(u)
        res.append(u)
        if len(res) >= limit:
            break
    return res


def _json_ld_products(soup: BeautifulSoup) -> list[dict]:
    found: list[dict] = []
    for s in soup.select('script[type="application/ld+json"]'):
        raw = s.string or s.get_text() or ""
        raw = raw.strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            # 가끔 끝에 후행콤마나 개행이 섞인다
            try:
                data = json.loads(re.sub(r",\s*([}\]])", r"\1", raw))
            except Exception:
                continue
        stack = [data]
        while stack:
            cur = stack.pop()
            if isinstance(cur, list):
                stack.extend(cur)
            elif isinstance(cur, dict):
                t = cur.get("@type")
                if t == "Product" or (isinstance(t, list) and "Product" in t):
                    found.append(cur)
                for v in cur.values():
                    if isinstance(v, (dict, list)):
                        stack.append(v)
    return found


def _highlights(soup: BeautifulSoup, desc: str) -> list[str]:
    """상세 설명에서 짧은 불릿을 뽑아 '핵심 강점' 후보로 만든다."""
    raw = []
    for el in soup.select("li, .bullet, .prod-info li, #productDescription li"):
        t = el.get_text(" ", strip=True)
        if 4 <= len(t) <= 80:
            raw.append(t)
    if not raw and desc:
        raw = [ln.strip() for ln in desc.splitlines() if 4 <= len(ln.strip()) <= 80]
    seen, out = set(), []
    for t in raw:
        k = re.sub(r"\s+", "", t)[:40]
        if k in seen:
            continue
        seen.add(k)
        out.append(t)
        if len(out) >= 8:
            break
    return out


def download_first_images(urls: list[str], limit: int = 3) -> list[bytes]:
    """상품 이미지 URL → 바이트 리스트 (AI 비전 입력용).

    실패한 이미지는 조용히 건너뛴다. 하나도 못 받으면 빈 리스트를 돌려주고,
    호출쪽이 텍스트만으로 진행하도록 한다.
    """
    out: list[bytes] = []
    for u in (urls or [])[:limit]:
        try:
            r = requests.get(u, headers=HEADERS, timeout=15)
            r.raise_for_status()
            ct = (r.headers.get("Content-Type") or "").lower()
            if not ct.startswith("image/"):
                continue
            # 비전 모델 입력은 보통 20MB 이내면 안전
            if len(r.content) > 20 * 1024 * 1024:
                continue
            if len(r.content) < 2000:      # 아이콘 등 제외
                continue
            out.append(r.content)
        except Exception:
            continue
    return out


def fetch_product(url: str, timeout: int = 20) -> ProductInfo:
    """상품 URL → ProductInfo. 실패하면 ProductFetchError(reason)."""
    url = (url or "").strip()
    if not url:
        raise ProductFetchError("empty", "URL이 비어 있습니다.")
    if not re.match(r"^https?://", url):
        url = "https://" + url

    host = (urlparse(url).netloc or "").lower()
    if not host:
        raise ProductFetchError("invalid", "올바른 URL이 아닙니다.")

    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
    except requests.RequestException as exc:
        raise ProductFetchError("network", f"접속할 수 없습니다: {type(exc).__name__}") from exc

    if resp.status_code == 403:
        raise ProductFetchError(
            "blocked",
            f"{host} 가 자동 접근을 차단했습니다(403). 브라우저에서 열어 확인한 뒤 "
            "제품 정보를 직접 입력해 주세요.")
    if resp.status_code >= 400:
        raise ProductFetchError("http", f"페이지를 불러오지 못했습니다(HTTP {resp.status_code}).")

    soup = BeautifulSoup(resp.text, "html.parser")
    hints = _SITE_HINTS.get(host, {})
    info = ProductInfo(url=resp.url, site=host)

    # 1) JSON-LD가 제일 정확하다
    for p in _json_ld_products(soup):
        nm = p.get("name")
        if nm:
            info.name = str(nm).strip()
        br = p.get("brand")
        if isinstance(br, dict):
            br = br.get("name")
        if br:
            info.brand = str(br).strip()
        offers = p.get("offers")
        if isinstance(offers, list):
            offers = offers[0] if offers else None
        if isinstance(offers, dict):
            pr = offers.get("price") or offers.get("lowPrice")
            if pr:
                info.price, info.currency = _norm_price(
                    f"{int(pr):,}원" if str(pr).isdigit() else str(pr))
        img = p.get("image")
        if isinstance(img, list):
            img = img[0] if img else ""
        if img:
            info.images.append(str(img))
        desc = p.get("description")
        if desc:
            info.description = str(desc).strip()
        agg = p.get("aggregateRating")
        if isinstance(agg, dict):
            if agg.get("ratingValue"):
                info.rating = str(agg["ratingValue"])
            if agg.get("reviewCount") or agg.get("ratingCount"):
                info.review_count = str(agg.get("reviewCount") or agg.get("ratingCount"))
        break

    # 2) OG 메타
    def meta(key: str) -> str:
        el = soup.select_one(f'meta[property="{key}"]') or soup.select_one(f'meta[name="{key}"]')
        return (el.get("content") or "").strip() if el else ""

    if not info.name:
        info.name = meta("og:title") or meta("twitter:title")
    if not info.description:
        info.description = meta("og:description") or meta("description")
    info.images += _pick_images(soup, resp.url)

    # 3) 소스별 셀렉터 보강
    if hints:
        if not info.name:
            info.name = _first_text(soup, hints.get("title", []))
        if not info.price:
            info.price, info.currency = _norm_price(_first_text(soup, hints.get("price", [])))
        if not info.description and hints.get("desc"):
            info.description = _first_text(soup, hints["desc"])

    # 4) <title> 폴백 (브랜드 접미사 제거)
    if not info.name:
        t = soup.find("title")
        if t:
            info.name = re.sub(r"\s*[|\-–]\s*(쿠팡|네이버|다마요|11번가|Amazon).*$", "",
                               t.get_text(strip=True)).strip()
    if not info.price:
        m = re.search(r"([\d,]{4,})\s*원", soup.get_text(" ", strip=True)[:4000])
        if m:
            info.price = f"{m.group(1)}원"
            info.currency = "KRW"

    if not info.name and not info.price:
        raise ProductFetchError(
            "empty",
            "페이지에서 제품 정보를 찾지 못했습니다. 접속이 차단되었거나 "
            "일반 웹페이지일 수 있습니다.")

    # 정리
    info.images = list(dict.fromkeys([i for i in info.images if i.startswith("http")]))[:6]
    info.name = re.sub(r"\s+", " ", info.name).strip()[:160]
    info.highlights = _highlights(soup, info.description)
    return info