"""숙소 파서 검증 — 사용자 제공 실물 HTML 조각(오프라인, 결정적)."""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import stay_parser as sp  # noqa: E402

YEOGI = """
<html><head><title>세인트존스 호텔, 강릉 - 여기어때</title></head><body>
<figure aria-label="세인트존스 호텔 대표 이미지"><ul>
<li><div><img alt="대표 사진" src="https://image.withstatic.com/295/32/102/6f52bd9340b54ae8bc413e18ec7259e0.png?width=1280"></div></li>
<li><div><img alt="야외 수영장" src="https://image.withstatic.com/326/56/151/24a587664afa4b7080795c14b41c50a6.jpg?width=1280"></div></li>
<li><div><img alt="야외 수영장" src="https://image.withstatic.com/364/121/400/20ca821de6de43159151f68211c8f4de.jpg"></div></li>
</ul></figure></body></html>
"""

COUPANG = """
<html><head><title>쿠팡!</title><script>var x = {"productName":"경상리조트[오션뷰]"};</script></head><body>
<div class="travel-carousel-container"><div class="carousel-image" style="height: 512px; background-image: url(&quot;//image.coupangcdn.com/image/travelSeller/resort/A00879225/3d61eece.jpg&quot;);"></div>
<ul class="thumbnails"><li><img src="//thumbnail.coupangcdn.com/thumbnails/remote/400x200/image/travelSeller/resort/A00879225/feb943aa.jpg" class="thumbnail-img"></li></ul></div>
<script>var f = [{"title":"객실 어메니티","facilities":[{"description":"TV","path":"//x.svg"},{"description":"와이파이","path":"//y.svg"}]}];</script>
</body></html>
"""

NAVER = """
<html><head><title>호텔 체크인</title>
<meta property="og:title" content="강릉 세인트존스 호텔">
<meta property="og:image" content="https://ldb-phinf.pstatic.net/20260403_219/abc.jpg">
<script id="__NEXT_DATA__" type="application/json">
{"props":{"pageProps":{"apolloState":{"DomesticHotelBasic:348137028":{"name":"세인트존스 호텔","photos":["https://ldb-phinf.pstatic.net/20260403_219/abc.jpg","https://ldb-phinf.pstatic.net/20260127_254/def.jpg"]}}}}}
</script></head><body></body></html>
"""

U = "https://www.yeogi.com/domestic-accommodations/48951"
out = sp._parse_yeogi(YEOGI, U)
assert out.name == "세인트존스 호텔", out.name
assert len(out.images) == 3, len(out.images)
assert "야외 수영장" in out.highlights, out.highlights
assert out.source == "yeogi"
print("yeogi OK:", out.name, len(out.images), "장,", out.highlights)

U2 = "https://trip.coupang.com/tp/products/1"
out2 = sp._parse_coupang(COUPANG, U2)
assert "리조트" in out2.name, out2.name
assert out2.images and out2.images[0].url.startswith("https://"), out2.images
assert out2.source == "coupang"
assert out2.facilities == ["TV", "와이파이"], out2.facilities
print("coupang OK:", out2.name, len(out2.images), "장")

U3 = "https://hotels.naver.com/x"
out3 = sp._parse_naver(NAVER, U3)
assert out3.name == "세인트존스 호텔", out3.name
assert len(out3.images) == 2, len(out3.images)
assert out3.source == "naver"
print("naver OK:", out3.name, len(out3.images), "장")

assert sp.detect_source(U) == "yeogi"
assert sp.detect_source(U2) == "coupang"
assert sp.detect_source(U3) == "naver"
assert sp.detect_source("https://example.com/x") == ""
try:
    sp.fetch_stay("https://example.com/x")
    raise AssertionError("미지원 통과됨")
except sp.StayFetchError as e:
    assert e.reason == sp.StayFetchError.UNSUPPORTED
print("PASS: 숙소 파서 3종 정상")

# ld+json 귀속: id 일치 블록만 쓰고, 다른 호텔 블록은 무시
YEOGI_LD = """
<html><head><title>숙소 페이지 - 여기어때</title>
<meta property="og:image" content="https://image.withstatic.com/999/1/1/og.jpg">
<script type="application/ld+json">{"@type":"Hotel","identifier":"111","name":"옆집 호텔","image":["https://image.withstatic.com/111/1/1/other.jpg"]}</script>
<script type="application/ld+json">{"@type":"Hotel","identifier":"48951","name":"세인트존스 호텔","image":["https://image.withstatic.com/295/32/102/a.png","https://image.withstatic.com/326/56/151/b.jpg"],"amenityFeature":[{"@type":"LocationFeatureSpecification","name":"야외 수영장","value":true},{"@type":"LocationFeatureSpecification","name":"사우나","value":true}],"aggregateRating":{"@type":"AggregateRating","ratingValue":"9.2","reviewCount":"11924"},"priceRange":"100,000원 - 600,000원","address":{"@type":"PostalAddress","addressRegion":"강릉","addressCountry":"KR"},"review":[{"@type":"Review","reviewBody":"바다 전망이 정말 좋았고 수영장도 깨끗했습니다. 직원분들도 친절해요."}]}</script>
</head><body>
<img alt="야외 수영장" src="https://image.withstatic.com/326/56/151/b.jpg?width=1280">
</body></html>
"""
out_ld = sp._parse_yeogi(
    YEOGI_LD, "https://www.yeogi.com/domestic-accommodations/48951")
urls = [i.url for i in out_ld.images]
assert any("295/32/102/a.png" in u for u in urls), urls
assert not any("/111/1/1/" in u for u in urls), f"남의 호텔 사진 혼입: {urls}"
b_img = [i for i in out_ld.images if "326/56/151" in i.url][0]
assert b_img.alt == "야외 수영장", b_img.alt
# ld 풍부값: 시설·평점·가격대·지역·리뷰발췌
assert out_ld.facilities == ["야외 수영장", "사우나"], out_ld.facilities
assert out_ld.rating == "9.2점 (11924개)", out_ld.rating
assert out_ld.price.startswith("100,000원"), out_ld.price
assert out_ld.region == "강릉", out_ld.region
assert len(out_ld.reviews) == 1 and "바다 전망" in out_ld.reviews[0], out_ld.reviews
print("PASS: ld+json 호텔 귀속 정상")

# 공식 갤러리 pairs: 다른 숙소 링크가 없으면 전부 이 호텔 것
YEOGI_PAIRS = """
<html><head><title>풀빌라 - 여기어때</title></head><body>
<script>var g = {"images":[{"title":"야외 수영장","image":"http://image.goodchoice.kr/affiliate/2025/a.jpg"},{"title":"일반","image":"http://image.goodchoice.kr/affiliate/2025/b.jpg"},{"title":"@user1","image":"http://image.goodchoice.kr/affiliate/2025/c.jpg"}]};</script>
<script>var r = {"images":[{"id":1,"url":"https://image.withstatic.com/irs/2026/10/d.jpg"}]};</script>
<a href="https://www.yeogi.com/domestic-accommodations/58134">이 숙소</a>
</body></html>
"""
out_p = sp._parse_yeogi(
    YEOGI_PAIRS, "https://www.yeogi.com/domestic-accommodations/58134")
assert len(out_p.images) == 4, [i.url for i in out_p.images]
assert out_p.images[0].alt == "야외 수영장", out_p.images[0].alt
assert out_p.images[-1].alt == "리뷰 사진", out_p.images[-1].alt
assert "야외 수영장" in out_p.highlights, out_p.highlights
assert "일반" not in out_p.highlights, out_p.highlights
print("PASS: 공식 갤러리 pairs 정상")

# 다른 숙소 링크가 있으면 pairs 무시 (혼입 방지)
YEOGI_FOREIGN = YEOGI_PAIRS.replace(
    "domestic-accommodations/58134\">이 숙소",
    "domestic-accommodations/58134\">이 숙소</a><a href=\"https://www.yeogi.com/domestic-accommodations/999\">옆집</a>")
try:
    out_f = sp._parse_yeogi(
        YEOGI_FOREIGN,
        "https://www.yeogi.com/domestic-accommodations/58134")
    assert len(out_f.images) == 0 or all(
        "affiliate" not in i.url and "/irs/" not in i.url
        for i in out_f.images), [i.url for i in out_f.images]
    print("PASS: 타숙소 혼입 방지 정상")
except sp.StayFetchError:
    print("PASS: 타숙소 혼입 방지 정상 (사진 0 → 에러)")
from core.stay_parser import _yeogi_rooms
ROOMS_HTML = ('{"rooms":[{"type":"X","id":1,"name":"슈페리어 더블",'
              '"images":[{"image":"http://image.goodchoice.kr/a.jpg"},'
              '{"image":"http://image.goodchoice.kr/b.jpg"}]},'
              '{"rooms":[2,3]}]}')
_rooms = _yeogi_rooms(ROOMS_HTML)
assert len(_rooms) == 1 and _rooms[0]["name"] == "슈페리어 더블", _rooms
assert _rooms[0]["images"] == ["http://image.goodchoice.kr/a.jpg",
                               "http://image.goodchoice.kr/b.jpg"]
print("PASS: 객실 사진 귀속 정상")

# 네이버 photos + pbpPhotos 합병 (이름 키가 없어도 사진은 온다)
from core.stay_parser import _naver_basic, _naver_photo_url
NAV = {"props": {"pageProps": {"apolloState": {
    "DomesticHotelBasic:1": {
        "photos": ["https://ldb-phinf.pstatic.net/a.jpg"],
        "pbpPhotos": ["https://ldb-phinf.pstatic.net/b.jpg",
                      "https://ldb-phinf.pstatic.net/a.jpg"]},
}}}}
import json as _json
html_nav = ('<html><head><script id="__NEXT_DATA__" type="application/json">'
            + _json.dumps(NAV) + '</script></head></html>')
_nm, _ov, _ims, _fac = _naver_basic(html_nav, "https://hotels.naver.com/x")
assert [i.url for i in _ims] == ["https://ldb-phinf.pstatic.net/a.jpg",
                                 "https://ldb-phinf.pstatic.net/b.jpg"], \
    [i.url for i in _ims]
assert _naver_photo_url("https://hotels.naver.com/x/1?a=1") == \
    "https://hotels.naver.com/x/1/photo?a=1"
assert _naver_photo_url("https://hotels.naver.com/x/1/photo?a=1") == \
    "https://hotels.naver.com/x/1/photo?a=1"
print("PASS: 네이버 사진 합병 + photo URL 정상")

# 크롤 즉시 분석 (LLM 없이 폼 채움, confidence low 고정)
from core.travel_lab import compose_analysis_from_stay
from core.stay_parser import StayInfo

a1 = compose_analysis_from_stay(StayInfo(
    name="여수 웨스트힐스 프라이빗 풀빌라", region="여수",
    highlights=["야외 수영장", "오션뷰"]))
assert a1["accomm_type"] == "풀빌라", a1
assert a1["region"] == "여수"
assert a1["facility"].startswith("야외 수영장"), a1
assert a1["confidence"] == "low" and a1["source"] == "crawl"
assert a1["mood"] == "" and a1["target"] == ""

a1b = compose_analysis_from_stay(StayInfo(
    name="강릉 세인트존스 호텔",
    facilities=["야외 수영장", "사우나", "피트니스"],
    rating="9.2점 (11924개)",
    reviews=["바다 전망이 정말 좋았고 수영장도 깨끗했습니다."]))
assert a1b["facility"].startswith("야외 수영장"), a1b
assert a1b["highlights"] == ["야외 수영장", "사우나", "피트니스"], a1b
assert a1b["rating"] == "9.2점 (11924개)", a1b
assert len(a1b["reviews"]) == 1, a1b

a2 = compose_analysis_from_stay(StayInfo(name="강릉 세인트존스 호텔"))
assert a2["accomm_type"] == "호텔", a2
assert a2["highlights"] == [] and a2["facility"] == ""

a3 = compose_analysis_from_stay(StayInfo())
assert a3["accomm_type"] == "" and a3["confidence"] == "low"
print("PASS: 크롤 즉시 분석 정상")
