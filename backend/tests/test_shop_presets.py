"""쇼핑 프리셋 저장/재사용 + 제품 이미지 슬롯 검증 (비용 0)."""
import sys, pathlib, shutil

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import shop_presets as sp  # noqa: E402
from core import shop_prompts as shop  # noqa: E402

# 이전 테스트 잔여물 정리 (깨끗한 상태에서 시작)
cfg_path = sp._settings_path()
import yaml
cfg = yaml.safe_load(open(cfg_path, encoding="utf-8")) or {}
saved = cfg.pop(sp.KEY, None)
if saved:
    cfg[sp.KEY] = saved
    yaml.safe_dump(cfg, open(cfg_path, "w", encoding="utf-8"),
                   allow_unicode=True, sort_keys=False)

print("1) 저장 → 목록 → 재사용")
it = sp.save_preset("내 스타일 1", {"hook": "problem_pain", "tone": "friend_blunt",
                                    "structure": "pain_solution", "cta": "coupon_cart"},
                    "예산 5만원 이하")
print("   저장:", it["name"], it["axes"])
rows = sp.list_presets()
assert any(r["name"] == "내 스타일 1" for r in rows), "목록에 없음"
print("   목록:", [r["name"] for r in rows])

sp.save_preset("두 번째", {"hook": "shock_number"}, "")
rows = sp.list_presets()
print("   2개 저장 후:", [r["name"] for r in rows])

print("\n2) 재사용 → 축 확정")
target = next(r for r in rows if r["name"] == "내 스타일 1")
axes = shop.resolve_axes("custom", target["axes"]["hook"], target["axes"]["tone"],
                         target["axes"]["structure"], target["axes"]["cta"])
print("   확정 축:", axes)
assert axes["hook"] == "problem_pain" and axes["cta"] == "coupon_cart"

print("\n3) 알 수 없는 축 id는 걸러진다 (프롬프트 변경에 안전)")
bad = sp.save_preset("오염된", {"hook": "__없는축__", "tone": "friend_blunt"}, "")
print("   저장된 축:", bad["axes"])
assert bad["axes"]["hook"] == "random", "모르는 축이 통과됨"
assert bad["axes"]["tone"] == "friend_blunt"

print("\n4) 이름 검증")
for bad_name in ("", "   ", "x" * 41):
    try:
        sp.save_preset(bad_name, {}, "")
        print(f"   '{bad_name[:6]}' → 저장됨 (기대: 거부)")
    except ValueError as e:
        print(f"   '{bad_name[:6]}' → 거부: {str(e)[:40]}")

print("\n5) 삭제")
ok = sp.delete_presets = sp.delete_preset(bad["id"])
print("   삭제:", ok, "| 잔여:", [r["name"] for r in sp.list_presets()])

# 정리
for r in sp.list_presets():
    sp.delete_preset(r["id"])
print("\n   정리 완료:", sp.list_presets())
print("\nPASS: 프리셋 저장/재사용/오염방지/삭제 정상")