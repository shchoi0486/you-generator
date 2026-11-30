"""여기어때 공유 URL(?productId=) 파싱 검증 — 오프라인 고정 HTML.

공유 페이지 특징(르네블루 71893 실측):
  · <title>·ld+json 이 없다 → 이름·지역·시설·평점·가격이 비어 나왔다
  · __NEXT_DATA__.props.pageProps.accommodationInfo 에 상품 JSON이 들어 있다
  · 사진은 meta.images / newImages (+ 공식 갤러리 pairs)에 title 라벨과 함께
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import stay_parser as sp  # noqa: E402

SHARE_URL = ("https://www.yeogi.com/dynamic/products/share"
             "?type=domestic&productId=71893")
DETAIL_URL = "https://www.yeogi.com/domestic-accommodations/71893"

# ── id 인식: 경로형·공유형·그 외 ──────────────────────────────
assert sp._yeogi_hotel_id(DETAIL_URL) == "71893"
assert sp._yeogi_hotel_id(SHARE_URL) == "71893"
assert sp._yeogi_hotel_id(SHARE_URL + "&utm_source=share") == "71893"
assert sp._yeogi_hotel_id("https://www.yeogi.com/dynamic/products/share?type=domestic") == ""
assert sp._yeogi_hotel_id("https://www.yeogi.com/x?productId=abc") == ""
print("PASS: 공유 URL productId 인식")

NEXT = {
    "props": {"pageProps": {"accommodationInfo": {
        "meta": {
            "id": 71893, "name": "르네블루 바이 쏠비치", "grade": "특1급 S1",
            "review": {"rate": 9.5, "count": 1248},
            "images": [
                {"title": "대표 사진", "image": "http://image.goodchoice.kr/a.jpg"},
                {"title": "객실", "image": "http://image.goodchoice.kr/b.jpg"},
                {"title": "레스토랑", "image": "http://image.goodchoice.kr/c.jpg"},
            ],
            "newImages": [{"title": "라운지", "image": "http://image.goodchoice.kr/d.jpg"}],
        },
        "breadcrumbAddress": {"appendix": {"display": {"siDo": "강원", "siGunGu": "고성"}}},
        "lowestPrice": {"lowestPrice": 185000},
        "integratedFacilityInfo": {
            "popularItems": [{"name": "조식"}, {"name": "주차장"}],
            "majorCategories": [{"categoryName": "건강 & 웰니스",
                                 "items": [{"name": "피트니스센터"}, {"name": "조식"}]}],
        },
    }}}
}

HTML = f"""
<html><head>
<meta property="og:description" content="동해의 빛, 동해의 푸름">
<script id="__NEXT_DATA__" type="application/json">{json.dumps(NEXT, ensure_ascii=False)}</script>
</head><body>
<script>var g = {{"images":[{{"title":"레스토랑","image":"http://image.goodchoice.kr/e.jpg"}},
{{"title":"@user1","image":"http://image.goodchoice.kr/irs/f.jpg"}}]}};</script>
<a href="https://www.yeogi.com/domestic-accommodations/71893">이 숙소</a>
</body></html>
"""

block = sp._yeogi_share_block(HTML)
assert block["id"] == "71893", block
assert block["name"] == "르네블루 바이 쏠비치", block
assert block["region"] == "강원·고성", block
assert block["grade"] == "특1급", block          # 등급 코드(S1) 제거
assert block["rating"] == "9.5점 (1248개)", block
assert block["price"] == "185,000원~", block
assert block["facilities"] == ["조식", "주차장", "피트니스센터"], block
assert [i["url"] for i in block["images"]] == [
    "http://image.goodchoice.kr/a.jpg",
    "http://image.goodchoice.kr/b.jpg",
    "http://image.goodchoice.kr/c.jpg",
    "http://image.goodchoice.kr/d.jpg"], block
assert block["images"][0]["alt"] == ""       # '대표 사진'은 강조 후보가 아니다
assert block["images"][2]["alt"] == "레스토랑"
print("PASS: __NEXT_DATA__ 상품 JSON → 이름·지역·시설·평점·가격")

info = sp._parse_yeogi(HTML, SHARE_URL)
assert info.name == "르네블루 바이 쏠비치", info.name
assert info.region == "강원·고성", info.region
assert info.rating == "9.5점 (1248개)", info.rating
assert info.price == "185,000원~", info.price
assert info.grade == "특1급", info.grade
assert info.facilities[0] == "조식", info.facilities
assert info.description.startswith("동해의 빛"), info.description
urls = [i.url for i in info.images]
assert any("/a.jpg" in u for u in urls), urls        # 대표 사진
assert any("/e.jpg" in u for u in urls), urls        # 공식 갤러리(pairs)
assert any("/irs/f.jpg" in u for u in urls), urls    # 리뷰 사진
# 분류 라벨('객실')은 강조 후보에 넣지 않는다
assert "객실" not in info.highlights, info.highlights
assert "레스토랑" in info.highlights, info.highlights
print("PASS: 공유 URL → 이름·가격·시설·사진 채움 (강조 라벨 정리)")

# ── id가 다르면 남의 상품 JSON을 쓰지 않는다 ──────────────────
other = json.loads(json.dumps(NEXT))
other["props"]["pageProps"]["accommodationInfo"]["meta"]["id"] = 111
other["props"]["pageProps"]["accommodationInfo"]["meta"]["name"] = "옆집 호텔"
html_other = HTML.replace(json.dumps(NEXT, ensure_ascii=False),
                          json.dumps(other, ensure_ascii=False))
try:
    out_other = sp._parse_yeogi(html_other, SHARE_URL)
    assert out_other.name != "옆집 호텔", out_other.name
    print("PASS: 타 상품 JSON 혼입 방지")
except sp.StayFetchError:
    print("PASS: 타 상품 JSON 혼입 방지 (사진 0 → 에러)")
