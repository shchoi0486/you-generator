"""4:5 캐러셀 세트 검증 — 사진 카드 4장 + CTA 카드 + 비노출 점검 (실렌더)."""
import pathlib
import sys
import tempfile

import numpy as np
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import stay_carousel as sc  # noqa: E402


def photo(path, base=(70, 90, 110), window=(235, 240, 248)):
    w, h = 900, 1200
    arr = np.zeros((h, w, 3), np.uint8)
    arr[:, :] = base
    arr[: h // 3, w // 2:] = window
    arr[int(h * 0.7):, :] = (120, 100, 80)
    Image.fromarray(arr).save(path, quality=95)
    return path


with tempfile.TemporaryDirectory() as td:
    p1 = photo(f"{td}/a.jpg")
    p2 = photo(f"{td}/b.jpg", base=(60, 80, 100))
    p3 = photo(f"{td}/c.jpg", base=(80, 100, 120))

    slides = [
        {"image": p1, "eyebrow": "오션뷰 객실",
         "title": [("침대에 누워서도 |오션뷰|", True)], "sub": "전 객실이 바다 쪽이에요"},
        {"image": p2, "eyebrow": "창가 욕조",
         "title": [("물 받아 놓고 |바다| 보기", True)], "sub": "창가 욕조 있는 객실도 있어요"},
        {"image": p3, "eyebrow": "조식당",
         "title": [("여기도 |통창 오션뷰|", True)], "sub": "2층 조식당 · 07:00~10:00"},
    ]
    cta = {"brand": "S T A Y   S E R I E S", "lines": ("어디인지", "궁금하면"),
           "keyword": "'파도'", "sub": "댓글에 남겨주세요",
           "footnote": "숙소 링크는 DM으로 보내드려요"}
    res = sc.build_carousel(slides, f"{td}/out", cta=cta,
                             hide=["르네블루", "쏠비치", "고성"])
    print("files:", [pathlib.Path(f).name for f in res["files"]], "leaks:", res["leaks"])
    assert res["count"] == 4, res
    assert res["leaks"] == [], res["leaks"]
    for f in res["files"]:
        im = Image.open(f)
        assert im.size == (1080, 1350), (f, im.size)
        # 아이보리 CTA 카드와 사진 카드 모두 '빈 흰 카드'가 아니다
        arr = np.asarray(im.convert("L"))
        assert arr.std() > 8, (f, arr.std())
    print("PASS: 4:5 카드 4장 (사진 3 + CTA) 생성")

    # 금지어 점검: 숙소명을 넣으면 잡아낸다
    bad = sc.build_carousel(
        [dict(slides[0], eyebrow="르네블루 오션뷰")], f"{td}/bad",
        cta=dict(cta, sub="고성 숙소 안내"), hide=["르네블루", "고성"])
    print("leaks(bad):", bad["leaks"])
    assert len(bad["leaks"]) >= 2, bad["leaks"]
    print("PASS: 숙소명·지역 비노출 점검")

    # CTA 카드는 키워드 배지가 실제로 그려진다 (노란 픽셀 존재)
    cta_img = np.asarray(Image.open(res["files"][-1]).convert("RGB"))
    yellow = ((cta_img[..., 0] > 230) & (cta_img[..., 1] > 200) &
              (cta_img[..., 2] < 190)).sum()
    print("accent 픽셀:", int(yellow))
    assert yellow > 5000, yellow
    print("PASS: CTA 키워드 배지")

    # 몽타주(검증 시트)
    m = sc.montage(res["files"], f"{td}/montage.jpg")
    assert pathlib.Path(m).stat().st_size > 10_000
    print("PASS: 몽타주")

    # 1번 영상(4:5)까지 세트로
    from core import stay_reel as sr
    cuts = [{"image": p1, "style": "hook", "dur": 1.2,
             "title": ["바다 앞 리조트", [("10만원대", "accent")]]},
            {"image": p2, "dur": 1.2, "title": ["창가 욕조", [("오션뷰", "accent")]]}]
    st = sc.build_carousel_set(cuts, out_dir=f"{td}/set", slides=slides[:2],
                               cta=cta, name="cs", make_video=True,
                               reel_kw={"use_audio": False, "use_ai": False})
    assert st["video"] and pathlib.Path(st["video"]).exists(), st
    assert st["all"][0] == st["video"]
    assert len(st["files"]) == 3
    assert abs(st["subtitle_audit"][0]["y_pct"] - 32.2) < 3.0, st["subtitle_audit"]
    print("PASS: 1번 영상(4:5) + 카드 세트:", [pathlib.Path(f).name for f in st["all"]])

    # v3 CTA 기본값은 특정 키워드를 요구하지 않는다 (아무 댓글이나)
    p = sc.cta_card(f"{td}/cta_default.jpg")
    assert p and pathlib.Path(p).exists()
    print("PASS: CTA 카드 기본값 (키워드 요구 없이 렌더)")
