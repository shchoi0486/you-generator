"""503 과부하 1회 재시도 검증 (LLM 호출 없음, 어댑터 스텁).

- 503 1회 → 15초 대기(모킹) → 같은 모델 재시도 → 성공
- 429는 재시도 없이 다음으로 (여기선 모델 1개라 즉시 실패)
- 추가 대기는 호출당 최대 1회
"""
import sys
import pathlib
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import llm_providers as lp  # noqa: E402

PROV = [{"id": "m", "adapter": "x", "enabled": True}]


def run_case(failures, **kw):
    calls = {"n": 0}

    class FakeAd:
        def generate(self, *a, **k):
            calls["n"] += 1
            if calls["n"] <= len(failures):
                err = failures[calls["n"] - 1]
                if isinstance(err, BaseException):
                    raise err
                raise lp.LLMError(err)
            return '{"ok": true}'

    with mock.patch.object(lp, "build", lambda p, key: FakeAd()):
        with mock.patch("time.sleep") as slp:
            try:
                out = lp.generate_chain(list(PROV), "hi", **kw)
                return ("ok", out, calls["n"], slp.call_count)
            except lp.LLMError as e:
                return ("fail", str(e)[:80], calls["n"], slp.call_count)


# 1) 503 1회 후 성공
st, out, n, sleeps = run_case(["m 실패: 503 UNAVAILABLE"])
assert st == "ok" and n == 2 and sleeps == 1, (st, n, sleeps)
print("503 재시도 후 성공 OK (호출 2회, 대기 1회)")

# 2) 503 연속 2회 → 재시도는 1회만, 그 다음은 실패로 끝
st, out, n, sleeps = run_case(["m 실패: 503 A", "m 실패: 503 B"])
assert st == "fail" and n == 2 and sleeps == 1, (st, n, sleeps)
print("503 2연속 시 1회만 재시도 후 실패 OK")

# 3) 429는 재시도 없음
st, out, n, sleeps = run_case(["m 429 (할량 초과)"])
assert st == "fail" and n == 1 and sleeps == 0, (st, n, sleeps)
print("429 재시도 없음 OK")

# 4) fatal(402)은 즉시 중단
st, out, n, sleeps = run_case([lp.LLMError("잔액 없음", fatal=True)])
assert st == "fail" and n == 1 and sleeps == 0, (st, n, sleeps)
print("402 fatal 즉시 중단 OK")

print()
print("PASS: 503 1회 재시도 + 429/402 패스스루 정상")
