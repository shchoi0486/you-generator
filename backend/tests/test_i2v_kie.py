"""KIE.ai i2v 어댑터 검증 (네트워크 없이, 0원).

고정하는 것 (docs.kie.ai 2026-10-17 조회):
  - 제출은 POST /api/v1/jobs/createTask {model, input}, 응답 data.taskId.
  - 폴링은 GET /api/v1/jobs/recordInfo?taskId=, 성공은 data.state=='success'.
  - 결과는 data.resultJson 안의 '문자열' JSON(resultUrls) → 파싱해야 한다.
  - 오류도 HTTP 200 + body 의 code 로 온다(HTTP 상태만 보면 오판).
  - 이미지는 공개 http(s) URL 만 → 원격은 그대로, 로컬은 업로드 API 로 호스팅.
  - 스키마 차이: Veo 는 image_urls(배열), Seedance 는 first_frame_url(단일).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import i2v_router as r  # noqa: E402


class FakeResp:
    def __init__(self, status=200, js=None, content=b""):
        self.status_code = status
        self._js = js or {}
        self.content = content
        self.text = ""
        self.ok = 200 <= status < 300

    def json(self):
        return self._js

    def iter_content(self, chunk_size=65536):
        yield self.content[:chunk_size]

    def close(self):
        pass


_cap = {}


class FakeReq:
    @staticmethod
    def post(url, headers=None, json=None, files=None, data=None, timeout=None):
        if "redpandaai" in url:            # KIE 파일 업로드 API
            _cap["upload_url"] = url
            _cap["upload_files"] = files
            _cap["upload_data"] = data
            return FakeResp(200, {"code": 200, "data": {
                "downloadUrl":
                    "https://tempfile.redpandaai.co/kieai/1/images/i2v_1.png"}})
        _cap["post_url"] = url              # createTask
        _cap["headers"] = headers
        _cap["body"] = json
        return FakeResp(200, {"code": 200, "data": {"taskId": "task_kie_123"}})

    @staticmethod
    def get(url, headers=None, timeout=None, **kw):
        if "recordInfo" in url:
            _cap["status_url"] = url
            return FakeResp(200, {"code": 200, "data": {
                "state": "success",
                "resultJson": '{"resultUrls":["https://x/kie-video.mp4"]}'}})
        return FakeResp(200, content=b"\x00" * 3000)   # 영상 다운로드


r.requests = FakeReq
r.registry.resolve_key = lambda p: "KIEKEY"
r.time.sleep = lambda s: None

VEO = {
    "id": "kie_veo_3_1_lite", "label": "Veo 3.1 Lite (KIE)",
    "model_ref": "veo-3-1",
    "input": {"model": "veo3_lite", "aspect_ratio": "9:16", "resolution": "720p"},
    "image_field": "image_urls", "image_is_list": True,
    "prompt_field": "prompt", "duration_field": "duration",
    "allowed_seconds": [4, 6, 8], "key_env": "kie_api_key",
}

assert "kie_i2v" in r.I2V_ADAPTERS
print("PASS: kie_i2v 어댑터 등록됨")

# ── 1. 원격 URL 이미지: 업로드 생략, 배열 필드, 폴링 → 바이트 ──
_cap.clear()
url, data = r._adapter_kie_i2v(VEO, image_ref="https://cdn/x.jpg",
                               prompt="slow push in", seconds=6)
assert url == "https://x/kie-video.mp4", url
assert isinstance(data, (bytes, bytearray)) and len(data) > 2000, data
assert "upload_url" not in _cap, "원격 URL 이면 업로드하지 않는다"
assert _cap["post_url"].endswith("/api/v1/jobs/createTask")
assert _cap["headers"]["Authorization"] == "Bearer KIEKEY"
body = _cap["body"]
assert body["model"] == "veo-3-1", body
assert body["input"]["image_urls"] == ["https://cdn/x.jpg"], body["input"]
assert body["input"]["model"] == "veo3_lite"
assert body["input"]["duration"] == 6
assert "task_kie_123" in _cap["status_url"]
print("PASS: createTask 제출 + recordInfo 폴링 + resultJson 파싱 + 영상 수신")

# ── 2. 로컬 파일: 업로드 API 로 호스팅 후 그 URL 을 쓴다 ──
_cap.clear()
url, data = r._adapter_kie_i2v(VEO, image_ref=b"\x89PNG-fake-bytes",
                               prompt="pan", seconds=5)
assert isinstance(data, (bytes, bytearray)) and len(data) > 2000, data
assert _cap["upload_url"].endswith("/api/file-stream-upload")
assert _cap["upload_files"]["file"][0].endswith(".png")
assert _cap["upload_data"]["uploadPath"] == "images/i2v"
assert _cap["body"]["input"]["image_urls"] == [
    "https://tempfile.redpandaai.co/kieai/1/images/i2v_1.png"]
assert _cap["body"]["input"]["duration"] == 4   # 5초 → 허용값 4/6/8 중 동률은 낮은 값
print("PASS: 로컬 이미지 자동 업로드 + 길이 스냅(5→4)")

# ── 3. Seedance: 단일 필드(first_frame_url), 배열 아님 ──
_cap.clear()
SD = {"id": "kie_seedance_2_5", "model_ref": "bytedance/seedance-2-5",
      "input": {"resolution": "720p"}, "image_field": "first_frame_url",
      "image_is_list": False, "prompt_field": "prompt", "key_env": "kie_api_key"}
url, data = r._adapter_kie_i2v(SD, image_ref="https://cdn/x.jpg",
                               prompt="waves roll in", seconds=5)
val = _cap["body"]["input"]["first_frame_url"]
assert val == "https://cdn/x.jpg" and not isinstance(val, list), val
assert _cap["body"]["input"]["resolution"] == "720p"
assert _cap["body"]["input"]["prompt"] == "waves roll in"
print("PASS: Seedance first_frame_url 단일 필드")

# ── 4. 오류는 HTTP 200 이어도 body code 로 판정한다 ──
class FailReq(FakeReq):
    @staticmethod
    def post(url, headers=None, json=None, files=None, data=None, timeout=None):
        return FakeResp(200, {"code": 402, "msg": "Insufficient credits"})


r.requests = FailReq
url, data = r._adapter_kie_i2v(VEO, image_ref="https://cdn/x.jpg",
                               prompt="x", seconds=6)
assert url is None and isinstance(data, str) and "402" in data, (url, data)
print("PASS: body code 402 를 실패로 판정")

# ── 5. 결과 URL 추출 방어(문자열 JSON / info / 단일 키) ──
r.requests = FakeReq
assert r._kie_result_url({"resultJson": '{"resultUrls":["u1"]}'}) == "u1"
assert r._kie_result_url({"info": {"resultUrls": ["u2"]}}) == "u2"
assert r._kie_result_url({"resultUrl": "u3"}) == "u3"
assert r._kie_result_url({"resultJson": "{bad json"}) == ""
print("PASS: resultJson(문자열 JSON)·info·단일키 추출")

# ── 6. .env.local 파서: 주석/따옴표/export/빈값 ──
import tempfile  # noqa: E402
from core import env_local as el  # noqa: E402

for _k in ("ZZ_KIE_TEST", "QUOTED", "EXP_ONE", "EMPTY"):
    os.environ.pop(_k, None)
p = os.path.join(tempfile.gettempdir(), "kie_env_test.env")
with open(p, "w", encoding="utf-8") as f:
    f.write('# comment\nZZ_KIE_TEST=abc123\nQUOTED="q v"\n'
            "export EXP_ONE='e1'\nEMPTY=\nBADLINE\n")
el.load_env_local(path=p, override=True)
assert os.environ.get("ZZ_KIE_TEST") == "abc123"
assert os.environ.get("QUOTED") == "q v"
assert os.environ.get("EXP_ONE") == "e1"
assert "EMPTY" not in os.environ, "빈 값은 무시해야 한다"
print("PASS: .env.local 파서(주석/따옴표/export/빈값)")

# ── 7. download-url 폴백: resultUrls 직접 다운로드 실패 시 임시 링크 사용 ──
class DenyDirect(FakeReq):
    @staticmethod
    def post(url, headers=None, json=None, files=None, data=None, timeout=None):
        if "download-url" in url:
            _cap["download_url_called"] = True
            return FakeResp(200, {"code": 200, "data": "https://tmp/alt.mp4"})
        return FakeReq.post(url, headers=headers, json=json,
                            files=files, data=data, timeout=timeout)

    @staticmethod
    def get(url, headers=None, timeout=None, **kw):
        if "recordInfo" in url:
            return FakeResp(200, {"code": 200, "data": {
                "state": "success",
                "resultJson": '{"resultUrls":["https://x/blocked.mp4"]}'}})
        if url.endswith("blocked.mp4"):
            return FakeResp(200, content=b"x")          # 너무 작음 → 직접 다운로드 실패
        return FakeResp(200, content=b"\x00" * 3000)     # 임시 링크 다운로드


r.requests = DenyDirect
_cap.clear()
url, data = r._adapter_kie_i2v(VEO, image_ref="https://cdn/x.jpg",
                               prompt="p", seconds=6)
assert _cap.get("download_url_called"), "직접 다운로드 실패 시 download-url 을 불러야 한다"
assert url == "https://tmp/alt.mp4", url
assert isinstance(data, (bytes, bytearray)) and len(data) > 2000
print("PASS: download-url 폴백 동작")

# ── 8. 환경변수/`.env.local` 로 KIE 키가 해석되는가(대문자 이름) ──
r.requests = FakeReq
try:
    del r.registry.resolve_key          # 테스트용 monkeypatch 제거
except AttributeError:
    pass
os.environ["KIE_API_KEY"] = "envkie1234567890"
from core import provider_registry as pr  # noqa: E402
from core import key_store as ks  # noqa: E402

# 암호화 저장소에 이미 키가 있으면 환경변수 테스트가 실패하므로 저장소를 비운다.
_saved_kie = ks.get("kie_api_key")
ks.delete("kie_api_key")

prov = pr.registry.get("video", "kie_veo_3_1_lite")
assert prov is not None
assert pr.registry.resolve_key(prov) == "envkie1234567890", pr.registry.resolve_key(prov)
assert pr.registry.usable(prov) is True
os.environ.pop("KIE_API_KEY", None)

# 저장소 키 복원
if _saved_kie:
    ks.put("kie_api_key", _saved_kie)
print("PASS: 환경변수(KIE_API_KEY)에서 KIE 키 해석")

# ── 9. providers.yaml 추가 KIE 4종: 슬러그·입력필드·단가 ──
r.registry.resolve_key = lambda p: "KIEKEY"
r.requests = FakeReq
for mid, field, is_list in [
    ("kie_kling_3_0_omni", "image_urls", True),
    ("kie_wan_3_0", "first_frame_url", False),
    ("kie_minimax_h3", "first_frame_url", False),
    ("kie_gemini_omni_flash", "first_frame_url", False),
]:
    p = pr.registry.get("video", mid)
    assert p is not None, mid
    assert p.get("adapter") == "kie_i2v", (mid, p.get("adapter"))
    assert p.get("model_ref"), mid
    assert float(p.get("cost_per_sec") or p.get("cost_per_video") or 0) > 0, \
        f"{mid} 단가가 채워져야 한다"
    assert p.get("price_verified") and p.get("price_verified") != "미측정", mid
    _cap.clear()
    url, data = r._adapter_kie_i2v(p, image_ref="https://cdn/x.jpg",
                                   prompt="slow push in", seconds=5)
    assert url == "https://x/kie-video.mp4", (mid, url)
    inp = _cap["body"]["input"]
    val = inp[field]
    if is_list:
        assert isinstance(val, list) and val == ["https://cdn/x.jpg"], (mid, val)
    else:
        assert val == "https://cdn/x.jpg" and not isinstance(val, list), (mid, val)
    assert inp["prompt"] == "slow push in", (mid, inp)
    if mid == "kie_gemini_omni_flash":
        # API 가 duration 을 문자열 enum('4','6','8','10') 으로 받는다.
        assert isinstance(inp["duration"], str) and inp["duration"] in ("4", "6", "8"), inp
    if mid == "kie_kling_3_0_omni":
        assert inp["aspect_ratio"] == "auto", inp   # i2v 단일샷은 auto 고정
    print(f"PASS: {mid} 입력 매핑 ({field}{' 배열' if is_list else ' 단일'})")

print("\nALL PASS (test_i2v_kie)")
