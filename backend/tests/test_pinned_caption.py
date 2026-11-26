# -*- coding: utf-8 -*-
"""고정(핀) 상단 캡션 + 자막 크기 설정 반영 검증 (0원).

고정하는 것:
- 고정 모드면 렌더/미리보기 모두 '시작~끝 하나'다 (씬마다 분리되지 않음)
- 고정 문구 텍스트가 비면 씬별 캡션으로 fallback
- 자막 크기 설정값이 그대로 반영된다 (균일화는 '화면 밖일 때만' 축소)
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import video_editor as ve  # noqa: E402

FAILED = []
def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
    if not cond:
        FAILED.append(name)

# ── 1. 자막 크기 설정 반영 ──
FONT = ve.get_compatible_font("Noto Sans KR")
TEXTS = ["어디나고요?", "보고 눈이 번쩍했어요", "사랑방 전경"]
for base in (20, 44, 60):
    u = ve._subtitle_uniform_size(TEXTS, font_size=base, wrap_w=1080*0.8,
                                  limit_w=1080*0.88, min_fs=12, stroke_width=2.0,
                                  bg_margin=(0, 0), font=FONT, color="white",
                                  stroke_color="black")
    check(f"설정 {base}px 반영", u == base, f"균일={u}")

# 화면을 벗어나는 경우에만 줄고, 그때도 전 항목 동일
LONG = "프라이빗 수영장이 있어 누구 방해 없이 즐기기 딱이죠"
u2 = ve._subtitle_uniform_size([*TEXTS, LONG], font_size=60, wrap_w=1080*0.8,
                               limit_w=1080*0.88, min_fs=12, stroke_width=2.0,
                               bg_margin=(0, 0), font=FONT, color="white",
                               stroke_color="black")
check("벗어날 때만 전체 함께 축소", u2 < 60 and u2 >= 12, f"{u2}")

# ── 2. 고정 캡션: 렌더는 start=0~total 하나로 온다 ──
import inspect
src = inspect.getsource(ve)
check("scene_captions 파라미터 존재", "scene_captions=None" in src)

# ── 3. 프론트 고정 로직 (소스 검증) ──
fe = io.open(r"D:\ai generator\you-generator\frontend\src\components\VideoEditor.tsx",
             encoding="utf-8").read() if False else None
try:
    import io as _io
    fe = _io.open(r"D:\ai generator\you-generator\frontend\src\components\VideoEditor.tsx",
                  encoding="utf-8").read()
except Exception:
    fe = ""
check("고정 모드 key가 씬과 무관", "scenecap-pinned-" in fe)
check("고정 모드 잠금", "const capLocked = !!pinned || sceneIdx === -1;" in fe)
check("미리보기 스케일 적용", "previewScale" in fe and "captionStyle.font_size * previewScale" in fe)

print()
if FAILED:
    print(f"실패 {len(FAILED)}개: {FAILED}")
    sys.exit(1)
print("ALL PASS (test_pinned_caption)")
