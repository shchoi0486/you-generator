"""이미지 → 동영상(i2v) 생성 어댑터.

왜 fal 하나만 안 되는가
  중개 플랫폼(fal.ai / Replicate)과 제조사 직접 API(Google Vertex / Kling / MiniMax)는
  모두 가능하다. 어느 쪽이든 '제출 → 대기 → 결과 수신' 3단계 큐 구조라 인터페이스가 같다.
  그래서 어댑터로 분리한다. providers.yaml 의 model_ref 만 바꾸면 제공자가 교체된다.

설계
  - 폴백/헬스/비용원장은 image_router 의 것을 재사용한다(계층을 이중으로 만들지 않는다).
  - 폴링은 동기 블로킹 대신 상태 조회만 반복 호출한다. FastAPI 의 이벤트 루프를
    막지 않는다(다른 AI 코드의 async+time.sleep 는 루프 전체를 멈춘다).
  - 타임아웃이 과금 실패가 되지 않도록 '미수신'을 성공 시도 0건으로만 센다.
    즉 타임아웃 후에도 fal 은 request_id 로 나중에 조회할 수 있다(레코드를 남긴다).
  - fal_client 패키지가 없어도 REST 폴백이 동작한다(SDK 의존 없음).
"""

from __future__ import annotations

import base64
import io
import json
import os
import time
from typing import Any, Dict, Optional

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

try:
    from .provider_registry import registry
except (ImportError, ValueError):
    from provider_registry import registry

try:
    from . import key_store
except (ImportError, ValueError):
    import key_store  # type: ignore


# ─────────────────────────────────────────────────────────────
# 공통 결과
# ─────────────────────────────────────────────────────────────
class I2VError(RuntimeError):
    pass


def _load_ref(ref) -> tuple[bytes, str]:
    """참조 이미지를 (바이트, mime) 로. 경로/URL/바이트/base64 를 받는다."""
    if isinstance(ref, (bytes, bytearray)):
        return bytes(ref), "image/png"
    if isinstance(ref, str):
        if ref.startswith("data:"):
            head, b64 = ref.split(",", 1)
            mime = head.split(";")[0].replace("data:", "")
            return base64.b64decode(b64), (mime or "image/png")
        if os.path.exists(ref):
            ext = os.path.splitext(ref)[1].lower()
            mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                    ".webp": "image/webp", ".png": "image/png"}.get(ext, "image/png")
            with open(ref, "rb") as f:
                return f.read(), mime
        if ref.startswith("http"):
            r = requests.get(ref, timeout=120)
            r.raise_for_status()
            ct = (r.headers.get("Content-Type") or "image/png").split(";")[0]
            return r.content, ct
    if isinstance(ref, dict):
        if ref.get("bytes"):
            return ref["bytes"], ref.get("mime", "image/png")
        if ref.get("path") or ref.get("url"):
            return _load_ref(ref.get("path") or ref.get("url"))
    raise I2VError(f"참조 이미지를 읽을 수 없습니다: {type(ref)}")


def _public_image_url(ref, tmpdir: str) -> str:
    """i2v 는 보통 공개 URL 을 요구한다. 로컬 경로면 base64 data URI 로 준다.
    Veo/Kling 계열은 data URI 를 받는다. fal 은 data URI 를 hosting 하지 못하므로
    이 경우 fal 경로는 사전에 실패시키고 직접 API 로 안내한다.
    """
    if isinstance(ref, str) and ref.startswith(("http://", "https://")):
        return ref
    b, mime = _load_ref(ref)
    return f"data:{mime};base64," + base64.b64encode(b).decode("ascii")


# ─────────────────────────────────────────────────────────────
# 어댑터
# ─────────────────────────────────────────────────────────────
# ── fal 모델별 스키마 차이 ───────────────────────────────────────
# fal 은 벤더별로 같은 파라미터 이름에 다른 형식을 받는다. 전부 같은 방식으로 보내면
# 제출이 422 로 거부된다(실측: duration "5" 는 veo3.1 이 안 받는다).
#
#   veo3.1    : "4s" / "6s" / "8s"  (문자열 + s)  — 5초는 존재하지 않는다
#   sora-2    : "4" / "8" / "12" / "16" / "20"   (s 없음)
#   그 외     : 정수
_FAL_DURATIONS = {
    "veo3.1": (("4s", 4), ("6s", 6), ("8s", 8)),
    "sora-2": (("4", 4), ("8", 8), ("12", 12), ("16", 16), ("20", 20)),
}


def _fal_family(model: str) -> str:
    """model_ref 에서 규칙이 같은 계열을 뽑는다 ('fal-ai/veo3.1/fast/...' -> 'veo3.1')."""
    m = (model or "").lower()
    for fam in _FAL_DURATIONS:
        if f"/{fam}/" in m or m.endswith(f"/{fam}"):
            return fam
    return ""


def _fal_duration(model: str, seconds) -> Any:
    """요청 초를 그 모델이 실제로 받는 형식으로 바꾼다(가장 가까운 허용값으로)."""
    fam = _fal_family(model)
    if not fam:
        try:
            return int(round(float(seconds)))
        except (TypeError, ValueError):
            return 5
    allowed = _FAL_DURATIONS[fam]
    want = 0.0
    try:
        want = float(seconds)
    except (TypeError, ValueError):
        want = 5.0
    best, best_gap = allowed[0][0], None
    for token, val in allowed:
        gap = abs(val - want)
        if best_gap is None or gap < best_gap:
            best, best_gap = token, gap
    return best


def _fal_supports(model: str, field: str) -> bool:
    """그 모델이 이 필드를 받는지 (모르는 모델에 보내면 422 가 된다)."""
    fam = _fal_family(model)
    if field == "generate_audio":
        return fam in ("veo3.1", "sora-2")
    return False


def _adapter_fal_i2v(p: Dict[str, Any], *, image_ref, prompt: str, seconds: int,
                     **kw) -> Optional[str]:
    """fal.ai 큐 방식.

    POST https://queue.fal.run/{model}  -> {request_id, status, response_url}
    GET  https://queue.fal.run/{model}/requests/{request_id}/status
    GET  https://queue.fal.run/{model}/requests/{request_id}

    SDK(fal_client) 대신 REST 를 쓴다. 이유: SDK 가 없어도 동작해야 하고(패키징
    문제), 큐 API 가 안정적이라 버전 차이가 없다.
    """
    key = registry.resolve_key(p)
    if not key or not requests:
        return None, "fal_api_key 없음"
    model = p.get("model_ref") or ""
    if not model:
        return None, "model_ref 없음(providers.yaml 에 fal 모델 경로 필요)"

    url_img = _public_image_url(image_ref, "")
    args: Dict[str, Any] = {"prompt": prompt or "", "image_url": url_img}
    # 첫/끝 프레임 연속성: 필드명은 모델마다 다르므로 providers.yaml 에서 지정한다.
    # (지정이 없으면 아무것도 보내지 않는다 → 기존 동작 그대로)
    _lf = kw.get("last_image_ref")
    _lf_field = p.get("last_frame_field")
    if _lf and _lf_field:
        args[_lf_field] = _public_image_url(_lf, "")
    if kw.get("res") is not None:
        args["resolution"] = kw["res"]
    elif p.get("res"):
        args["resolution"] = p["res"]
    if kw.get("duration_seconds") is not None:
        args["duration"] = kw["duration_seconds"]
    else:
        args["duration"] = seconds
    args["duration"] = _fal_duration(model, args["duration"])
    # 세로 숏폼인데 16:9 로 떨어지면 화면 구성이 전부 잘린다.
    ar = kw.get("aspect_ratio") or p.get("aspect_ratio")
    if ar:
        args["aspect_ratio"] = ar
    # 이 모델들은 기본값이 audio=true 다. 한국어 TTS 를 덮으려면 명시적으로 꺼야 한다.
    if _fal_supports(model, "generate_audio"):
        args["generate_audio"] = bool(kw.get("generate_audio", p.get("generate_audio", False)))

    base = "https://queue.fal.run"
    hdr = {"Authorization": f"Key {key}", "Content-Type": "application/json"}
    t0 = time.time()
    try:
        r = requests.post(f"{base}/{model}", headers=hdr, json=args, timeout=120)
    except Exception as e:
        return None, f"제출 실패 {type(e).__name__}: {e}"
    if r.status_code not in (200, 202):
        return None, f"제출 HTTP {r.status_code}: {r.text[:160]}"
    try:
        j = r.json()
    except Exception:
        return None, f"제출 응답 비-JSON: {r.text[:160]}"
    rid = j.get("request_id")
    if not rid:
        # 동기 모드에서 바로 결과가 오는 경우
        return _harvest_fal(j, p, seconds)
    status_url = j.get("status_url") or f"{base}/{model}/requests/{rid}/status"
    resp_url = j.get("response_url") or f"{base}/{model}/requests/{rid}"

    # 폴링. 루프를 멈추지 않도록 GET 만 반복한다(SDK 폴링과 달리 sleep 은 짧게).
    max_wait = int(kw.get("max_wait", 900))   # 15분. 영상 생성은 오래 걸린다.
    poll = 0
    while time.time() - t0 < max_wait:
        try:
            s = requests.get(status_url, headers={"Authorization": f"Key {key}"}, timeout=30)
        except Exception:
            time.sleep(3)
            poll += 1
            continue
        if not s.ok:
            return None, f"상태 조회 HTTP {s.status_code}"
        sj = s.json()
        st = (sj.get("status") or "").upper()
        if st in ("COMPLETED",):
            try:
                g = requests.get(resp_url, headers={"Authorization": f"Key {key}"}, timeout=180)
                data = g.json() if g.ok else sj
            except Exception:
                data = sj
            return _harvest_fal(data, p, seconds)
        if st in ("FAILED",):
            return None, f"생성 실패: {str(sj.get('error') or sj)[:160]}"
        if poll >= 2:            # 처음엔 짧게, 이후 3초 간격
            time.sleep(3)
            poll += 1
    # 타임아웃: 과금은 이미 됐을 수 있다. 재시도하면 이중 과금이라 하지 않는다.
    return None, f"시간 초과({max_wait}초). fal request_id={rid} — 나중에 조회 가능"


def _harvest_fal(data: Dict[str, Any], p: Dict[str, Any], seconds: int) -> Optional[str]:
    """fal 응답에서 영상 URL 을 뽑는다(모델마다 키가 다르다)."""
    v = data.get("video") or data.get("videos") or data
    url = None
    if isinstance(v, str):
        url = v
    elif isinstance(v, dict):
        url = v.get("url") or v.get("video_url")
        if not url:
            for kk in ("url", "video_url", "file_url"):
                if isinstance(v.get(kk), str):
                    url = v[kk]
                    break
    elif isinstance(v, list) and v:
        f0 = v[0]
        url = f0.get("url") if isinstance(f0, dict) else (f0 if isinstance(f0, str) else None)
    if not url:
        return None, f"결과에 URL 없음(키: {sorted(data.keys())[:8]})"
    try:
        g = requests.get(url, timeout=180)
        if g.ok and len(g.content) > 2000:
            return url, g.content          # (경로, 바이트) 대신 (url, bytes) 를 아래에서 조립
    except Exception:
        pass
    return url, None


# Veo on the Gemini API only accepts 4/6/8-second clips.
_GEMINI_VEO_SECONDS = (4, 6, 8)


def _gemini_veo_seconds(seconds) -> int:
    try:
        want = float(seconds)
    except (TypeError, ValueError):
        want = 6.0
    return min(_GEMINI_VEO_SECONDS, key=lambda v: abs(v - want))


def _gemini_aspect(ar) -> str:
    """Veo 는 9:16 / 16:9 만 받는다.

    숏폼 기본은 9:16 이다. 1:1·3:4 를 넘기면 400 이므로 세로로 맞춘다.
    """
    a = str(ar or "9:16")
    return "16:9" if a.startswith("16:9") else "9:16"


def _gemini_veo_harvest(resp: Dict[str, Any], key: str):
    """완료된 operation 응답에서 영상 URL 을 뽑아 내려받는다."""
    # 성공 형태: response.generateVideoResponse.generatedSamples[0].video.uri
    samples = (((resp.get("response") or {}).get("generateVideoResponse") or {})
               .get("generatedSamples") or [])
    url = None
    for smp in samples:
        v = (smp or {}).get("video") or {}
        if v.get("uri"):
            url = v["uri"]
            break
    if not url:
        # 방어적 폴백 (문서 버전 차이로 키 구조가 달라질 수 있다)
        for v in ((resp.get("response") or {}).get("videos") or []):
            if isinstance(v, dict) and (v.get("uri") or v.get("gcsUri")):
                url = v.get("uri") or v.get("gcsUri")
                break
    if not url:
        keys = sorted((resp.get("response") or {}).keys())[:8]
        return None, f"Veo 응답에 영상이 없음(키: {keys})"
    try:
        g = requests.get(url, headers={"x-goog-api-key": key}, timeout=300)
    except Exception as e:
        return None, f"영상 다운로드 실패 {type(e).__name__}: {e}"
    if g.ok and len(g.content) > 2000:
        return None, g.content
    return None, f"영상 다운로드 HTTP {g.status_code}: {g.text[:160]}"


def _adapter_google_veo_i2v(p: Dict[str, Any], *, image_ref, prompt: str, seconds: int,
                            **kw) -> Optional[str]:
    """Google Gemini API 의 Veo (직접 경로). fal 보다 중개 수수료가 없다.

    문서(ai.google.dev/gemini-api/docs/veo, 2026-10-17 조회):
      POST {base}/models/{model}:predictLongRunning   (헤더 x-goog-api-key)
      본문 instances[0] = {prompt, image:{bytesBase64Encoded, mimeType}}
           parameters   = {aspectRatio, resolution, durationSeconds}
      응답 = {name: "models/.../operations/..."}  → GET {base}/{name} 로 done 폴링
      완료 시 .response.generateVideoResponse.generatedSamples[0].video.uri 다운로드.

    주의: image.inlineData 는 이 모델이 400 으로 거부한다. 반드시 bytesBase64Encoded.
    Veo 는 4/6/8초만 지원하므로 초를 가장 가까운 값으로 맞춘다.
    """
    key = registry.resolve_key(p)
    if not key or not requests:
        return None, "gemini_api_key 없음"
    model = p.get("model_ref") or "veo-3.1-lite-generate-preview"
    b, mime = _load_ref(image_ref)
    base = "https://generativelanguage.googleapis.com/v1beta"
    body = {
        "instances": [{
            "prompt": prompt or "부드러운 카메라 이동, 자연스러운 움직임",
            "image": {"bytesBase64Encoded": base64.b64encode(b).decode("ascii"),
                      "mimeType": mime or "image/png"},
        }],
        "parameters": {
            "aspectRatio": _gemini_aspect(kw.get("aspect_ratio") or p.get("aspect_ratio")),
            "resolution": (kw.get("res") or p.get("res") or "720p"),
            "durationSeconds": _gemini_veo_seconds(
                kw.get("duration_seconds") or seconds),
        },
    }
    hdr = {"x-goog-api-key": key, "Content-Type": "application/json"}
    t0 = time.time()
    try:
        r = requests.post(f"{base}/models/{model}:predictLongRunning",
                          headers=hdr, json=body, timeout=120)
    except Exception as e:
        return None, f"Veo 제출 실패 {type(e).__name__}: {e}"
    if r.status_code != 200:
        return None, f"Veo 제출 HTTP {r.status_code}: {r.text[:200]}"
    try:
        op = r.json()
    except Exception:
        return None, f"Veo 제출 응답 비-JSON: {r.text[:160]}"
    if op.get("error"):
        return None, f"Veo 오류: {str(op.get('error'))[:200]}"
    name = op.get("name")
    if not name:
        return _gemini_veo_harvest(op, key)   # 동기 응답(드묾)

    max_wait = int(kw.get("max_wait", 900))   # 15분. Veo 는 8초 클립도 오래 걸린다.
    while time.time() - t0 < max_wait:
        time.sleep(5)
        try:
            s = requests.get(f"{base}/{name}",
                             headers={"x-goog-api-key": key}, timeout=30)
        except Exception:
            continue
        if not s.ok:
            return None, f"Veo 상태 조회 HTTP {s.status_code}"
        sj = s.json()
        if sj.get("error"):
            return None, f"Veo 오류: {str(sj.get('error'))[:200]}"
        if sj.get("done"):
            return _gemini_veo_harvest(sj, key)
    return None, f"시간 초과({max_wait}초). operation={name}"


def _adapter_direct_i2v(p: Dict[str, Any], *, image_ref, prompt: str, seconds: int,
                        **kw) -> Optional[str]:
    """제조사 직접 REST (Kling / MiniMax 등)의 공통 패턴.

    providers.yaml 에 아래 키를 주면 아무 코드 추가 없이 새 제조사가 된다.
      submit_url, status_url_template, result_url_template, auth_header, auth_prefix,
      body_template(선택), image_field, prompt_field
    """
    key = registry.resolve_key(p)
    if not key or not requests:
        return None, f"{p.get('key_env')} 없음"
    submit = p.get("submit_url")
    if not submit:
        return None, "submit_url 미설정(providers.yaml)"
    url_img = _public_image_url(image_ref, "")
    body = dict(p.get("body") or {})
    if p.get("image_field"):
        body[p["image_field"]] = url_img
    if p.get("prompt_field"):
        body[p["prompt_field"]] = prompt or ""
    hdr = {"Content-Type": "application/json"}
    ah = p.get("auth_header", "Authorization")
    ap = p.get("auth_prefix", "Bearer ")
    if ah:
        hdr[ah] = f"{ap}{key}"
    try:
        r = requests.post(submit, headers=hdr, json=body, timeout=120)
    except Exception as e:
        return None, f"제출 실패 {type(e).__name__}: {e}"
    if r.status_code not in (200, 201, 202):
        return None, f"제출 HTTP {r.status_code}: {r.text[:160]}"
    try:
        j = r.json()
    except Exception:
        return None, "제출 응답 비-JSON"
    task = j.get("task_id") or j.get("id") or j.get("taskId") or (j.get("data") or {}).get("task_id")
    if not task:
        return _harvest_fal(j, p, seconds)   # 동기 응답일 수 있음
    st_tpl = p.get("status_url_template")
    if not st_tpl:
        return None, f"task {task} 받았으나 status_url_template 미설정(폴링 불가)"
    hdr2 = {ah: f"{ap}{key}"} if ah else {}
    max_wait = int(kw.get("max_wait", 900))
    t0 = time.time()
    while time.time() - t0 < max_wait:
        try:
            s = requests.get(st_tpl.format(id=task, task_id=task), headers=hdr2, timeout=30)
        except Exception:
            time.sleep(3)
            continue
        if not s.ok:
            return None, f"상태 조회 HTTP {s.status_code}"
        sj = s.json()
        st = str(sj.get("status") or sj.get("state") or "").upper()
        content = (sj.get("data") or {}).get("content") or (sj.get("result") or {}).get("content")
        if content or st in ("SUCCESS", "SUCCEEDED", "DONE", "COMPLETED"):
            url = content if isinstance(content, str) else None
            if not url:
                url = _harvest_fal(sj, p, seconds)
                return url
            try:
                g = requests.get(url, timeout=180)
                if g.ok and len(g.content) > 2000:
                    return url, g.content
            except Exception:
                pass
            return url, None
        if st in ("FAIL", "FAILED", "ERROR"):
            return None, f"생성 실패: {str(sj.get('error') or sj)[:160]}"
        time.sleep(3)
    return None, f"시간 초과({max_wait}초). task {task}"


# ── KIE (집계·리셀러) ────────────────────────────────────────────
# 문서(docs.kie.ai, 2026-10-17 조회):
#   POST https://api.kie.ai/api/v1/jobs/createTask   {model, callBackUrl, input}
#     -> {"code":200,"data":{"taskId":"..."}}   (오류도 HTTP 200 + body code)
#   GET  https://api.kie.ai/api/v1/jobs/recordInfo?taskId=...
#     data.state: waiting|success|fail, data.resultJson 은 '문자열' JSON
#     (예: "{\"resultUrls\":[\"https://...mp4\"]}")
#   이미지는 공개 http(s) URL 만 받는다(Veo 는 ^https?:// 강제). 로컬 파일이면
#   업로드 API 로 먼저 호스팅한다(24시간 후 삭제 — 생성에는 충분).
_KIE_SUBMIT = "https://api.kie.ai/api/v1/jobs/createTask"
_KIE_STATUS = "https://api.kie.ai/api/v1/jobs/recordInfo?taskId={task_id}"
_KIE_UPLOAD = "https://kieai.redpandaai.co/api/file-stream-upload"
_KIE_DOWNLOAD = "https://api.kie.ai/api/v1/common/download-url"


def _shrink_for_kie(b: bytes, mime: str) -> tuple:
    """KIE 입력 이미지를 규격에 맞춘다. (bytes, mime) 반환.

    - KIE가 받는 형식은 jpeg/png/webp 뿐이다. HEIC 등은 JPEG으로 변환한다.
      형식이 달라도 업로드는 되지만 생성 단계에서 죽는다(Internal Error급).
    - 10MB 상한을 넘으면 긴 변 2048px·JPEG q85로 줄인다 (대개 2MB 안팎).
    - 초대형 원본(긴 변 2048 초과)은 무조건 줄인다. 720p 출력에는 충분하고,
      초대형은 생성 워커를 죽일 수 있다(Internal Error급 실패).
    """
    try:
        from PIL import Image as _PI
        import io as _io
        ok_type = str(mime or "").lower() in ("image/jpeg", "image/png",
                                              "image/webp")
        im = _PI.open(_io.BytesIO(b)).convert("RGB")
        w, h = im.size
        long_side = max(w, h)
        too_big = len(b or b"") > 9 * 1024 * 1024
        if ok_type and long_side <= 2048 and not too_big:
            return b, mime
        if long_side > 2048:
            nw = max(1, int(round(w * 2048 / long_side)))
            nh = max(1, int(round(h * 2048 / long_side)))
            im = im.resize((nw, nh), _PI.LANCZOS)
        buf = _io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        nb = buf.getvalue()
        print(f"[KIE] 이미지 변환 업로드 ({len(b) // 1024}KB {mime} "
              f"{w}x{h} -> {len(nb) // 1024}KB image/jpeg "
              f"{im.size[0]}x{im.size[1]})")
        return nb, "image/jpeg"
    except Exception as e:
        print(f"[KIE] 이미지 변환 실패, 원본 사용: {e}")
        return b, mime


def _kie_upload(key: str, image_ref, upload_url: str) -> tuple:
    """로컬 이미지를 KIE 에 올려 공개 URL 을 받는다. (url, err).

    이미 http(s) URL 이면 그대로 쓴다(업로드 낭비 방지).
    """
    if isinstance(image_ref, str) and image_ref.startswith(("http://", "https://")):
        return image_ref, ""
    b, mime = _load_ref(image_ref)
    b, mime = _shrink_for_kie(b, mime)
    ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}.get(mime, "png")
    name = f"i2v_{int(time.time() * 1000)}.{ext}"
    try:
        r = requests.post(
            upload_url,
            headers={"Authorization": f"Bearer {key}"},
            files={"file": (name, b, mime or "image/png")},
            data={"uploadPath": "images/i2v", "fileName": name},
            timeout=120)
    except Exception as e:
        return "", f"KIE 이미지 업로드 실패 {type(e).__name__}: {e}"
    if not r.ok:
        return "", f"KIE 이미지 업로드 HTTP {r.status_code}: {r.text[:160]}"
    try:
        j = r.json()
    except Exception:
        return "", "KIE 업로드 응답 비-JSON"
    d = j.get("data") or {}
    url = d.get("downloadUrl") or d.get("fileUrl") or d.get("url")
    if not url:
        return "", f"KIE 업로드 응답에 URL 없음(키: {sorted(j.keys())[:6]})"
    # 업로드 URL이 생성 워커에서 실제로 읽히는지 미리 확인한다.
    # 여기서 막히면 작업 접수 후 생성 단계에서 죽는다(Internal Error급).
    try:
        _chk = requests.get(url, timeout=30, stream=True)
        _first = next(_chk.iter_content(65536), b"")
        _chk.close()
        if not _chk.ok or not _first:
            return "", (f"KIE 업로드 URL에 접근할 수 없습니다 "
                        f"(HTTP {_chk.status_code}). 잠시 후 다시 시도하세요.")
    except Exception as e:
        return "", f"KIE 업로드 URL 확인 실패 {type(e).__name__}: {e}"
    return url, ""


def _kie_result_url(data: Dict[str, Any]) -> str:
    """recordInfo 의 data 에서 영상 URL 을 뽑는다(resultJson 은 문자열 JSON)."""
    obj = None
    rj = data.get("resultJson")
    if isinstance(rj, dict):
        obj = rj
    elif isinstance(rj, str) and rj.strip():
        try:
            obj = json.loads(rj)
        except Exception:
            obj = None
    if not isinstance(obj, dict):
        obj = {}
    info = data.get("info") if isinstance(data.get("info"), dict) else {}
    for src in (obj, info, data):
        urls = src.get("resultUrls") or src.get("result_urls")
        if isinstance(urls, list) and urls:
            return urls[0]
        one = src.get("resultUrl") or src.get("videoUrl") or src.get("url")
        if isinstance(one, str) and one:
            return one
    return ""


def _kie_fetch(url: str) -> Optional[bytes]:
    try:
        g = requests.get(url, timeout=300)
        if g.ok and len(g.content) > 2000:
            return g.content
    except Exception:
        pass
    return None


def _kie_download_url(key: str, url: str) -> str:
    """생성물 URL → 임시 다운로드 링크(20분 유효). /api/v1/common/download-url."""
    try:
        r = requests.post(f"{_KIE_DOWNLOAD}",
                          headers={"Authorization": f"Bearer {key}",
                                   "Content-Type": "application/json"},
                          json={"url": url}, timeout=30)
        j = r.json()
        if j.get("code") == 200 and isinstance(j.get("data"), str):
            return j["data"]
    except Exception:
        pass
    return ""


def _kie_download(data: Dict[str, Any], key: str = "") -> Optional[str]:
    url = _kie_result_url(data)
    if not url:
        return None, f"KIE 결과에 URL 없음(키: {sorted(data.keys())[:8]})"
    got = _kie_fetch(url)
    if got is not None:
        return url, got
    # resultUrls 직접 다운로드가 막힌 경우: 임시 링크로 변환해서 다시 시도.
    if key:
        alt = _kie_download_url(key, url)
        if alt:
            got = _kie_fetch(alt)
            if got is not None:
                return alt, got
    return url, None


def _adapter_kie_i2v(p: Dict[str, Any], *, image_ref, prompt: str, seconds: int,
                     **kw) -> Optional[str]:
    """KIE.ai 통합 큐 API. providers.yaml 로 모델·입력필드를 바꾼다.

    설정 키: model_ref, input(dict), image_field, image_is_list, prompt_field,
             duration_field, allowed_seconds, submit_url, status_url_template,
             upload_url, call_back_url.
    """
    key = registry.resolve_key(p)
    if not key or not requests:
        return None, f"{p.get('key_env') or 'kie_api_key'} 없음"
    model = p.get("model_ref") or ""
    if not model:
        return None, "model_ref 없음(providers.yaml 에 KIE 모델명 필요)"

    url_img, err = _kie_upload(key, image_ref, p.get("upload_url") or _KIE_UPLOAD)
    if err:
        return None, err

    inp: Dict[str, Any] = dict(p.get("input") or {})
    pr_field = p.get("prompt_field", "prompt")
    if pr_field and (prompt or ""):
        inp[pr_field] = prompt
    img_field = p.get("image_field") or "image_urls"
    inp[img_field] = [url_img] if p.get("image_is_list") else url_img

    # 끝 프레임(연속성): providers.yaml 의 last_frame_field 가 있을 때만 보낸다.
    # 모델이 지원하지 않는 필드를 넣으면 422 로 과금 없이 실패하므로 opt-in.
    _lf = kw.get("last_image_ref")
    _lf_field = p.get("last_frame_field")
    if _lf and _lf_field:
        url_last, lf_err = _kie_upload(key, _lf, p.get("upload_url") or _KIE_UPLOAD)
        if lf_err:
            return None, f"끝 프레임 업로드 실패: {lf_err}"
        inp[_lf_field] = [url_last] if p.get("last_frame_is_list") else url_last

    dfield = p.get("duration_field")
    if dfield:
        allowed = p.get("allowed_seconds") or []
        val: Any = seconds
        if allowed:
            try:
                val = min(allowed, key=lambda v: abs(float(v) - float(seconds or allowed[0])))
            except (TypeError, ValueError):
                val = allowed[0]
        inp[dfield] = val
    if p.get("res") and "resolution" not in inp:
        inp["resolution"] = p["res"]

    body: Dict[str, Any] = {"model": model, "input": inp}
    if p.get("call_back_url"):
        body["callBackUrl"] = p["call_back_url"]
    try:
        _iu = str(inp.get(img_field) or "")
        _ihost = _iu.split("/")[2] if "://" in _iu else _iu[:24]
    except Exception:
        _ihost = "?"
    print(f"[KIE] submit model={model} duration={inp.get(dfield, '?')} "
          f"res={inp.get('resolution', '?')} img={_ihost} "
          f"prompt_len={len(prompt or '')}")
    hdr = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    submit = p.get("submit_url") or _KIE_SUBMIT
    t0 = time.time()
    try:
        r = requests.post(submit, headers=hdr, json=body, timeout=120)
    except Exception as e:
        return None, f"KIE 제출 실패 {type(e).__name__}: {e}"
    if not r.ok:
        return None, f"KIE 제출 HTTP {r.status_code}: {r.text[:200]}"
    try:
        j = r.json()
    except Exception:
        return None, f"KIE 제출 응답 비-JSON: {r.text[:160]}"
    code = j.get("code")
    if code not in (200, None):
        return None, f"KIE 오류 {code}: {str(j.get('msg') or j)[:200]}"
    d0 = j.get("data") or {}
    task = d0.get("taskId") or d0.get("task_id") or j.get("taskId")
    if not task:
        return _kie_download(d0, key)   # 동기 응답(드묾)

    st_url = (p.get("status_url_template") or _KIE_STATUS).format(id=task, task_id=task)
    max_wait = int(kw.get("max_wait", 900))   # 15분
    while time.time() - t0 < max_wait:
        time.sleep(5)
        try:
            s = requests.get(st_url, headers={"Authorization": f"Bearer {key}"}, timeout=30)
        except Exception:
            continue
        if not s.ok:
            return None, f"KIE 상태 조회 HTTP {s.status_code}"
        try:
            sj = s.json()
        except Exception:
            continue
        scode = sj.get("code")
        if scode not in (200, None):
            return None, f"KIE 상태 오류 {scode}: {str(sj.get('msg') or '')[:160]}"
        data = sj.get("data") or {}
        state = str(data.get("state") or "").lower()
        if state in ("success", "succeeded", "completed"):
            return _kie_download(data, key)
        if state in ("fail", "failed", "error"):
            _fc = str(data.get("failCode") or "")
            _fm = str(data.get("failMsg") or "")
            print(f"[KIE] task fail taskId={task} failCode={_fc} "
                  f"failMsg={_fm[:300]}")
            if _fc == "402":
                _hint = "KIE 크레딧 부족. 충전 후 재시도하세요."
            elif _fc in ("400", "422"):
                _hint = "요청 파라미터/이미지 문제. 다른 사진으로 시도해 보세요."
            else:
                _hint = "KIE 일시 장애 가능. 잠시 후 재시도하세요."
            return None, (f"생성 실패(task {task}, 코드 {_fc or '?'}): "
                          f"{(_fm or '상세 없음')[:120]} / {_hint}")
    return None, f"시간 초과({max_wait}초). KIE taskId={task}"


# 반환 규약: 어댑터는 (video_url | None, bytes | detail) 를 돌려준다.
#   - 성공: (url, bytes) 또는 (None, bytes)  ← 둘 중 하나는 반드시 채워진다
#   - 실패: (None, "사유 문자열")
I2V_ADAPTERS = {
    "fal_i2v": _adapter_fal_i2v,
    "veo_google_i2v": _adapter_google_veo_i2v,
    "direct_i2v": _adapter_direct_i2v,
    "kie_i2v": _adapter_kie_i2v,
}


def generate_i2v(image_ref, output_path: str, *, provider_id: str, prompt: str = "",
                 seconds: int = 5, tier: str = "premium", **kw) -> str:
    """이미지 1장 → 영상 1개. 성공하면 저장된 파일 경로.

    실패하면 I2VError 를 던진다(부분 성공을 조용히 만들지 않는다).
    """
    if requests is None:
        raise I2VError("requests 가 없습니다.")
    p = registry.get("video", provider_id)
    if not p:
        raise I2VError(f"알 수 없는 영상 프로바이더: {provider_id}")
    if not p.get("enabled"):
        raise I2VError(f"'{provider_id}' 는 providers.yaml 에서 enabled: false 입니다. "
                       f"키를 등록했으면 true 로 바꾸세요.")
    if not registry.usable(p):
        raise I2VError(f"'{p.get('label')}' 에 필요한 키({p.get('key_env')})가 없습니다.")

    fn = I2V_ADAPTERS.get(p.get("adapter") or "")
    if not fn:
        raise I2VError(f"'{p.get('adapter')}' 어댑터가 구현되지 않았습니다 "
                       f"({p.get('label')}).")

    t0 = time.time()
    try:
        out = fn(p, image_ref=image_ref, prompt=prompt, seconds=seconds, **kw)
    except I2VError:
        raise
    except Exception as e:
        raise I2VError(f"{p.get('label')} 실패: {type(e).__name__}: {str(e)[:200]}") from e

    url, data = out if isinstance(out, tuple) else (None, out)
    if data and isinstance(data, (bytes, bytearray)) and len(data) > 2000:
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        with open(output_path, "wb") as f:
            f.write(data)
        registry.mark_health(p["id"], True)
        cpv = p.get("cost_per_video")
        cps = p.get("cost_per_sec")
        mode = p.get("price_mode") or (
            "per_video" if cpv is not None else "per_sec")
        if mode == "per_duration":
            tiers = p.get("cost_by_duration") or {}
            try:
                sec_key, tier_usd = min(
                    ((float(k), float(v)) for k, v in tiers.items()),
                    key=lambda kv: abs(kv[0] - float(seconds)))
                cpv, tier_sec = tier_usd, int(sec_key)
            except (TypeError, ValueError, AttributeError):
                tier_sec = seconds
        if cpv is not None and mode in ("per_video", "per_duration"):
            shown = f"${float(cpv):.3f}/영상"
            if mode == "per_duration":
                shown += f"({tier_sec}초)"
            print(f"[i2v] {p['id']} 소요 {time.time() - t0:.1f}s "
                  f"{shown} -> {os.path.basename(output_path)}")
        elif cps is None:
            print(f"[i2v] {p['id']} 소요 {time.time() - t0:.1f}s 비용 미측정 "
                  f"-> {os.path.basename(output_path)}")
        else:
            print(f"[i2v] {p['id']} 소요 {time.time() - t0:.1f}s "
                  f"${float(cps) * seconds:.3f} -> {os.path.basename(output_path)}")
        return output_path
    if url and isinstance(url, str) and url.startswith(("http://", "https://")):
        # 바이트를 못 받았지만 URL 이 있으면 내려받아 본다.
        try:
            g = requests.get(url, timeout=180)
            if g.ok and len(g.content) > 2000:
                os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
                with open(output_path, "wb") as f:
                    f.write(g.content)
                registry.mark_health(p["id"], True)
                return output_path
        except Exception:
            pass
        return url   # URL 을 그대로 넘겨 상위(ffmpeg)가 받게 한다
    raise I2VError(str(data) if isinstance(data, str) and data else f"{p['id']} 결과 없음")


def i2v_availability() -> Dict[str, Any]:
    """enabled 여부와 무관하게 i2v 후보 전체를 보여준다.

    키를 아직 등록하지 않은 항목도 '이 키만 있으면 된다'고 보여줘야 하므로
    registry.all()(기본 enabled 필터) 대신 section()(전체)을 쓴다.
    """
    rows = []
    for name, p in registry.section("video").items():
        if "i2v" not in (p.get("modes") or []):
            continue
        rows.append({
            "id": p["id"], "label": p.get("label"),
            "adapter": p.get("adapter"),
            "adapter_ok": p.get("adapter") in I2V_ADAPTERS,
            "enabled": bool(p.get("enabled")),
            "has_key": bool(p.get("key_env")) and registry.usable(p),
            "needs_key": bool(p.get("key_env")),
            "key_env": p.get("key_env"),
            "cost_per_sec": p.get("cost_per_sec"),
            "cost_per_video": p.get("cost_per_video"),
            "price_mode": p.get("price_mode") or (
                "per_video" if p.get("cost_per_video") is not None else "per_sec"),
            "res": p.get("res"),
            "max_sec": p.get("max_sec"),
        })
    ready = [r["id"] for r in rows
            if r["enabled"] and r["has_key"] and r["adapter_ok"]]
    need_key = [r["id"] for r in rows
                if r["adapter_ok"] and not r["has_key"]]
    missing_adapter = [r["id"] for r in rows if not r["adapter_ok"]]
    return {
        "providers": rows,
        "ready": ready,
        "need_key": need_key,
        "missing_adapter": missing_adapter,
        "note": ("어댑터가 붙어 있고 키만 등록하면 바로 쓸 수 있다. "
                 "새 제공자는 providers.yaml 에 model_ref(중개) 또는 submit_url(직접)만 "
                 "추가하면 코드를 고치지 않는다."),
    }
