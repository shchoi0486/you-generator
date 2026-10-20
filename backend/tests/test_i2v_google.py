"""Google Gemini API Veo 직접 경로 어댑터 검증 (네트워크 없이).

왜 필요한가: 예전 `_adapter_google_veo_i2v` 는 존재하지만 실제로는
generateContent 에 Vertex식 payload 를 보내고 aspectRatio 에 '720p' 를 넣는 등
동작하지 않는 구현이었다. 그래서 'Google 키가 있어도 Veo 로 못 만든다'는 인식이
생겼다. 문서(ai.google.dev/gemini-api/docs/veo, 2026-10-17 조회) 규격대로
predictLongRunning + bytesBase64Encoded + 폴링으로 다시 쓴 것을 여기서 고정한다.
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


_cap = {}


class FakeReq:
    @staticmethod
    def post(url, headers=None, json=None, timeout=None):
        _cap["post_url"] = url
        _cap["headers"] = headers
        _cap["body"] = json
        return FakeResp(200, {"name":
                     "models/veo-3.1-lite-generate-preview/operations/abc"})

    @staticmethod
    def get(url, headers=None, timeout=None, **kw):
        if "operations" in url:
            return FakeResp(200, {"done": True, "response": {
                "generateVideoResponse": {
                    "generatedSamples": [{"video": {"uri": "https://x/v.mp4"}}]}}})
        return FakeResp(200, content=b"\x00" * 3000)  # 영상 다운로드


r.requests = FakeReq
r.registry.resolve_key = lambda p: "TESTKEY"     # 키 저장소 우회
r.time.sleep = lambda s: None                     # 폴링 대기 제거

p = {"id": "veo_3_1_lite_direct", "label": "Veo 3.1 Lite (Google 직접)",
     "model_ref": "veo-3.1-lite-generate-preview", "res": "720p",
     "aspect_ratio": "9:16"}

out = r._adapter_google_veo_i2v(
    p, image_ref=b"\x89PNG-fake-bytes", prompt="slow push in", seconds=6)

url, data = out
assert url is None and isinstance(data, (bytes, bytearray)) and len(data) > 2000, out
print("PASS: 폴링 완료 후 영상 바이트 수신")

assert _cap["post_url"].endswith(
    "models/veo-3.1-lite-generate-preview:predictLongRunning"), _cap["post_url"]
assert _cap["headers"]["x-goog-api-key"] == "TESTKEY", _cap["headers"]
print("PASS: predictLongRunning 엔드포인트 + x-goog-api-key 헤더")

inst = _cap["body"]["instances"][0]
assert inst["prompt"] == "slow push in"
assert "bytesBase64Encoded" in inst["image"], inst["image"]
assert "inlineData" not in inst["image"], "inlineData 는 400 으로 거부된다"
assert inst["image"]["mimeType"] == "image/png"
print("PASS: image 는 bytesBase64Encoded (inlineData 아님)")

par = _cap["body"]["parameters"]
assert par["aspectRatio"] == "9:16", par
assert par["resolution"] == "720p", par
assert par["durationSeconds"] == 6, par
print("PASS: aspectRatio/resolution/durationSeconds 정상")

# 1:1 등은 9:16 으로 맞추고, 초는 4/6/8 로 스냅한다.
assert r._gemini_aspect("1:1") == "9:16"
assert r._gemini_aspect("16:9") == "16:9"
assert r._gemini_veo_seconds(5) == 4   # 동률이면 낮은 값
assert r._gemini_veo_seconds(7) == 6   # 동률이면 낮은 값
assert r._gemini_veo_seconds(10) == 8
assert r._gemini_veo_seconds(2) == 4
print("PASS: 종횡비·길이 정규화")
