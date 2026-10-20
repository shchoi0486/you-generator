"""회귀 테스트: 프롬프트 피사체 소실 + 자막 미번입 두 버그.

1) MODEL_FAMILY_MAP 폴백 → provider id가 legacy 'sd' 경로로 떨어져
   영어 보일러플레이트 우선 프롬프트가 FLUX에 실리던 문제.
2) _FLUX_SHOT_HEAD_PATTERN에 "wide establishing shot"이 없어 피사체가
   "of 산과 강"처럼 고아가 되던 문제.
3) 레시피 style_booster 하드코딩("steam rising", "8k")이 모든 씬에 주입되던 문제.
4) has_subtitle_input이 srt_path를 무시해 자막이 조용히 빠지던 문제.
"""
import sys
import pathlib
import subprocess
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

FAILED = []


def check(name, cond, detail=""):
    if cond:
        print(f"  PASS  {name}")
    else:
        print(f"  FAIL  {name}  {detail}")
        FAILED.append(name)


def main():
    from core import visual_engine as vs

    print("[1] provider id → 프롬프트 계열 매핑")
    for mid, want in [
        ("pollinations_flux", "flux"),
        ("pollinations_turbo", "turbo"),
        ("gemini_nano_banana_lite", "gemini"),
        ("pollinations_nanobanana", "gemini"),
        ("flux", "flux"),
    ]:
        got = vs.resolve_model_family(mid)
        check(f"{mid} → {want}", got == want, f"got={got}")

    print("[2] 미등록 id가 조용히 legacy 'sd'로 떨어지지 않는다")
    got = vs.resolve_model_family("some_new_provider_v2")
    check("미등록 id → flux", got == "flux", f"got={got}")

    print("[3] 프롬프트가 피사체를 보존한다")
    p = vs.refine_ai_prompt(
        "a bubbling bowl of kimchi stew, steam rising", "깊은 맛 김치찌개",
        model="pollinations_flux", category="recipe")
    check("피사체 'kimchi stew' 유지", "kimchi stew" in p, p)
    check("구버전 보일러플레이트 아님",
          not p.lower().startswith("high quality b-roll footage"), p[:60])

    print("[4] 샷 헤드가 고아로 남지 않는다")
    p = vs.refine_ai_prompt(
        "wide establishing shot of 산과 강, natural daily life, purely scenic view",
        "산과 강이 보이는 풍경",
        model="pollinations_flux", category="recipe")
    check("'wide establishing shot of 산과 강' 유지",
          "wide establishing shot of 산과 강" in p, p)
    check("고아 'of,' 없음", "of," not in p, p)

    print("[5] 한글이영문으로 번역된다 (조사 붙은 단어 포함)")
    check("mountain/river 번역", "mountain" in p and "river" in p, p)

    print("[6] 레시피 보스터가 피사체를 덮지 않는다")
    p2 = vs.refine_ai_prompt(
        "close-up of a steaming bowl of gukbap", "국밥",
        model="pollinations_flux", category="recipe")
    check("'close-up of a steaming bowl of gukbap' 유지",
          "close-up of a steaming bowl of gukbap" in p2, p2)
    check("booster가 '8k' 주입 안 함", "8k" not in p2.lower(), p2)

    print("[7] 장식 꼬리 중복 없음")
    check("'natural light' 1회 이하",
          p.lower().count("natural light") <= 1, f"count={p.lower().count('natural light')}")

    print("[8] 단어 캡 준수")
    for model, cap in [("pollinations_flux", 60), ("pollinations_turbo", 40)]:
        pp = vs.refine_ai_prompt(
            "a bubbling bowl of kimchi stew with fresh cabbage and pork, "
            "steam rising, served in a stone bowl on a wooden table, "
            "close-up, shallow depth of field, warm natural light",
            "김치찌개", model=model, category="recipe")
        check(f"{model} ≤ {cap}단어", len(pp.split()) <= cap, f"{len(pp.split())}단어")

    print("[9] 자막이 실제로烧入된다 (srt_path만 전달)")
    ok, detail = run_subtitle_render_check()
    check("srt_path만으로 자막 렌더됨", ok, detail)

    print()
    if FAILED:
        print(f"FAILED {len(FAILED)}: {FAILED}")
        return 1
    print("all prompt/subtitle regression checks passed")
    return 0


def run_subtitle_render_check():
    """2초짜리 흰 배경 + 검정 자막을 렌더하고, 어두운 픽셀(자막)이 생겼는지 확인."""
    try:
        import numpy as np
        from PIL import Image
        from core.video_editor import assemble_final_video

        tmp = pathlib.Path(tempfile.mkdtemp(prefix="subcheck_"))
        img = tmp / "bg.png"
        Image.new("RGB", (640, 360), (255, 255, 255)).save(img)
        aud = tmp / "a.wav"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i",
             "anullsrc=r=44100:cl=stereo", "-t", "2", str(aud)],
            check=True, capture_output=True)
        srt = tmp / "a.srt"
        srt.write_text(
            "1\n00:00:00,200 --> 00:00:01,800\nZZSUBTITLETEXTZZ\n\n",
            encoding="utf-8")
        out = tmp / "o.mp4"
        assemble_final_video(str(aud), str(srt), [str(img)], str(out))
        frame = tmp / "f.png"
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(out), "-ss", "1.0", "-frames:v", "1",
             str(frame)], check=True, capture_output=True)
        arr = np.asarray(Image.open(frame).convert("L"))
        dark_ratio = float((arr < 100).mean())
        return dark_ratio > 0.0005, f"어두운 픽셀 비율={dark_ratio:.5f}"
    except Exception as exc:  # noqa
        return False, f"예외: {exc}"


if __name__ == "__main__":
    sys.exit(main())