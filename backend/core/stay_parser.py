"""숙박 페이지 URL → 숙소 정보 추출 (여행 쇼츠용).

왜 product_parser 를 안 쓰는가
-------------------------------
쇼핑 파서는 OG/JSON-LD 공통 규칙 기반이다. 숙소 3사(여기어때·쿠팡트립·
네이버호텔)는 사진이 각자 전용 구조에 들어 있다:
- 여기어때: <img src="image.withstatic.com/..."> (+ alt가 시설명)
- 쿠팡트립: CSS background-image + 썸네일 (프로토콜 상대 URL)
- 네이버호텔: CSR이라 __NEXT_DATA__ JSON 안의 apolloState
공통 규칙으로 안 잡히니 소스별 파서를 둔다. 새 숙소 사이트를
추가하려면 _PARSERS 에 도메인 한 줄이면 된다.

주의
----
403 등으로 막히면 조용히 빈 값을 돌려주지 않고 이유를 알려야 한다.
UI가 '직접 올리기'로 폴백할 수 있어야 한다.
"""
from __future__ import annotations

import html as _html
import json
import re
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import parse_qs, urlparse, urljoin

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}


class StayFetchError(RuntimeError):
    """숙소 정보를 못 가져옴. reason 으로 UI가 폴백을 결정한다."""

    BLOCKED = "blocked"
    UNSUPPORTED = "unsupported"
    PARSE_FAILED = "parse_failed"

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason
        self.message = message


@dataclass
class StayImage:
    url: str = ""
    alt: str = ""


@dataclass
class StayInfo:
    url: str = ""
    source: str = ""          # yeogi | coupang | naver
    source_label: str = ""    # 여기어때 | 쿠팡트립 | 네이버호텔
    name: str = ""
    region: str = ""          # 타이틀 지역 표기 (여기어때). 없으면 빈 문자열
    description: str = ""
    highlights: list[str] = field(default_factory=list)  # img alt 등에서
    facilities: list[str] = field(default_factory=list)  # 편의시설명
    rating: str = ""          # "9.2점 (11,924개)" 형태. 없으면 빈 문자열
    price: str = ""           # 화면 표시용. 대본에는 안 쓴다 (변동가라 환각 위험)
    grade: str = ""           # "특1급" 같은 등급 표기 (여기어때). 없으면 빈 문자열
    reviews: list[str] = field(default_factory=list)  # 이용객 리뷰 발췌
    images: list[StayImage] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "url": self.url,
            "source": self.source,
            "source_label": self.source_label,
            "name": self.name,
            "region": self.region,
            "description": self.description,
            "highlights": self.highlights,
            "facilities": self.facilities,
            "rating": self.rating,
            "price": self.price,
            "grade": self.grade,
            "reviews": self.reviews,
            "images": [{"url": i.url, "alt": i.alt} for i in self.images],
        }


def _abs(base: str, src: str) -> str:
    """프로토콜 상대(//...)·상대경로·&amp; 이스케이프를 절대 URL로."""
    s = _html.unescape((src or "").strip())
    if not s:
        return ""
    if s.startswith("//"):
        return "https:" + s
    return urljoin(base, s)


def _dedupe_images(images: list[StayImage]) -> list[StayImage]:
    # 쿼리(?width=...) 차이는 동일 사진으로 본다 (ld 원본 vs srcset 대형)
    seen: set[str] = set()
    out: list[StayImage] = []
    for im in images:
        if not im.url:
            continue
        key = im.url.split("?")[0]
        if key in seen:
            # alt가 더 좋은 쪽으로 합치기
            for o in out:
                if o.url.split("?")[0] == key and not o.alt and im.alt:
                    o.alt = im.alt
            continue
        # UI 아이콘·로고 제외 (숙소 사진만)
        low = im.url.lower()
        if any(k in low for k in ("icon", "logo", "sprite", "banner",
                                  "no-image", "placeholder", "svg")):
            continue
        seen.add(key)
        if not im.alt:
            im.alt = ""
        out.append(im)
    return out


def _get(url: str, timeout: int = 25) -> str:
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
    except requests.RequestException as e:
        raise StayFetchError(StayFetchError.BLOCKED, f"접속 실패: {e}")
    if r.status_code == 403:
        raise StayFetchError(StayFetchError.BLOCKED,
                             "사이트가 봇 접근을 막았습니다(403). 직접 사진을 올려주세요.")
    if r.status_code != 200 or len(r.text) < 5000:
        raise StayFetchError(StayFetchError.PARSE_FAILED,
                             f"페이지를 읽지 못했습니다(HTTP {r.status_code}).")
    return r.text


# ── 여기어때 ──────────────────────────────────────────────────
def _yeogi_hotel_id(url: str) -> str:
    """여기어때 숙소 id — 상세 경로형과 공유 URL 둘 다.

    - 상세: https://www.yeogi.com/domestic-accommodations/71893
    - 공유: https://www.yeogi.com/dynamic/products/share?type=domestic&productId=71893
      (앱 '공유하기'가 주는 주소. 경로에 id가 없어 예전 정규식이 놓쳤다)
    """
    m = re.search(r"/domestic-accommodations/(\d+)", url or "")
    if m:
        return m.group(1)
    try:
        q = parse_qs(urlparse(url or "").query)
    except Exception:
        return ""
    for key in ("productId", "productId[]", "accommodationId", "hotelId"):
        v = (q.get(key) or [""])[0]
        if str(v).isdigit():
            return str(v)
    return ""


def _yeogi_share_block(html: str) -> dict:
    """공유 URL 페이지의 `__NEXT_DATA__` → accommodationInfo 요약.

    공유 페이지에는 <title>·ld+json 이 없어서 이름·시설·평점·가격이 비어 나온다
    (르네블루 71893 실측: 사진 28장만 나오고 시설 0·평점 0). 사진만으로는
    대본의 근거가 부족하니, 페이지가 이미 들고 있는 상품 JSON을 읽는다.

    반환: {id, name, region, grade, facilities, rating, price, images[]}.
    블록이 없거나 JSON이 깨졌으면 빈 dict (파서는 사진 경로로 계속 진행).
    """
    m = re.search(
        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
        html or "", re.S)
    if not m:
        return {}
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return {}
    page = ((data.get("props") or {}).get("pageProps") or {})
    blk = page.get("accommodationInfo")
    if not isinstance(blk, dict) or not blk:
        return {}
    meta = blk.get("meta") or {}
    out: dict = {"id": str(meta.get("id") or ""), "images": [],
                 "facilities": []}
    if meta.get("name"):
        out["name"] = str(meta["name"]).strip()
    if meta.get("grade"):
        # "특1급 S1" → "특1급" (등급 코드는 상품 분류용이라 표시에 안 쓴다)
        out["grade"] = str(meta["grade"]).split()[0][:10]
    # 지역: breadcrumbAddress.appendix.display = {"siDo":"강원","siGunGu":"고성"}
    disp = (((blk.get("breadcrumbAddress") or {}).get("appendix") or {})
            .get("display") or {})
    region = "·".join(str(disp[k]).strip() for k in ("siDo", "siGunGu")
                      if disp.get(k))
    if region:
        out["region"] = region
    # 평점: meta.review = {"rate": 9.5, "count": 1248}
    rv = meta.get("review") or {}
    if isinstance(rv, dict) and rv.get("rate"):
        cnt = str(rv.get("count") or "").strip()
        out["rating"] = f"{rv['rate']}점" + (f" ({cnt}개)" if cnt else "")
    # 가격: lowestPrice.lowestPrice = 185000 (숙박 1박 최저가)
    low = (blk.get("lowestPrice") or {}).get("lowestPrice")
    try:
        if low:
            out["price"] = f"{int(low):,}원~"
    except (TypeError, ValueError):
        pass
    # 시설: integratedFacilityInfo 안 카테고리 항목 이름 (조식·주차장·피트니스센터…)
    ifi = blk.get("integratedFacilityInfo") or {}
    names: list[str] = []
    for it in (ifi.get("popularItems") or []):
        nm = str((it or {}).get("name") or "").strip()
        if nm and nm not in names:
            names.append(nm)
    for cat in (ifi.get("majorCategories") or []):
        for it in ((cat or {}).get("items") or []):
            nm = str((it or {}).get("name") or "").strip()
            if nm and nm not in names:
                names.append(nm)
    out["facilities"] = names[:12]
    # 사진: meta.images / newImages — title이 시설 라벨(객실·레스토랑·라운지…)
    for key in ("images", "newImages"):
        for it in (meta.get(key) or []):
            if isinstance(it, str):
                url_, title = it.strip(), ""
            elif isinstance(it, dict):
                url_ = str(it.get("image") or "").strip()
                title = str(it.get("title") or "").strip()
            else:
                continue
            if not url_:
                continue
            alt = "" if title in ("대표 사진", "전경", "객실") else title
            out["images"].append({"url": url_, "alt": alt})
    return out


def _yeogi_rooms(html: str) -> list[dict]:
    """객실 블록 → [{name, images}]. id 목록형("[800575,...]")은 건너뛴다.

    이 페이지의 객실이라 귀속 확실 + 객실명이 라벨이 된다.
    """
    out: list[dict] = []
    for m in re.finditer(r'"rooms"\s*:\s*\[', html):
        i = m.end() - 1
        depth = 0
        instr = False
        esc = False
        chunk = ""
        for j in range(i, len(html)):
            c = html[j]
            if instr:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    instr = False
                continue
            if c == '"':
                instr = True
            elif c == "[":
                depth += 1
            elif c == "]":
                depth -= 1
                if depth == 0:
                    chunk = html[i:j + 1]
                    break
        if not chunk:
            continue
        try:
            arr = json.loads(chunk)
        except ValueError:
            continue
        if not isinstance(arr, list):
            continue
        for entry in arr:
            if not isinstance(entry, dict):
                continue
            imgs = entry.get("images")
            if not isinstance(imgs, list) or not imgs:
                continue
            urls = []
            for it in imgs:
                if isinstance(it, dict) and it.get("image"):
                    urls.append(str(it["image"]))
                elif isinstance(it, str) and it.strip():
                    urls.append(it.strip())
            if urls:
                out.append({"name": str(entry.get("name") or "").strip(),
                            "images": urls})
    return out


def _parse_yeogi(html: str, url: str) -> StayInfo:
    soup = BeautifulSoup(html, "html.parser")
    info = StayInfo(url=url, source="yeogi", source_label="여기어때")
    title = (soup.title.string or "") if soup.title else ""
    # "세인트존스 호텔, 강릉··· - 여기어때" → 이름 + 지역
    head = title.split(" - ")[0]
    parts = [p.strip() for p in head.split(",") if p.strip()]
    info.name = parts[0] if parts else ""
    if len(parts) > 1:
        info.region = parts[1][:20]
    ogd = soup.find("meta", property="og:description")
    if ogd and ogd.get("content"):
        info.description = ogd["content"].strip()[:300]

    # 공유 URL(?productId=)에는 ld+json·<title>이 없어 이름·시설·평점·가격이
    # 비어 나온다. 페이지의 __NEXT_DATA__ 상품 JSON으로 채운다.
    # id가 있으면 내 상품 블록인지 확인하고, 다르면 쓰지 않는다 (혼입 방지).
    hid_early = _yeogi_hotel_id(url)
    share = _yeogi_share_block(html)
    if share and (not hid_early or not share.get("id")
                  or share["id"] == hid_early):
        if share.get("name"):
            info.name = share["name"]
        if share.get("region") and not info.region:
            info.region = share["region"]
        info.grade = share.get("grade", "") or info.grade
        if share.get("rating") and not info.rating:
            info.rating = share["rating"]
        if share.get("price") and not info.price:
            info.price = share["price"]
        for f in share.get("facilities") or []:
            if f not in info.facilities:
                info.facilities.append(f)
        info.facilities = info.facilities[:12]

    images: list[StayImage] = []
    # 공유 페이지가 들고 있는 상품 사진(대표·전경·객실…)을 앞에 둔다.
    for it in (share.get("images") or []):
        images.append(StayImage(url=_abs(url, it["url"]), alt=it.get("alt") or ""))
    # 1순위: ld+json Hotel 블록 (identifier가 URL 호텔 id와 일치하는 것만).
    # HTML 속 수백 URL은 인근 숙소와 섞여 있어 id 매칭 없이 쓰면
    # 남의 호텔 사진이 들어간다 (실측).
    hid = _yeogi_hotel_id(url)
    if hid:
        for m in re.finditer(
                r'<script type="application/ld\+json">(.*?)</script>',
                html, re.S):
            try:
                data = json.loads(m.group(1))
            except ValueError:
                continue
            items = data if isinstance(data, list) else [data]
            for it in items:
                if not isinstance(it, dict):
                    continue
                if str(it.get("identifier", "")) != hid:
                    continue
                if not info.name and it.get("name"):
                    info.name = str(it["name"]).strip()
                # ld가 제일 정확하다: 지역·설명·시설·평점·가격대·리뷰발췌.
                addr = it.get("address") or {}
                if isinstance(addr, dict) and addr.get("addressRegion"):
                    info.region = str(addr["addressRegion"]).strip()
                if not info.description and it.get("description"):
                    info.description = " ".join(
                        str(it["description"]).split())[:500]
                for a in (it.get("amenityFeature") or []):
                    if isinstance(a, dict) and a.get("name"):
                        nm = str(a["name"]).strip()
                        if nm and nm not in info.facilities:
                            info.facilities.append(nm)
                agg = it.get("aggregateRating") or {}
                if isinstance(agg, dict) and agg.get("ratingValue"):
                    rv = str(agg["ratingValue"]).strip()
                    rc = str(agg.get("reviewCount") or "").strip()
                    info.rating = f"{rv}점" + (f" ({rc}개)" if rc else "")
                if not info.price and it.get("priceRange"):
                    info.price = str(it["priceRange"]).strip()
                for r in (it.get("review") or [])[:5]:
                    if not isinstance(r, dict):
                        continue
                    body = " ".join(str(r.get("reviewBody") or "").split())
                    if len(body) >= 20 and body not in info.reviews:
                        info.reviews.append(body[:150])
                imgs = it.get("image") or []
                if isinstance(imgs, str):
                    imgs = [imgs]
                for p in imgs:
                    if isinstance(p, str) and p.strip():
                        images.append(StayImage(url=_abs(url, p), alt=""))
                break
            else:
                continue
            break
    # ld에 이어서 렌더된 갤러리도 합친다 (alt 확보용). dedupe가 정리한다.
    alts: list[str] = []
    alt_by_url: dict[str, str] = {}
    for img in soup.find_all("img"):
        # 렌더된 갤러리는 이 호텔 것이 확실해서 alt(시설명)까지 쓴다.
        # srcset은 가장 큰 것.
        src = img.get("src") or ""
        ss = img.get("srcset") or ""
        if ss:
            parts = [p.strip().split(" ")[0] for p in ss.split(",") if p.strip()]
            if parts:
                src = parts[-1]
        if not src or "withstatic.com" not in src:
            src = img.get("data-src") or img.get("data-original") or ""
        if "withstatic.com" not in src:
            continue
        full = _abs(url, src)
        alt = (img.get("alt") or "").strip()
        alt_by_url.setdefault(full, alt)
        images.append(StayImage(url=full, alt=alt))
        if alt and alt not in ("대표 사진",):
            alts.append(alt)
    # ld 이미지에 alt 입히기 (ld 블록은 alt가 없다)
    for im in images:
        if not im.alt and im.url in alt_by_url and alt_by_url[im.url]:
            im.alt = alt_by_url[im.url]
    # 공식 갤러리 + 리뷰 사진: {"title":"야외 수영장","image":"http://..."}.
    # ld 5장뿐인 페이지(58134 실측)도 여기서 90여 장이 나온다.
    # 단, 페이지에 다른 숙소 링크가 있으면 인근 숙소와 섞일 수 있어
    # 그때는 쓰지 않는다 (예전 "JSON 수백 URL" 제외 규칙의 조건부 버전).
    try:
        # 공유 URL(?productId=)도 자기 id로 본다. 예전엔 경로 정규식만 읽어
        # hid가 ""가 되고, 공유 페이지의 71893 링크가 '남의 숙소'로 잡혀
        # 공식 갤러리(pairs)를 통째로 건너뛰었다 (실측: 시설 라벨 0개).
        hid = _yeogi_hotel_id(url)
    except Exception:
        hid = ""
    try:
        foreign = {x for x in re.findall(r"domestic-accommodations/(\d+)", html)
                   if x != hid}
    except Exception:
        foreign = set()
    review_imgs: list[StayImage] = []
    if not foreign:
        for m in re.finditer(
                r'\{"title":"([^"]*)","image":"(https?://[^"]+)"\}', html):
            title = m.group(1).strip()
            u = m.group(2)
            if "goodchoice.kr" not in u and "withstatic.com" not in u:
                continue
            if title.startswith("@"):
                # 리뷰 사진 (작성자명 타이틀). 공식보다 뒤에 둔다.
                review_imgs.append(StayImage(url=u, alt="리뷰 사진"))
                continue
            # '전경'·'객실' 같은 분류 라벨은 시설명이 아니라 강조 후보가 아니다
            # (공유 페이지 실측: highlights가 ['전경','객실']로 채워져 대본
            #  근거가 비었다). 사진 alt로만 남긴다.
            alt = "" if title in ("일반", "대표 사진", "전경", "객실",
                                   "객실 사진", "숙소 전경", "외관") else title
            images.append(StayImage(url=u, alt=alt))
            if alt:
                alts.append(alt)
        for m in re.finditer(r'\{"id":\d+,"url":"(https?://[^"]+/irs/[^"]+)"\}',
                             html):
            review_imgs.append(StayImage(url=m.group(1), alt="리뷰 사진"))
    # 객실별 사진 (객실명 라벨). 이 페이지 객실이라 귀속 확실하다.
    try:
        for rm in _yeogi_rooms(html):
            label = rm["name"][:20]
            for u in rm["images"][:6]:
                images.append(StayImage(url=_abs(url, u), alt=label))
    except Exception:
        pass
    images.extend(review_imgs)
    # 후보는 40장까지 (모달 "17+" 같은 추가 사진을 후보에 올린다.
    # 슬롯 10장·분석 10장은 그대로라 비용은 안 늘고, 고르는 폭만 넓어진다)
    info.images = _dedupe_images(images)[:40]
    # 렌더된 갤러리가 2장 미만이면 대표 이미지(og:image, 이 페이지 것)를 보충.
    # JSON 속 수백 URL은 인근 숙소와 섞여 있어 쓰지 않는다.
    if len(info.images) < 2:
        ogi = soup.find("meta", property="og:image")
        if ogi and ogi.get("content") and "withstatic.com" in ogi["content"]:
            info.images = _dedupe_images(
                info.images + [StayImage(url=_abs(url, ogi["content"]),
                                         alt="대표 사진")])[:20]
    # alt가 시설명이라 강점 후보로 쓴다 ("야외 수영장" 등)
    seen: set[str] = set()
    for a in alts:
        if a not in seen:
            seen.add(a)
            info.highlights.append(a)
        if len(info.highlights) >= 6:
            break
    if not info.images:
        raise StayFetchError(StayFetchError.PARSE_FAILED,
                             "여기어때 사진 목록을 찾지 못했습니다.")
    return info


# ── 쿠팡트립 ──────────────────────────────────────────────────
def _parse_coupang(html: str, url: str) -> StayInfo:
    soup = BeautifulSoup(html, "html.parser")
    info = StayInfo(url=url, source="coupang", source_label="쿠팡트립")
    m = re.search(r'"productName"\s*:\s*"([^"]+)"', html)
    if m:
        info.name = m.group(1).strip()

    images: list[StayImage] = []
    # 1) 캐러셀 큰 이미지 (CSS background-image)
    for m in re.finditer(
            r'background-image:\s*url\((?:&quot;|"|&?#?0?;?)(//image\.coupangcdn\.com/[^)"\']+)',
            html):
        images.append(StayImage(url=_abs(url, m.group(1)), alt=""))
    # 1b) 일반 img 태그의 큰 이미지
    for img in soup.find_all("img"):
        src = img.get("src") or ""
        if "image.coupangcdn.com" in src and "travelSeller" in src:
            images.append(StayImage(url=_abs(url, src),
                                    alt=(img.get("alt") or "").strip()))
    # 2) 썸네일 (큰 게 없으면 폴백)
    if not images:
        for img in soup.find_all("img", class_="thumbnail-img"):
            src = img.get("src") or ""
            if "coupangcdn.com" in src:
                images.append(StayImage(url=_abs(url, src), alt=""))
    info.images = _dedupe_images(images)[:20]
    # 편의시설: facilities 블록들의 description (아이콘 라벨 = 시설명).
    # 예: [{"title":"객실 어메니티","facilities":[{"description":"TV",...}]}]
    for m in re.finditer(r'"facilities"\s*:\s*\[(.*?)\]', html):
        for d in re.finditer(r'"description"\s*:\s*"([^"]+)"', m.group(1)):
            nm = d.group(1).strip()
            if nm and nm not in info.facilities:
                info.facilities.append(nm)
    info.facilities = info.facilities[:12]
    if not info.name and not info.images:
        raise StayFetchError(StayFetchError.PARSE_FAILED,
                             "쿠팡 숙소 정보를 찾지 못했습니다.")
    return info


# ── 네이버호텔 ────────────────────────────────────────────────
def _naver_basic(html: str, url: str) -> tuple[str, list[StayImage]]:
    """__NEXT_DATA__ 속 DomesticHotelBasic 블록 → (숙소명, 소개, 사진, 시설).
    photos(대표) + pbpPhotos(추가)를 합친다. 둘 다 이 호텔 귀속이다."""
    name = ""
    overview = ""
    images: list[StayImage] = []
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
                  html, re.S)
    if not m:
        return name, overview, images, []
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return name, overview, images, []
    apollo = (((data.get("props") or {}).get("pageProps") or {})
              .get("apolloState") or {})
    for key, val in apollo.items():
        if not key.startswith("DomesticHotelBasic"):
            continue
        if not isinstance(val, dict):
            continue
        for nk in ("name", "hotelName", "lodgingName", "repName"):
            if val.get(nk):
                name = str(val[nk]).strip()
                break
        for p in (val.get("photos") or []) + (val.get("pbpPhotos") or []):
            if isinstance(p, str) and p.strip():
                images.append(StayImage(url=_abs(url, p), alt=""))
        # sellTitle·소개글
        if val.get("sellingTitle"):
            overview = str(val["sellingTitle"]).strip()
        if not overview and val.get("description"):
            overview = str(val["description"]).strip()
        break
    # 시설: apollo 어디든 facilities/amenities 리스트 (문자열 또는 name/title 딕셔너리)
    facilities: list[str] = []

    def _walk(o: object) -> None:
        if isinstance(o, dict):
            for k, v in o.items():
                if (k.lower() in ("facilities", "amenities", "services")
                        and isinstance(v, list)):
                    for it in v:
                        if isinstance(it, str) and it.strip():
                            s = it.strip()
                            if s not in facilities:
                                facilities.append(s)
                        elif isinstance(it, dict):
                            for nk in ("name", "title", "label"):
                                if it.get(nk):
                                    s = str(it[nk]).strip()
                                    if s and s not in facilities:
                                        facilities.append(s)
                                    break
                else:
                    _walk(v)
        elif isinstance(o, list):
            for x in o:
                _walk(x)

    _walk(data)
    return name, overview, _dedupe_images(images), facilities[:12]


def _naver_photo_url(url: str) -> str:
    """/domestic/123 → /domestic/123/photo (쿼리 유지)."""
    if "/photo" in urlparse(url).path:
        return url
    if "?" in url:
        base, qs = url.split("?", 1)
        return base.rstrip("/") + "/photo?" + qs
    return url.rstrip("/") + "/photo"


def _parse_naver(html: str, url: str) -> StayInfo:
    info = StayInfo(url=url, source="naver", source_label="네이버호텔")
    name, overview, images, facilities = _naver_basic(html, url)
    if name:
        info.name = name
    if overview:
        info.description = overview[:200]
    info.facilities = facilities
    info.images = _dedupe_images(images)[:20]
    # 사진 더보기 페이지 (같은 호텔 귀속 20여 장). 실패해도 본문 결과 유지.
    if len(info.images) < 20:
        try:
            sub = _get(_naver_photo_url(url), timeout=20)
            sname, soverview, simages, sfac = _naver_basic(sub, url)
            if not info.name and sname:
                info.name = sname
            if not info.description and soverview:
                info.description = soverview[:200]
            for f in sfac:
                if f not in info.facilities:
                    info.facilities.append(f)
            info.facilities = info.facilities[:12]
            info.images = _dedupe_images(info.images + simages)[:20]
        except StayFetchError:
            pass
    if not info.name:
        soup = BeautifulSoup(html, "html.parser")
        title = (soup.title.string or "") if soup.title else ""
        # "호텔 체크인 ..." 같은 접두어는 버리고 og:title 우선
        ogt = soup.find("meta", property="og:title")
        info.name = ((ogt.get("content") if ogt else "") or title).strip()[:60]
    if not info.images:
        soup = BeautifulSoup(html, "html.parser")
        ogi = soup.find("meta", property="og:image")
        if ogi and ogi.get("content"):
            info.images = [StayImage(url=_abs(url, ogi["content"]), alt="대표")]
    if not info.images:
        raise StayFetchError(StayFetchError.PARSE_FAILED,
                             "네이버 숙소 사진을 찾지 못했습니다.")
    return info


_PARSERS = (
    ("yeogi.com", _parse_yeogi),
    ("trip.coupang.com", _parse_coupang),
    ("coupang.com", _parse_coupang),
    ("hotels.naver.com", _parse_naver),
)


def detect_source(url: str) -> str:
    """도메인 → 소스 id. 모르면 ''."""
    host = urlparse(url or "").netloc.lower()
    for domain, _ in _PARSERS:
        if domain in host:
            for known in ("yeogi", "coupang", "naver"):
                if known in domain:
                    return known
    return ""


def _download_one(url: str, timeout: int = 15) -> Optional[bytes]:
    """이미지 1장 다운로드. 실패하면 None (이유는 호출자가 센다).

    download_first_images와 달리 낱개라서 url↔alt↔blob 대응이 안 어긋난다.
    """
    import requests as _rq
    try:
        r = _rq.get(url, headers=HEADERS, timeout=timeout)
        r.raise_for_status()
        ct = (r.headers.get("Content-Type") or "").lower()
        if not ct.startswith("image/"):
            return None
        if len(r.content) > 20 * 1024 * 1024:
            return None
        if len(r.content) < 2000:
            return None
        return bytes(r.content)
    except Exception:
        return None


def _dhash(blob: bytes) -> Optional[int]:
    """지각 해시 (dHash 64bit). CDN·사이즈만 다른 동일 사진을 잡는다.
    URL dedupe는 CDN이 다르면 못 잡아서(ld withstatic vs pairs goodchoice)
    후보에 같은 사진이 2줄로 나온다. 읽기에 실패하거나 단색이면 None."""
    try:
        from PIL import Image as _PI
        import io as _io
        with _PI.open(_io.BytesIO(blob)) as im:
            g = im.convert("L").resize((9, 8), _PI.BILINEAR)
            px = list(g.getdata())
        if len(set(px)) < 2:
            return None  # 단색은 지문이 안 된다 (오판 방지)
        h = 0
        for r in range(8):
            for c in range(8):
                h = (h << 1) | (1 if px[r * 9 + c] > px[r * 9 + c + 1]
                                else 0)
        return h
    except Exception:
        return None


def _hamming(a: int, b: int) -> int:
    try:
        return bin(a ^ b).count("1")
    except Exception:
        return 999


def dedupe_blobs(pairs):
    """[(im, blob)] → 중복 제거 후 ([(im, blob, md5)], deduped 수).
    순서 유지. md5 동일 + 지각해시 ≤3비트 제외.
    URL이 달라도(CDN·사이즈 변형) 같은 사진이면 한 장만 남긴다."""
    import hashlib as _hl
    seen_md5: set = set()
    seen_hash: list = []
    out: list = []
    deduped = 0
    for im, blob in pairs:
        md5 = _hl.md5(blob).hexdigest()
        if md5 in seen_md5:
            deduped += 1
            continue
        dh = _dhash(blob)
        if dh is not None and any(_hamming(dh, h) <= 3 for h in seen_hash):
            deduped += 1
            continue
        seen_md5.add(md5)
        if dh is not None:
            seen_hash.append(dh)
        out.append((im, blob, md5))
    return out, deduped


def fetch_stay(url: str, timeout: int = 25) -> StayInfo:
    """숙소 URL → 숙소 정보. 막히면 StayFetchError."""
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise StayFetchError(StayFetchError.UNSUPPORTED,
                             "http(s) 숙소 주소를 붙여넣으세요.")
    host = urlparse(url).netloc.lower()
    for domain, parser in _PARSERS:
        if domain in host:
            return parser(_get(url, timeout), url)
    raise StayFetchError(
        StayFetchError.UNSUPPORTED,
        "여기어때·쿠팡트립·네이버호텔 주소만 지원합니다. "
        "다른 곳은 사진을 직접 올려주세요.")
