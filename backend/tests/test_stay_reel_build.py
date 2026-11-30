"""릴스 조립 end-to-end — AI 컷 크롭·Ken Burns·자막·xfade 실제 렌더 (작은 해상도).

v2와 같은 조립 순서가 실제로 돌아가는지 확인한다.
  1컷 AI(하단 아티팩트 밴드 크롭) + 2~3컷 Ken Burns → 9:16 합본
"""
import pathlib
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import stay_reel as sr  # noqa: E402
from core import stay_narration as sn  # noqa: E402


def photo(path):
    w, h = 640, 960
    arr = np.zeros((h, w, 3), np.uint8)
    arr[:, :] = (64, 88, 112)
    arr[: h // 3, w // 2:] = (236, 242, 250)
    arr[int(h * 0.7):, :] = (118, 96, 74)
    Image.fromarray(arr).save(path, quality=95)
    return path


def green_clip_with_band(path):
    """움직이는 화면 + 하단 10%에 흰 밴드 (AI 생성 아티팩트 흉내).

    단색 화면은 압축돼 파일이 수 KB라 '빈 파일' 가드에 걸린다 → testsrc2.
    """
    subprocess.run([sn.ffmpeg_exe(), "-y", "-f", "lavfi", "-i",
                    "testsrc2=s=360x640:d=1.6:r=24",
                    "-vf", "drawbox=x=0:y=576:w=360:h=64:color=white:t=fill",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", path],
                   check=True, capture_output=True)
    assert pathlib.Path(path).stat().st_size > 20_000, pathlib.Path(path).stat().st_size
    return path


def frame_bottom_mean(video, count=1):
    """첫 프레임의 하단 3% 평균 밝기 (흰 밴드가 남았는지)."""
    tmp = video + ".png"
    subprocess.run([sn.ffmpeg_exe(), "-y", "-i", video, "-frames:v", str(count),
                    "-vf", "crop=iw:ih*0.03:0:ih*0.97", tmp],
                   check=True, capture_output=True)
    arr = np.asarray(Image.open(tmp).convert("L")).astype(np.float32)
    pathlib.Path(tmp).unlink(missing_ok=True)
    return float(arr.mean())


with tempfile.TemporaryDirectory() as td:
    p1 = photo(f"{td}/p1.jpg")
    p2 = photo(f"{td}/p2.jpg")
    p3 = photo(f"{td}/p3.jpg")
    ai = green_clip_with_band(f"{td}/ai.mp4")

    cuts = [
        {"key": "hook", "image": p1, "ai": ai, "ai_cb": 0.12, "ai_ss": 0.0,
         "dur": 1.6, "style": "hook", "cx": 0.5, "cy": 0.5, "wf": 0.46,
         "title": ["바다 앞 리조트인데", [("10만원대", "accent")]],
         "sub": ["모래사장까지 도보 1분"]},
        {"key": "bath", "image": p2, "dur": 1.4, "effect": "pan_lr",
         "title": ["욕조에 물 받으면", [("눈앞이 바다", "accent")]],
         "sub": ["창가 욕조 있는 객실"]},
        {"key": "cta", "image": p3, "dur": 1.4, "style": "cta",
         "title": [[("이 뷰에 ", "white"), ("이 가격", "accent")], "어딘지 궁금하면"],
         "sub": ["댓글에 '파도' 남겨주세요"]},
    ]
    res = sr.build_reel(cuts, out_dir=f"{td}/out", ratio="9:16",
                        name="t", size=(360, 640), use_audio=False)
    print({k: res[k] for k in ("video", "silent", "total", "kinds")})
    assert len(res["clips"]) == 3 and all(pathlib.Path(c).exists()
                                          for c in res["clips"])
    assert res["kinds"][0].startswith("ai"), res["kinds"]
    assert res["kinds"][1] == "kenburns"
    assert pathlib.Path(res["video"]).exists()
    dur = sn.probe_duration(res["video"])
    print("duration", round(dur, 2), "expected", res["total"])
    assert abs(dur - res["total"]) < 0.35, (dur, res["total"])

    # 해상도
    r = subprocess.run([sn.ffmpeg_exe(), "-hide_banner", "-i", res["video"]],
                       capture_output=True, text=True)
    assert "360x640" in r.stderr, r.stderr[:400]
    print("PASS: 3컷 9:16 합본 (AI+KenBurns, 길이·해상도)")

    # AI 컷 하단 아티팩트 밴드가 잘렸는지: 첫 프레임 하단이 흰색이 아니어야
    bm = frame_bottom_mean(res["clips"][0])
    print("AI 컷 하단 3% 평균:", round(bm, 1))
    assert bm < 200, bm
    print("PASS: AI 클립 하단 생성 밴드 크롭")

    # 자막 위치 감사 (v3 soft): 9:16은 38% 중심 → 잉크 상단 ~37%
    print(res["subtitle_audit"])
    assert abs(res["subtitle_audit"][0]["y_pct"] - 36.6) < 3.0, res["subtitle_audit"]
    assert abs(res["subtitle_audit"][1]["y_pct"] - 36.6) < 3.0, res["subtitle_audit"]
    assert res["subtitle_style"] == "soft" and res["output_format"] == "reel"
    print("PASS: v3 자막 위치 (실렌더, soft)")

    # 훅 컷 자동 교체: 1번(외관·항공) 대신 2번(통창 오션뷰)이 맨 앞으로
    hooked = sr.build_reel(
        [dict(cuts[0], shot_ko="리조트 항공 전경"),
         dict(cuts[1], shot_ko="창가 욕조 통창 오션뷰"),
         dict(cuts[2], shot_ko="거실 소파")],
        out_dir=f"{td}/outhook", name="h", size=(180, 320), use_audio=False,
        use_ai=False)
    print("hook_plan:", hooked["hook_plan"])
    assert hooked["hook_plan"]["moved"] is True
    assert hooked["hook_plan"]["order"][0] == 1
    assert hooked["cut_keys"][0] == "bath", hooked["cut_keys"]
    assert hooked["cut_keys"][1] == "hook", hooked["cut_keys"]
    assert hooked["clips"][0].endswith("clip_01.mp4")
    assert abs(hooked["subtitle_audit"][0]["y_pct"] - 36.6) < 3.0
    print("PASS: 첫 1초 컷을 최상급 뷰로 교체")

    # 훅 가격 경고: '평일 16만원'은 잡고 '10만원대'는 통과
    assert res["hook_warnings"] == [], res["hook_warnings"]
    bad = sr.build_reel(
        [dict(cuts[0], title=["평일 16만원 리조트"]), cuts[1]],
        out_dir=f"{td}/out2", name="b", size=(180, 320), use_audio=False)
    print("hook_warnings:", bad["hook_warnings"])
    assert bad["hook_warnings"] and "평일" in bad["hook_warnings"][0]["hits"]
    print("PASS: 훅 요일·정확금액 경고")

    # 4:5 조립도 같은 경로로 (캐러셀 1번 영상)
    r45 = sr.build_reel(cuts[:2], out_dir=f"{td}/out45", ratio="4:5",
                        name="c", size=(360, 450), use_audio=False)
    rr = subprocess.run([sn.ffmpeg_exe(), "-hide_banner", "-i", r45["video"]],
                        capture_output=True, text=True)
    assert "360x450" in rr.stderr
    assert abs(r45["subtitle_audit"][0]["y_pct"] - 32.2) < 3.0, r45["subtitle_audit"]
    print("PASS: 4:5 조립")
