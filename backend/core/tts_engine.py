import edge_tts
try:
    import azure.cognitiveservices.speech as speechsdk
    AZURE_SPEECH_AVAILABLE = True
except Exception:
    # ImportError 외 PyInstaller 동적 DLL 누락(PyInstallerImportError) 등도 수용.
    # Azure 미사용 환경·번들에서 안전하게 폴백한다.
    speechsdk = None  # type: ignore
    AZURE_SPEECH_AVAILABLE = False
import asyncio
import os
import httpx
from datetime import timedelta
import re
import json
import hashlib
import shutil
from moviepy import AudioFileClip
from .config_utils import load_config, get_asset_dir

# Optional imports for other providers
try:
    from openai import OpenAI
    OPENAI_AVAILABLE = True
except ImportError:
    OPENAI_AVAILABLE = False

try:
    import dashscope
    QWEN_AVAILABLE = True
except ImportError:
    QWEN_AVAILABLE = False

# Qwen 스타일 매핑 (Instruct 지침)
QWEN_STYLE_MAP = {
    'playful': "장난끼 넘치는 밝은 여성 목소리로 말해줘",
    'grandmother': "인자하고 따뜻한 할머니 목소리로 말해줘",
    'aunt': "엄격하고 차분한 아줌마 목소리로 말해줘",
    'friendly': "친절하고 푸근한 아저씨 목소리로 말해줘",
    'ryan': "자신감 있고 활기찬 성인 남성 목소리로 말해줘. 절대로 여성 목소리를 내지 마.",
    'uncle_fu': "중후하고 차분한 중년 남성 목소리로 말해줘. 절대로 여성 목소리를 내지 마.",
    'aiden': "밝고 친근한 청년 남성 목소리로 말해줘. 절대로 여성 목소리를 내지 마.",
    'neil': "차분하고 지적인 남성 목소리로 말해줘. 절대로 여성 목소리를 내지 마."
}


def time_str_to_delta(time_str):
    """00:00:00,000 형식의 문자열을 timedelta 객체로 변환"""
    hours, minutes, seconds_ms = time_str.split(':')
    seconds, milliseconds = seconds_ms.split(',')
    return timedelta(hours=int(hours), minutes=int(minutes), seconds=int(seconds), milliseconds=int(milliseconds))


def delta_to_time_str(td):
    """timedelta 객체를 00:00:00,000 형식의 문자열로 변환"""
    total_seconds = int(td.total_seconds())
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    seconds = total_seconds % 60
    milliseconds = int(td.microseconds / 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{milliseconds:03}"


def shift_srt_content(srt_content, time_offset):
    """SRT 내용의 타임스탬프를 time_offset만큼 이동"""
    lines = srt_content.strip().split('\n')
    new_lines = []

    # SRT 패턴: 00:00:00,000 --> 00:00:00,000
    time_pattern = re.compile(r'(\d{2}:\d{2}:\d{2},\d{3}) --> (\d{2}:\d{2}:\d{2},\d{3})')

    for line in lines:
        match = time_pattern.match(line)
        if match:
            start_str, end_str = match.groups()
            start_delta = time_str_to_delta(start_str) + time_offset
            end_delta = time_str_to_delta(end_str) + time_offset
            new_line = f"{delta_to_time_str(start_delta)} --> {delta_to_time_str(end_delta)}"
            new_lines.append(new_line)
        else:
            new_lines.append(line)

    return '\n'.join(new_lines) + '\n'


def clean_text(text):
    """지문 제거 및 텍스트 정제"""
    text = re.sub(r'\(.*?\)', '', text)
    text = re.sub(r'\[.*?\]', '', text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def adjust_audio_locally(input_path, output_path, rate_str="+0%", pitch_str="+0Hz"):
    """로컬에서 오디오 속도와 피치 조절 (FFmpeg 직접 사용)"""
    if not rate_str: rate_str = "+0%"
    if not pitch_str: pitch_str = "+0Hz"

    # 변경이 없는 경우 복사만 수행
    if (rate_str == "+0%" or rate_str == "0%") and (pitch_str == "+0Hz" or pitch_str == "0Hz"):
        if input_path != output_path:
            import shutil
            shutil.copy(input_path, output_path)
        return True

    try:
        import subprocess
        import imageio_ffmpeg
        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

        # 속도 조절 (rate)
        # rate_str 예: "+20%", "-10%"
        rate_val = 1.0
        if '%' in rate_str:
            try:
                val = float(rate_str.replace('%', '').replace('+', ''))
                rate_val = 1.0 + (val / 100.0)
            except: rate_val = 1.0

        # FFmpeg atempo 필터는 0.5 ~ 2.0 사이만 지원함. 범위를 벗어나면 여러 번 적용해야 함.
        filters = []
        if rate_val != 1.0:
            # 0.5 ~ 2.0 범위를 맞추기 위해 쪼개기
            temp_rate = rate_val
            while temp_rate > 2.0:
                filters.append("atempo=2.0")
                temp_rate /= 2.0
            while temp_rate < 0.5:
                filters.append("atempo=0.5")
                temp_rate /= 0.5
            filters.append(f"atempo={temp_rate:.2f}")

        # 피치 조절 (pitch) - FFmpeg 기본 필터로는 한계가 있지만 asetrate로 흉내 가능
        # 하지만 asetrate는 속도도 변하므로 다시 atempo로 보정해야 함
        # pitch_str 예: "+5Hz", "-2Hz" (대략적인 값)
        if 'HZ' in pitch_str.upper():
            try:
                pitch_val = float(pitch_str.upper().replace('HZ', '').replace('+', ''))
                if pitch_val != 0:
                    # 샘플 레이트 조절로 피치 변경 (기본 24000Hz 가정)
                    new_rate = 24000 + (pitch_val * 100)  # 간이 계산
                    if new_rate < 8000: new_rate = 8000
                    if new_rate > 48000: new_rate = 48000
                    filters.insert(0, f"asetrate={new_rate}")
                    # 샘플 레이트 변경으로 인한 속도 변화 보정
                    correction = 24000 / new_rate
                    filters.append(f"atempo={correction:.2f}")
            except: pass

        if not filters:
            import shutil
            shutil.copy(input_path, output_path)
            return True

        filter_str = ",".join(filters)
        cmd = [
            ffmpeg_exe, "-y", "-i", input_path,
            "-filter:a", filter_str,
            "-vn", output_path
        ]

        print(f"DEBUG: [LOCAL ADJUST] Running FFmpeg: {' '.join(cmd)}")
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")

        if result.returncode == 0:
            print(f"DEBUG: [LOCAL ADJUST] Success using FFmpeg! Saved to: {os.path.basename(output_path)}")
            return True
        else:
            print(f"DEBUG: [LOCAL ADJUST] FFmpeg failed: {result.stderr}")
            return False

    except Exception as e:
        print(f"Local audio adjustment failed: {str(e)}")
        return False

def create_ssml(text, voice, style="general", rate="+0%", pitch="+0Hz"):
    """Azure용 SSML 생성"""
    # 스타일 지원 여부 확인 (기본적으로 SunHi, Hyejin 등 일부만 지원)
    # 스타일이 "general"이거나 지원하지 않는 보이스인 경우 express-as 태그 제외
    style_voices = ['ko-KR-SunHiNeural', 'ko-KR-HyejinNeural', 'ko-KR-JiMinNeural', 'ko-KR-SeoyunNeural']

    if style == "general" or voice not in style_voices:
        return f"""
        <speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='ko-KR'>
            <voice name='{voice}'>
                <prosody rate='{rate}' pitch='{pitch}'>
                    {text}
                </prosody>
            </voice>
        </speak>
        """
    else:
        return f"""
        <speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xmlns:mstts='http://www.w3.org/2001/mstts' xml:lang='ko-KR'>
            <voice name='{voice}'>
                <mstts:express-as style='{style}'>
                    <prosody rate='{rate}' pitch='{pitch}'>
                        {text}
                    </prosody>
                </mstts:express-as>
            </voice>
        </speak>
        """


def get_audio_duration(file_path):
    """FFmpeg를 사용하여 오디오 파일의 길이를 초 단위로 반환 (ffprobe 대체)"""
    try:
        import subprocess
        import imageio_ffmpeg
        import re

        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        # ffmpeg -i 명령어로 파일 정보를 가져옴 (stderr에 출력됨)
        cmd = [ffmpeg_exe, "-i", file_path]
        result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore')

        # "Duration: 00:00:05.12" 형태의 문자열 찾기
        match = re.search(r"Duration:\s+(\d+):(\d+):(\d+\.\d+)", result.stderr)
        if match:
            hours = int(match.group(1))
            minutes = int(match.group(2))
            seconds = float(match.group(3))
            return hours * 3600 + minutes * 60 + seconds
    except Exception as e:
        print(f"DEBUG: Failed to get duration for {file_path}: {e}")
    return 0.0


async def azure_tts_worker(text, voice, output_path, config, rate="+0%", pitch="+0Hz"):
    """Azure SDK 또는 Cloudflare Worker 프록시를 이용한 TTS 생성"""
    use_proxy = config.get('use_cloudflare_tts_proxy', False)
    proxy_url = config.get('cloudflare_worker_url')

    # 1. Cloudflare Proxy 사용 시
    if use_proxy and proxy_url:
        print(f"DEBUG: Using Cloudflare TTS Proxy: {proxy_url}")
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    proxy_url,
                    json={
                        "text": text,
                        "voice": voice,
                        "rate": rate,
                        "pitch": pitch,
                        "format": "audio-24khz-48kbitrate-mono-mp3"
                        # 여기서 region을 보내지 않음으로써 Worker가 자신의 설정을 사용하게 함
                    },
                    timeout=30.0
                )
                if response.status_code == 200:
                    with open(output_path, "wb") as f:
                        f.write(response.content)
                    return True
                else:
                    print(f"ERROR: Cloudflare Proxy Error ({response.status_code}): {response.text}")
                    # 실패 시 SDK로 폴백 시도 (키가 있는 경우)
        except Exception as e:
            print(f"ERROR: Cloudflare Proxy Exception: {str(e)}")

    # 2. Azure SDK 사용 (키가 있는 경우)
    key = config.get('azure_speech_key')
    region = config.get('azure_speech_region', 'eastus')
    if not key: return False

    try:
        speech_config = speechsdk.SpeechConfig(subscription=key, region=region)
        speech_config.speech_synthesis_voice_name = voice
        audio_config = speechsdk.audio.AudioOutputConfig(filename=output_path)
        synthesizer = speechsdk.SpeechSynthesizer(speech_config=speech_config, audio_config=audio_config)
        ssml = create_ssml(text, voice, rate=rate, pitch=pitch)
        result = await asyncio.get_event_loop().run_in_executor(
            None, lambda: synthesizer.speak_ssml_async(ssml).get()
        )
        return result.reason == speechsdk.ResultReason.SynthesizingAudioCompleted
    except:
        return False


async def openai_tts_worker(text, voice, output_path, config):
    """OpenAI API를 이용한 TTS 생성"""
    if not OPENAI_AVAILABLE: return False
    api_key = config.get('openai_api_key')
    if not api_key: return False

    try:
        client = OpenAI(api_key=api_key)
        response = client.audio.speech.create(
            model="tts-1",
            voice=voice, # 'alloy', 'echo', 'fable', 'onyx', 'nova', 'shimmer'
            input=text
        )
        response.stream_to_file(output_path)
        return True
    except:
        return False


async def qwen_tts_worker(text, voice, output_path, config):
    """Qwen3-TTS (DashScope)를 이용한 TTS 생성"""
    if not QWEN_AVAILABLE: return False
    api_key = config.get('dashscope_api_key')
    if not api_key: return False

    try:
        from dashscope.audio.tts_v2 import SpeechSynthesizer
        import dashscope

        # API Key 설정 (전역 또는 인스턴스)
        dashscope.api_key = api_key

        # 스타일 분리 (예: sohee|playful)
        instruct = None
        if '|' in voice:
            voice, style_key = voice.split('|', 1)
            instruct = QWEN_STYLE_MAP.get(style_key)

        # 보이스 이름을 소문자로 변환 (DashScope는 소문자 권장)
        voice = voice.lower()

        # 남성 보이스인데 스타일(instruct)이 없는 경우 기본 남성 지침 추가
        if not instruct and voice in ['ryan', 'uncle_fu', 'aiden', 'neil']:
            instruct = QWEN_STYLE_MAP.get(voice)

        # Qwen3-TTS 모델 설정 (기본값: qwen3-tts-flash)
        model = config.get('qwen_model', 'qwen3-tts-flash')

        # dashscope SDK 버전에 따라 시그니처가 다르다.
        #   1.27.x : SpeechSynthesizer(model, voice, format=..., instruction=...)
        #            .call(text, timeout_millis=None)      ← voice 를 call 에 못 넘긴다
        #   구버전 : .call(text, voice=..., parameters=...)
        # 예전 코드는 .call(text, voice=voice) 로 호출해서
        # TypeError 로 항상 실패했다(설치된 1.27.6 기준).
        import inspect as _inspect
        # 인스턴스를 만들기 전에 클래스 메서드의 시그니처를 본다.
        try:
            call_sig = _inspect.signature(SpeechSynthesizer.call)
            call_accepts_voice = 'voice' in call_sig.parameters
        except (TypeError, ValueError):
            call_accepts_voice = False

        init_kwargs = {'model': model, 'voice': voice}
        if instruct:
            # 1.27.x 는 instruction 을 생성자에 받는다
            try:
                init_params = _inspect.signature(SpeechSynthesizer.__init__).parameters
                if 'instruction' in init_params:
                    init_kwargs['instruction'] = instruct
            except (TypeError, ValueError):
                pass
        try:
            synthesizer = SpeechSynthesizer(**init_kwargs)
        except TypeError:
            # 구버전은 생성자 인자가 다를 수 있으므로 최소 인자로 되돌린다
            synthesizer = SpeechSynthesizer(model=model, voice=voice)

        # 오디오 파일로 저장
        def run_call():
            print(f"DEBUG: DashScope Call - Voice: {voice}, Instruct: {instruct}")
            if call_accepts_voice:
                if instruct:
                    return synthesizer.call(text, voice=voice,
                                            parameters={'instruct': instruct})
                return synthesizer.call(text, voice=voice)
            if instruct and 'instruction' in init_kwargs:
                return synthesizer.call(text)
            if instruct:
                return synthesizer.call(text, parameters={'instruct': instruct})
            return synthesizer.call(text)

        audio = await asyncio.get_event_loop().run_in_executor(
            None,
            run_call
        )

        if audio:
            with open(output_path, "wb") as f:
                f.write(audio)
            return True
        return False
    except Exception as e:
        print(f"Qwen TTS Error: {e}")
        return False


async def minimax_tts_worker(text, voice, output_path, config):
    """MiniMax T2A v2를 이용한 TTS 생성. 실패 시 False (폴백 체인)."""
    api_key = config.get('minimax_api_key')
    if not api_key:
        return False
    try:
        import httpx
        model = config.get('minimax_tts_model', 'speech-2.5-hd')
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                'https://api.minimax.io/v1/t2a_v2',
                headers={
                    'Authorization': f'Bearer {api_key}',
                    'Content-Type': 'application/json',
                },
                json={
                    'model': model,
                    'text': text,
                    'stream': False,
                    'voice_setting': {'voice_id': voice, 'speed': 1.0, 'vol': 1.0, 'pitch': 0},
                    'audio_setting': {'sample_rate': 32000, 'bitrate': 128000, 'format': 'mp3'},
                },
            )
            if resp.status_code != 200:
                print(f"MiniMax TTS HTTP Error: {resp.status_code} {(resp.text or '')[:200]}")
                return False
            data = resp.json()
            if not isinstance(data, dict) or (data.get('base_resp') or {}).get('status_code') not in (0, None):
                # base_resp 없는 구버전 응답도 허용 (data.audio 존재 시)
                if not isinstance((data or {}).get('data'), dict):
                    print(f"MiniMax TTS API Error: {str(data)[:200]}")
                    return False
            audio_hex = ((data.get('data') or {}).get('audio') or '')
            if not audio_hex:
                print("MiniMax TTS Error: empty audio")
                return False
            with open(output_path, 'wb') as f:
                f.write(bytes.fromhex(audio_hex))
            return True
    except Exception as e:
        print(f"MiniMax TTS Error: {e}")
        return False


async def elevenlabs_tts_worker(text, voice, output_path, config):
    """ElevenLabs를 이용한 TTS 생성. 실패 시 False (폴백 체인)."""
    api_key = config.get('elevenlabs_api_key')
    if not api_key:
        return False
    try:
        import httpx
        model = config.get('elevenlabs_model', 'eleven_multilingual_v2')
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f'https://api.elevenlabs.io/v1/text-to-speech/{voice}',
                headers={
                    'xi-api-key': api_key,
                    'Content-Type': 'application/json',
                    'Accept': 'audio/mpeg',
                },
                json={
                    'text': text,
                    'model_id': model,
                    'voice_settings': {'stability': 0.5, 'similarity_boost': 0.75},
                },
            )
            if resp.status_code != 200:
                print(f"ElevenLabs TTS HTTP Error: {resp.status_code} {(resp.text or '')[:200]}")
                return False
            if not resp.content:
                print("ElevenLabs TTS Error: empty audio")
                return False
            with open(output_path, 'wb') as f:
                f.write(resp.content)
            return True
    except Exception as e:
        print(f"ElevenLabs TTS Error: {e}")
        return False


async def typecast_tts_worker(text, voice, output_path, config, timeout_sec=120):
    """Typecast speak+poll+download. 실패 시 False (폴백 체인)."""
    api_key = config.get('typecast_api_key')
    if not api_key:
        return False
    try:
        import httpx
        import asyncio
        headers = {'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'}
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                'https://typecast.ai/api/speak',
                headers=headers,
                json={
                    'text': text[:340],
                    'lang': 'auto',
                    'actor_id': voice,
                    'model_version': 'latest',
                    'xapi_hd': True,
                    'xapi_audio_format': 'mp3',
                    'volume': 100,
                    'speed_x': 1,
                    'tempo': 1,
                    'pitch': 0,
                },
            )
            if resp.status_code != 200:
                print(f"Typecast speak HTTP Error: {resp.status_code} {(resp.text or '')[:200]}")
                return False
            body = resp.json() if resp.content else {}
            result = (body.get('result') or {}) if isinstance(body, dict) else {}
            status_url = result.get('speak_v2_url') or result.get('speak_url')
            if not status_url:
                print(f"Typecast speak Error: no status url in {str(body)[:200]}")
                return False
            # 폴링: done까지 대기 후 audio_download_url 다운로드
            import time as _time
            deadline = _time.time() + timeout_sec
            audio_url = None
            while _time.time() < deadline:
                st = await client.get(status_url, headers={'Authorization': f'Bearer {api_key}'})
                if st.status_code != 200:
                    print(f"Typecast poll HTTP Error: {st.status_code}")
                    return False
                sbody = st.json() if st.content else {}
                sres = (sbody.get('result') or {}) if isinstance(sbody, dict) else {}
                status = str(sres.get('status') or '').lower()
                if status == 'done':
                    audio_url = sres.get('audio_download_url') or sres.get('audio_url')
                    break
                if status in ('failed', 'error', 'cancelled'):
                    print(f"Typecast speak failed with status: {status}")
                    return False
                await asyncio.sleep(3)
            if not audio_url:
                print("Typecast speak Error: timeout waiting for done")
                return False
            dl = await client.get(audio_url)
            if dl.status_code != 200 or not dl.content:
                print(f"Typecast download Error: {dl.status_code}")
                return False
            with open(output_path, 'wb') as f:
                f.write(dl.content)
            return True
    except Exception as e:
        print(f"Typecast TTS Error: {e}")
        return False


async def list_typecast_actors(config):
    """설정된 키로 Typecast actor 목록 조회. 실패 시 빈 리스트."""
    api_key = (config or {}).get('typecast_api_key')
    if not api_key:
        return []
    try:
        import httpx
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(
                'https://typecast.ai/api/actor',
                headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
            )
            if resp.status_code != 200:
                print(f"Typecast actors HTTP Error: {resp.status_code}")
                return []
            body = resp.json() if resp.content else {}
            result = body.get('result') if isinstance(body, dict) else None
            actors = result if isinstance(result, list) else (result.get('actors') if isinstance(result, dict) else [])
            out = []
            for a in actors or []:
                if not isinstance(a, dict):
                    continue
                aid = a.get('actor_id')
                if not aid:
                    continue
                name = a.get('name') or {}
                label = name.get('ko') or name.get('en') or aid
                out.append({'actor_id': aid, 'label': label})
            return out
    except Exception as e:
        print(f"Typecast actors Error: {e}")
        return []


# --- FFmpeg Auto-configuration for moviepy/pydub ---
def configure_ffmpeg():
    """moviepy와 pydub이 FFmpeg를 찾을 수 있도록 환경 설정"""
    try:
        import os
        import imageio_ffmpeg
        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()

        if ffmpeg_exe and os.path.exists(ffmpeg_exe):
            print(f"DEBUG: Found imageio-ffmpeg at: {ffmpeg_exe}")

            # 1. moviepy 설정 업데이트
            try:
                # moviepy 1.x
                from moviepy.config import change_settings
                change_settings({"FFMPEG_BINARY": ffmpeg_exe})
            except ImportError:
                # moviepy 2.x - 보통 자동으로 imageio_ffmpeg를 사용하지만 명시적으로는 다름
                # moviepy 2.x에서는 환경 변수를 통해 설정 가능
                os.environ["MOVIEPY_FFMPEG_BINARY"] = ffmpeg_exe
                print("DEBUG: moviepy 2.x detected, setting MOVIEPY_FFMPEG_BINARY env var")

            # 2. pydub을 위해 PATH에 추가
            ffmpeg_dir = os.path.dirname(ffmpeg_exe)
            if ffmpeg_dir not in os.environ["PATH"]:
                # 앞에 추가하여 우선순위 높임
                os.environ["PATH"] = ffmpeg_dir + os.pathsep + os.environ["PATH"]

            # 3. pydub 전용 설정
            from pydub import AudioSegment
            # converter와 ffprobe 직접 지정 (확장자 포함 여부 주의)
            AudioSegment.converter = ffmpeg_exe

            # ffprobe가 없는 경우 ffmpeg을 대신 사용하거나 
            # pydub이 ffmpeg을 ffprobe처럼 사용할 수 있도록 시도
            ffprobe_exe = ffmpeg_exe.replace("ffmpeg.exe", "ffprobe.exe").replace("ffmpeg", "ffprobe")
            if os.path.exists(ffprobe_exe):
                AudioSegment.ffprobe = ffprobe_exe
                print(f"DEBUG: ffprobe found at: {ffprobe_exe}")
            else:
                print("DEBUG: ffprobe not found in same directory.")

            print("DEBUG: FFmpeg configured successfully using imageio-ffmpeg")
            return True
    except Exception as e:
        print(f"DEBUG: Failed to auto-configure FFmpeg: {e}")
    return False


# 초기화 시점에 설정 실행
configure_ffmpeg()

from pydub import AudioSegment

# Edge 폴백용 성별 힌트. 'female' 을 먼저 본다. 'female-shaonv' 안에
# 'male' 이 들어 있어서 예전엔 여성 선택이 남성 폴백으로 갔다 (실측 버그).
# 태희(TaeHee)는 여성인데 남성 목록에 있어서 같이 고친다.
_EDGE_FEMALE_HINTS = ['female', '여성', '소녀', 'girl', 'sunhi', 'jimin',
                      'seohyeon', 'yujin', 'hyejin', 'jiyoon', 'seoyun',
                      'taehee', 'tianmei', 'tianxian', 'yue', 'shaonv']
_EDGE_MALE_HINTS = ['male-qn', '남성', 'injoon', 'bongjin', 'gookmin',
                    'hyunsu', 'kiwoong', 'jinwoo', 'jingying', 'qingse']


def edge_fallback_voice(voice: str) -> str:
    """Edge 호출 실패 시 같은 성별의 기본 목소리를 돌려준다."""
    v = (voice or "").lower()
    if any(k in v for k in _EDGE_FEMALE_HINTS):
        return "ko-KR-SunHiNeural"
    if any(k in v for k in _EDGE_MALE_HINTS):
        return "ko-KR-InJoonNeural"
    if 'neural' in v:
        return "ko-KR-InJoonNeural"
    return "ko-KR-SunHiNeural"


async def edge_tts_worker(text, voice, output_path, rate="+0%", pitch="+0Hz"):
    """Edge TTS를 이용한 무료 클라우드 TTS 생성"""
    try:
        # Edge TTS 파라미터 정규화
        edge_rate = rate if rate else "+0%"
        edge_pitch = pitch if pitch else "+0Hz"

        print(f"DEBUG: edge_tts_worker - Voice: {voice}, Rate: {edge_rate}, Pitch: {edge_pitch}")

        communicate = edge_tts.Communicate(text, voice, rate=edge_rate, pitch=edge_pitch)
        await communicate.save(output_path)
        return True
    except Exception as e:
        print(f"Edge TTS error for {voice}: {str(e)}. Trying fallback.")
        fallback_voice = edge_fallback_voice(voice)

        if voice != fallback_voice:
            try:
                print(f"DEBUG: edge_tts_worker fallback to {fallback_voice}")
                communicate = edge_tts.Communicate(text, fallback_voice, rate=rate, pitch=pitch)
                await communicate.save(output_path)
                return True
            except Exception as e2:
                print(f"Edge TTS fallback failed: {str(e2)}")
                return False
        return False


async def gtts_worker(text, voice, output_path, config=None, rate="+0%", pitch="+0Hz"):
    """gTTS(구글 번역 음성) 무료 최후 수단. 키 불필요, 속도/피치 미지원.

    왜: Edge가 403으로 막힌 환경에서는 유료 키가 없어도 내레이션이
    전멸한다. gTTS는 기계음이지만 '소리가 난다'는 보장이 최우선이다.
    그래서 체인 1순위가 아니라 맨 끝에서만 쓴다.
    rate/pitch는 여기서 안 건드린다. 호출자가 adjust_audio_locally로
    후처리한다 (preview step 4와 같은 패턴).
    """
    try:
        import gtts as _gtts
    except ImportError:
        print("gTTS not installed (pip install gtts). Skipping fallback.")
        return False
    try:
        t = (text or "").strip()
        if not t:
            return False
        _gtts.gTTS(text=t, lang="ko").save(output_path)
        import os
        ok = os.path.exists(output_path) and os.path.getsize(output_path) > 0
        if ok:
            print(f"DEBUG: gTTS success ({os.path.getsize(output_path)}B, 기계음)")
        return ok
    except Exception as e:
        print(f"gTTS error: {type(e).__name__} {e}")
        return False


_SUPERTONIC_VOICES = ("M1", "M2", "M3", "M4", "M5",
                      "F1", "F2", "F3", "F4", "F5")
_SUPERTONIC_TTS = None


def _supertonic_engine():
    """로컬 Supertonic 엔진을 1개만 띄워 재사용한다 (초기 1초)."""
    global _SUPERTONIC_TTS
    if _SUPERTONIC_TTS is None:
        from supertonic import TTS
        _SUPERTONIC_TTS = TTS()
    return _SUPERTONIC_TTS


def _supertonic_voice(voice: str) -> str:
    """앱 음성 이름 → Supertonic 목소리(M1~M5/F1~F5).

    네이티브 이름이면 그대로, ko-KR-*Neural 이면 성별로 매핑한다.
    기본은 F1 (앱 기본 목소리 선희가 여성이라 같은 쪽으로).
    """
    v = (voice or "").strip()
    if v in _SUPERTONIC_VOICES:
        return v
    vl = v.lower()
    if any(k in vl for k in _EDGE_MALE_HINTS) \
            and not any(k in vl for k in _EDGE_FEMALE_HINTS):
        return "M1"
    return "F1"


def _supertonic_speed(rate: str) -> float:
    """'+15%' → 1.15. 파싱 안 되면 1.0."""
    import re as _re
    m = _re.match(r"\s*([+-]?\d+)\s*%", rate or "")
    if not m:
        return 1.0
    try:
        return min(2.0, max(0.5, 1.0 + int(m.group(1)) / 100.0))
    except ValueError:
        return 1.0


async def supertonic_tts_worker(text, voice, output_path, config=None,
                                rate="+0%", pitch="+0Hz"):
    """Supertonic 3 (로컬·무료) TTS. 키·네트워크 불필요.

    왜: Edge가 403으로 막히고 유료 키가 없을 때 쓸 유일한 고품질 경로다.
    실측 2026-10-12: 4.2초 문장 1.8초 합성, 로컬 ONNX.
    pitch는 미지원(무시). 출력 확장자에 맞춰 mp3/wav로 저장한다.
    """
    try:
        tts = _supertonic_engine()
    except ImportError:
        print("supertonic not installed (pip install supertonic).")
        return False
    except Exception as e:
        print(f"Supertonic init failed: {type(e).__name__} {e}")
        return False
    try:
        t = (text or "").strip()
        if not t:
            return False
        style = tts.get_voice_style(_supertonic_voice(voice))
        wav, _dur = tts.synthesize(t, style, lang="ko",
                                   speed=_supertonic_speed(rate))
        import os
        import tempfile
        fd, tmp_wav = tempfile.mkstemp(prefix="ston_", suffix=".wav")
        os.close(fd)
        try:
            tts.save_audio(wav, tmp_wav)
            ext = (os.path.splitext(output_path)[1] or ".mp3").lower().lstrip(".")
            if ext == "wav":
                import shutil
                shutil.move(tmp_wav, output_path)
            else:
                from pydub import AudioSegment
                AudioSegment.from_wav(tmp_wav).export(
                    output_path, format=ext if ext in ("mp3", "ogg", "flac") else "mp3")
        finally:
            if os.path.exists(tmp_wav):
                os.remove(tmp_wav)
        ok = os.path.exists(output_path) and os.path.getsize(output_path) > 1000
        if ok:
            print(f"DEBUG: Supertonic success ({os.path.getsize(output_path)}B)")
        return ok
    except Exception as e:
        print(f"Supertonic error: {type(e).__name__} {e}")
        return False


def trim_edge_silence(segment, thresh_db=-50, min_silence_ms=120, cushion_ms=50,
                      min_keep_ms=400):
    """세그먼트 '앞/뒤' 무음만 자른다. 내부 호흡은 절대 건드리지 않는다.

    왜: create_audio_and_srt 는 캡션마다 따로 합성해 이어붙인다.
    Edge TTS 세그먼트实测 앞 0.23초 / 뒤 0.90초 패딩이 붙는다(2026-09 실측).
    장면이 6개면 약 8초가 장면 경계에서 그냥 죽는다.

    왜 내부는 안 자르는가: 마침표·쉼표 위치의 멈춤은 자연스러운 호흡이다.
    자르면 기계가 급하게 읽는 느낌이 나고, '생성·직접 입력' 같은 ASMR 홀드
    의도가 깨진다. 앞뒤만 잘라야 '장면 사이 공백'만 줄고 말의 리듬은 산다.

    cushion_ms 만큼은 남긴다. 0으로 자르면 첫 음절이 잘려 clicks 가 난다.
    """
    try:
        from pydub.silence import detect_nonsilent
    except Exception:
        return segment, 0, 0
    if segment is None or len(segment) == 0:
        return segment, 0, 0
    try:
        spans = detect_nonsilent(segment, min_silence_len=min_silence_ms,
                                 silence_thresh=thresh_db)
    except Exception:
        return segment, 0, 0
    if not spans:
        return segment, 0, 0

    head_ms = max(0, int(spans[0][0]))
    tail_ms = max(0, int(len(segment) - spans[-1][1]))
    # 패딩이 애매하면(거의 없으면) 건드리지 않는다 — 임계값 때문에 잘리면 더 나쁘다.
    if head_ms < min_silence_ms and tail_ms < min_silence_ms:
        return segment, 0, 0

    # '패딩을 모두 자되 cushion 만큼은 남긴다'.
    # min()을 쓰면 아무리 패딩이 길어도 cushion 만큼만 잘라버린다(실측 1.04초 중
    # 0.10초만 제거). 그래서 max()로 '패딩 − cushion' 만큼을 잘라야 한다.
    start = max(0, head_ms - cushion_ms)
    end = len(segment) - max(0, tail_ms - cushion_ms)
    if end - start < min_keep_ms:
        return segment, 0, 0
    trimmed = segment[start:end]
    if len(trimmed) == 0 or len(trimmed) == len(segment):
        return segment, 0, 0
    return trimmed, start, len(segment) - end


# ── 자막 청크 분할 + 쉼 반영 타이밍 ──────────────────────────────
# 프론트 utils/subtitleSplit.ts와 같은 규칙 (목표 12자·상한 12자 엄수).
# 상한을 엄수하는 이유: 여기서 쉼 반영 타이밍을 재서 emit하는데,
# 로드가 상한 초과분을 재분할하면(글자수 비례) 쉼 반영이 깨진다.
# 프론트는 상한 이하 청크를 그대로 두므로 여기서 잰 시간이 살아남는다.
_CAP_TARGET = 12
_CAP_PUNCT = ",.!?…~"
# 절대 청크 첫 어절이 되면 안 되는 말들 (조사·어미·의존 기능어).
_NO_START = frozenset(
    "은 는 이 가 을 를 에 의 도 만 요 다 고 야 로 으로 과 와 에서 에게 한테 께 "
    "부터 까지 조차 마저 밖에 뿐 라도 이나 나 처럼 만큼 보다 하고 "
    "습니다 입니다 었다 겠다 겠 었 네 데 지 죠 게 껄 려고 며 면서 으니 니까 지만".split())
# 조각 끝에 단독으로 오면 어색한 의존 어절 (TS DEPENDENT_WORDS와 동일).
_DEPENDENT = frozenset(
    "더 덜 안 못 잘 또 막 꼭 참 새 헌 첫 맨 각 매 이 그 저 전 현 본 당 타 "
    "고급 최고 최신 인기 전체 해당".split())


def _cap_is_end(word: str) -> bool:
    import re as _re
    return bool(_re.search(r"[,.!?~…]+$", word or ""))


def _cap_pack(text: str, max_chars: int) -> list:
    """어절 탐욕 채우기. 구두점 닫힘 끌어오기·의존어 밀어내기는 상한 안에서만."""
    words = (text or "").split(" ")
    chunks: list = []
    i, n, guard = 0, len(words), 0
    while i < n and guard < 1000:
        guard += 1
        cur = words[i]
        i += 1
        if len(cur) > max_chars:  # 한 어절이 상한 초과면 강제 절단
            while len(cur) > max_chars:
                chunks.append(cur[:max_chars])
                cur = cur[max_chars:]
        while i < n and len(cur + " " + words[i]) <= max_chars:
            cur = cur + " " + words[i]
            i += 1
        if i < n:  # 끌어오기: 다음 어절이 구를 닫으면 상한 안에서 합침
            toks = cur.split(" ")
            if toks and not _cap_is_end(toks[-1]) and _cap_is_end(words[i]) \
                    and len(cur + " " + words[i]) <= max_chars:
                cur = cur + " " + words[i]
                i += 1
        toks = cur.split(" ")  # 밀어내기: 의존 어절 꼬리는 다음 조각으로
        if i < n and len(toks) > 1 and (toks[-1].endswith(",") or toks[-1] in _DEPENDENT):
            i -= 1
            cur = " ".join(toks[:-1])
        if cur:
            chunks.append(cur)
        elif i < n:  # 빈 조각 방지
            chunks.append(words[i])
            i += 1
    return [c for c in chunks if c]


def _cap_fix_tail(chunks: list, max_chars: int) -> list:
    """막조각 5자 미만 병합 + NO_START 시작이면 윗조각 끝어절 내림 (상한 엄수)."""
    import re as _re
    chunks = list(chunks)
    # 병합해도 상한을 넘으면 그대로 둔다 (짧은 꼬리보다 타이밍 보존이 우선)
    while len(chunks) >= 2 and len(chunks[-1]) < 5 \
            and len(chunks[-2] + " " + chunks[-1]) <= max_chars:
        tail = chunks.pop()
        chunks[-1] = chunks[-1] + " " + tail
    if len(chunks) >= 2:
        last = chunks[-1].split(" ")
        prev = chunks[-2].split(" ")
        if len(last) > 1 and (len(last[0]) <= 1
                              or _re.match(r"^[,.!?~…]", last[0])
                              or last[0] in _NO_START) \
                and len(prev) > 1 \
                and len(prev[-1] + " " + chunks[-1]) <= max_chars:
            moved = prev.pop()
            chunks[-2] = " ".join(prev)
            chunks[-1] = moved + " " + chunks[-1]
            if not chunks[-2]:
                del chunks[-2]
    return chunks


def _cap_repair(chunks: list, max_chars: int) -> list:
    """NO_START로 시작하는 청크 수리 (뒤로 붙이기 우선, 상한 엄수)."""
    chunks = list(chunks)
    i = 1
    while i < len(chunks):
        toks = chunks[i].split(" ")
        if len(toks) > 1 and toks[0] in _NO_START:
            if len(chunks[i - 1] + " " + toks[0]) <= max_chars:
                chunks[i - 1] = chunks[i - 1] + " " + toks[0]
                chunks[i] = " ".join(toks[1:])
                if not chunks[i]:
                    del chunks[i]
                    i -= 1
            else:
                prev = chunks[i - 1].split(" ")
                if len(prev) > 1:
                    moved = prev.pop()
                    if len(moved + " " + chunks[i]) <= max_chars:
                        chunks[i - 1] = " ".join(prev)
                        chunks[i] = moved + " " + chunks[i]
                        if not chunks[i - 1]:
                            del chunks[i - 1]
                            i -= 1
        i += 1
    return [c for c in chunks if c]


def _split_caption_chunks(text: str, max_chars: int = _CAP_TARGET) -> list:
    """한 씬 문장 → 의미 단위 한 줄 청크 목록 (전부 상한 이하 보장)."""
    import re as _re
    chunks: list = []
    for seg in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        t = _re.sub(r"\s+", " ", seg).strip()
        if not t:
            continue
        if len(t) <= max_chars:
            chunks.append(t)
            continue
        parts = _re.split(r"([,.!?~…]+)", t)
        clauses = []
        for k in range(0, len(parts), 2):
            seg2 = ((parts[k] if k < len(parts) else "")
                    + (parts[k + 1] if k + 1 < len(parts) else "")).strip()
            if seg2:
                clauses.append(seg2)
        if len(clauses) <= 1:
            chunks.extend(_cap_repair(_cap_fix_tail(_cap_pack(t, max_chars), max_chars), max_chars))
            continue
        cur = ""
        for c in clauses:
            if len(c) > max_chars:
                if cur:
                    chunks.append(cur)
                    cur = ""
                chunks.extend(_cap_repair(
                    _cap_fix_tail(_cap_pack(c, max_chars), max_chars), max_chars))
                continue
            if not cur:
                cur = c
            elif len(cur + " " + c) <= max_chars:
                cur = cur + " " + c
            else:
                chunks.append(cur)
                cur = c
        if cur:
            chunks.append(cur)
        chunks = _cap_repair(_cap_fix_tail(chunks, max_chars), max_chars)
    return chunks


def _internal_pauses(segment) -> list:
    """세그먼트 내부 쉼(구두점 휴지) 길이 목록 (초, 순서대로). 앞뒤 패딩 제외."""
    try:
        from pydub.silence import detect_nonsilent
        spans = detect_nonsilent(segment, min_silence_len=150, silence_thresh=-45)
        if len(spans) <= 1:
            return []
        gaps = []
        for a, b in zip(spans, spans[1:]):
            g = (b[0] - a[1]) / 1000.0
            if g >= 0.15:
                gaps.append(round(g, 3))
        return gaps
    except Exception:
        return []


def _alloc_chunk_times(chunks: list, total_sec: float, pauses: list) -> list:
    """청크별 표시 길이 배분. 쉼은 구두점 뒤 경계에 순서대로 붙이고,
    남은 말하기 시간은 글자수 비례. 합은 total_sec와 정확히 일치."""
    n = len(chunks)
    if n <= 1:
        return [max(0.0, float(total_sec or 0))]
    alloc = [0.0] * (n - 1)
    punct = [i for i in range(n - 1)
             if chunks[i] and chunks[i][-1] in _CAP_PUNCT]
    for k, g in enumerate(pauses or []):
        if k < len(punct):
            alloc[punct[k]] += g
        elif alloc:
            alloc[-1] += g
    psum = sum(alloc)
    if psum >= total_sec and psum > 0:  # 쉼이 전체를 먹으면 절반으로 축소
        f = (total_sec * 0.5) / psum
        alloc = [a * f for a in alloc]
        psum = sum(alloc)
    speech = max(0.0, total_sec - psum)
    tot_c = sum(len(c) for c in chunks) or 1
    durs = [speech * len(c) / tot_c for c in chunks]
    for i in range(n - 1):
        durs[i] += alloc[i]
    durs = [max(0.3, d) for d in durs]  # 청크 하한 (프론트와 동일)
    s = sum(durs)
    if s > 0 and abs(s - total_sec) > 1e-6:
        f = total_sec / s
        durs = [d * f for d in durs]
    return durs


def _chunk_srt_entries(text: str, segment, start_td, total_sec: float) -> list:
    """한 씬 → [(청크, 시작, 끝)]. 쉼 반영, 마지막 끝은 씬 끝 고정."""
    from datetime import timedelta as _td
    chunks = _split_caption_chunks(text)
    if len(chunks) <= 1:
        return [(text, start_td, start_td + _td(seconds=total_sec))]
    try:
        pauses = _internal_pauses(segment)
    except Exception:
        pauses = []
    durs = _alloc_chunk_times(chunks, total_sec, pauses)
    out, t = [], start_td
    for i, c in enumerate(chunks):
        e = t + _td(seconds=durs[i]) if i < len(chunks) - 1 \
            else start_td + _td(seconds=total_sec)
        out.append((c, t, e))
        t = e
    return out


async def create_audio_and_srt(script_data, voice_map, output_name, output_dir=None, engine=None,
                         gap_duration=0.3, rate=None, pitch=None, voice_pitch=None,
                         voice_styles=None, tts_provider=None, tts_tier=None,
                         router=None, progress_callback=None,
                         use_azure_tts=None, use_azure=False,
                         use_openai_tts=None, use_qwen_tts=None,
                         trim_edges=True):
    """전체 스크립트를 음성 파일로 만들고 SRT 자막 생성. gap_duration은 문장 간 무음 간격(초)

    tts_provider
        providers.yaml 의 TTS id 를 주면 core/tts_router.py 가 그 프로바이더로
        생성한다(키는 암호화 저장소에서, 음성 이름은 프로바이더 규약으로 자동 변환).
        주지 않으면 아래의 기존 폴백 체인(edge → azure → qwen ...)을 그대로 쓴다.
    """
    import hashlib
    import shutil
    import io
    from pydub import AudioSegment

    config = load_config()

    # Edge 제거됨(2026-11-01). 옛 클라이언트·테스트가 engine='edge' 로 보내면
    # 무료 로컬(Supertonic)로 받는다. 조용히 바꾸는 게 끊기는 것보다 낫다.
    if engine == "edge":
        print("DEBUG: engine='edge' 요청 → supertonic 으로 대체 (Edge 제거됨)")
        engine = "supertonic"

    # tts_provider 가 지정되면 라우터가 워커를 직접 고른다.
    router_mode = bool(tts_provider)
    router = None
    if router_mode:
        try:
            from . import tts_router
            router = tts_router
        except ImportError:
            from core import tts_router as router

    use_azure = (config.get('use_azure_tts', False) and config.get('azure_speech_key')) or \
                (config.get('use_cloudflare_tts_proxy', False) and config.get('cloudflare_worker_url'))

    if output_dir:
        audio_dir = output_dir
    else:
        audio_dir = os.path.join(get_asset_dir(), "audio")
    os.makedirs(audio_dir, exist_ok=True)

    # 캐시 디렉토리 생성
    cache_dir = os.path.join(get_asset_dir(), "tts_cache")
    os.makedirs(cache_dir, exist_ok=True)

    final_audio_path = os.path.join(audio_dir, f"{output_name}.mp3")
    final_srt_path = os.path.join(audio_dir, f"{output_name}.srt")

    combined_audio = AudioSegment.empty()
    combined_srt_lines = []
    current_time_offset = timedelta(seconds=0)

    # 무음 세그먼트 생성
    silence = AudioSegment.silent(duration=int(gap_duration * 1000))

    if isinstance(script_data, str):
        script_data = [{'speaker': 'Narrator', 'text': script_data}]
        voice_map = {'Narrator': voice_map} if isinstance(voice_map, str) else voice_map

    total_lines = len(script_data)
    _saved_total = 0.0
    srt_no = 0  # 청크 분할로 엔트리가 늘어나므로 별도 순번
    print(f"DEBUG: Starting TTS generation for {total_lines} lines")
    try:
        for idx, line_item in enumerate(script_data):
            # [추가] 매 루프마다 취소 여부 확인
            if progress_callback:
                # 40% ~ 70% 사이에서 진행률 표시
                progress_val = 40 + int((idx / total_lines) * 30)
                # progress_callback 내부에서 cancel_requested를 체크하고 
                # asyncio.CancelledError를 발생시키도록 되어 있음 (main.py 참조)
                await progress_callback(progress_val, f"음성 생성 중... ({idx+1}/{total_lines})")

            speaker = line_item.get('speaker', 'Narrator')
            raw_text = line_item.get('text', '')
            text_to_speak = clean_text(raw_text)
            # 빈 내레이션 = 의도된 무음 홀드 구간 (ASMR용). hold_sec만큼 무음 + 자막 표시
            hold_sec = 0
            try:
                hold_sec = float(line_item.get('hold_sec') or 0)
            except (TypeError, ValueError):
                hold_sec = 0
            hold_sec = min(max(hold_sec, 0), 15.0)
            if not text_to_speak:
                if hold_sec >= 1.0:
                    hold_subtitle = str(line_item.get('subtitle') or '').strip()
                    hold_seg = AudioSegment.silent(duration=int(hold_sec * 1000))
                    combined_audio += hold_seg
                    start_time = current_time_offset
                    end_time = current_time_offset + timedelta(seconds=hold_sec)
                    if hold_subtitle:
                        srt_no += 1
                        srt_line = f"{srt_no}\n{delta_to_time_str(start_time)} --> {delta_to_time_str(end_time)}\n{hold_subtitle}\n\n"
                        combined_srt_lines.append(srt_line)
                    if idx < total_lines - 1:
                        combined_audio += silence
                        current_time_offset = end_time + timedelta(seconds=gap_duration)
                    else:
                        current_time_offset = end_time
                    print(f"DEBUG: Silent hold {hold_sec}s at index {idx} (subtitle: {hold_subtitle[:20] if hold_subtitle else '-'})")
                    continue
                print(f"DEBUG: Skipping empty text at index {idx}")
                continue

            voice = voice_map.get(speaker, "ko-KR-SunHiNeural")

            # speaker_settings가 있으면 해당 화자의 rate, pitch 적용
            current_rate = rate
            current_pitch = pitch
            if isinstance(voice_map, dict) and 'settings' in voice_map:
                speaker_settings = voice_map['settings'].get(speaker, {})
                current_rate = speaker_settings.get('rate', rate)
                current_pitch = speaker_settings.get('pitch', pitch)

            # 캐시 키 생성 (텍스트, 목소리, 엔진, 속도, 피치 조합)
            # tts_provider 도 캐시 키에 넣어야 한다. 같은 문장을 Edge 와 Qwen 으로
            # 각각 생성하면 캐시가 서로 덮어써서 "무료로 Qwen 음성" 이 나온다.
            _eng_key = tts_provider or engine
            cache_key = hashlib.md5(f"{text_to_speak}_{voice}_{_eng_key}_{current_rate}_{current_pitch}".encode()).hexdigest()
            cache_path = os.path.join(cache_dir, f"{cache_key}.mp3")

            # 베이스 캐시 키 (속도/피치 제외 - 로컬 처리용)
            base_cache_key = hashlib.md5(f"{text_to_speak}_{voice}_{_eng_key}_+0%_+0Hz".encode()).hexdigest()
            base_cache_path = os.path.join(cache_dir, f"{base_cache_key}.mp3")

            temp_segment_path = os.path.join(audio_dir, f"temp_{idx}.mp3")

            success = False

            # 0. Edge 제거됨(2026-11-01) — 무료 기본은 Supertonic(로컬)이다.
            #    베이스 캐시가 있으면 로컬 조절부터 시도한다(0 토큰).
            is_edge = False

            # 1. 완전 일치 캐시 확인 (0 토큰)
            if os.path.exists(cache_path) and os.path.getsize(cache_path) > 0:
                print(f"DEBUG: Using exact cached TTS segment: {cache_key}")
                shutil.copy(cache_path, temp_segment_path)
                success = True

            # 2. 베이스 캐시가 있으면 로컬 처리 시도 (0 토큰)
            if not success and not is_edge and os.path.exists(base_cache_path) and os.path.getsize(base_cache_path) > 0:
                print(f"DEBUG: Base audio exists. Adjusting locally (0 Tokens): {base_cache_key}")
                success = adjust_audio_locally(base_cache_path, temp_segment_path, current_rate, current_pitch)
                if success:
                    # 로컬 처리된 결과도 캐시 저장
                    shutil.copy(temp_segment_path, cache_path)

            # 3. 캐시가 없으면 생성 (최초 1회만 토큰 소모)
            if not success:
                # 3.0 라우터 모드 (providers.yaml 이 워커를 고른다)
                if router_mode:
                    try:
                        print(f"DEBUG: tts_router -> {tts_provider} idx={idx} voice={voice}")
                        ok, detail = await router.synthesize(
                            text_to_speak, base_cache_path,
                            provider_id=tts_provider,
                            voice=voice, rate=current_rate, pitch=current_pitch,
                            tier=tts_tier,
                        )
                        if ok:
                            # rate/pitch 가 기본값이면 cache_key == base_cache_key 다.
                            # 이때 shutil.copy 는 "같은 파일" 이라고 예외를 낸다.
                            if os.path.abspath(base_cache_path) != os.path.abspath(cache_path):
                                shutil.copy(base_cache_path, cache_path)
                            success = True
                            print(f"DEBUG: tts_router OK: {detail}")
                        else:
                            print(f"DEBUG: tts_router FAIL: {detail}")
                    except Exception as e:
                        print(f"DEBUG: tts_router exception idx={idx}: {e}")
                        success = False

                # 3.0b Supertonic 직접 생성 (로컬·무료 기본). Edge 제거됨(2026-11-01).
                if not success and not router_mode:
                    try:
                        print(f"DEBUG: Supertonic Direct Generation - Index: {idx}, Voice: {voice}, Rate: {current_rate}, Pitch: {current_pitch}")
                        success = await supertonic_tts_worker(
                            text_to_speak, voice, temp_segment_path, None,
                            rate=current_rate, pitch=current_pitch)

                        if success and os.path.exists(temp_segment_path) and os.path.getsize(temp_segment_path) > 0:
                            # 생성된 파일 캐시 저장
                            shutil.copy(temp_segment_path, cache_path)
                        else:
                            print(f"DEBUG: Supertonic via worker failed to create segment file for index {idx}")
                            success = False
                    except Exception as e:
                        print(f"DEBUG: Supertonic Exception in create_audio_and_srt for index {idx}: {e}")
                        success = False

                # 3.1 유료 엔진용 베이스 버전 생성 (토큰 1회만 소모)
                # 라우터 모드에서는 이미 처리했으므로 건너뛴다(중복 과금 방지).
                if not success and not router_mode:
                        print(f"DEBUG: Generating base audio (1 Token) to allow free future adjustments: {base_cache_key}")
                        base_success = False

                        # 3.1.1 OpenAI Base
                        if not base_success and (engine == 'openai' or (not engine and config.get('use_openai_tts'))):
                            if config.get('openai_api_key'):
                                base_success = await openai_tts_worker(text_to_speak, voice, base_cache_path, config)

                        # 3.1.2 Azure Base
                        if not base_success and (engine == 'azure' or (not engine and use_azure)):
                            base_success = await azure_tts_worker(text_to_speak, voice, base_cache_path, config, rate="+0%", pitch="+0Hz")
                        # 3.1.3 Qwen Base
                        if not base_success and (engine == 'qwen' or (not engine and config.get('use_qwen_tts'))):
                            if config.get('dashscope_api_key'):
                                base_success = await qwen_tts_worker(text_to_speak, voice, base_cache_path, config)

                        # 3.1.4 MiniMax Base
                        if not base_success and engine == 'minimax':
                            base_success = await minimax_tts_worker(text_to_speak, voice, base_cache_path, config)

                        # 3.1.5 ElevenLabs Base
                        if not base_success and engine == 'elevenlabs':
                            base_success = await elevenlabs_tts_worker(text_to_speak, voice, base_cache_path, config)

                        # 3.1.6 Typecast Base
                        if not base_success and engine == 'typecast':
                            base_success = await typecast_tts_worker(text_to_speak, voice, base_cache_path, config)

                        # 3.1.7 Supertonic Base (로컬·무료). 속도 중립(+0%)으로 만들고
                        # 아래 3.2에서 로컬 조절한다 (이중 적용 방지).
                        if not base_success:
                            try:
                                base_success = await supertonic_tts_worker(
                                    text_to_speak, voice, base_cache_path, None,
                                    rate="+0%", pitch="+0Hz")
                            except Exception as e:
                                print(f"DEBUG: Supertonic Base failed for index {idx}: {e}")

                        # 3.1.9 gTTS Base (최후 수단·기계음)
                        if not base_success:
                            try:
                                base_success = await gtts_worker(
                                    text_to_speak, voice, base_cache_path, None)
                            except Exception as e:
                                print(f"DEBUG: gTTS Base failed for index {idx}: {e}")

                        # 3.2 베이스 생성 성공했으면 로컬 조절
                        if base_success and os.path.exists(base_cache_path):
                            success = adjust_audio_locally(base_cache_path, temp_segment_path, current_rate, current_pitch)
                            if success:
                                shutil.copy(temp_segment_path, cache_path)

            if success:
                print(f"DEBUG: Segment {idx} success. File size: {os.path.getsize(temp_segment_path)}")

                # pydub은 ffprobe가 없으면 MP3를 직접 읽지 못하므로 WAV로 변환 후 로드
                temp_wav_path = temp_segment_path.replace(".mp3", ".wav")
                try:
                    import subprocess
                    import imageio_ffmpeg
                    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
                    subprocess.run([ffmpeg_exe, "-y", "-i", temp_segment_path, temp_wav_path], capture_output=True)

                    if os.path.exists(temp_wav_path):
                        with open(temp_wav_path, 'rb') as _wf:
                            segment = AudioSegment.from_wav(_wf)

                        # 앞/뒤 패딩 제거(내부 호흡은 유지). 2026-09 실측:
                        # Edge TTS 세그먼트당 앞 0.23초 + 뒤 0.90초가 죽은 공백이었다.
                        # duration_sec 를 '잘린 뒤' 길이로 다시 잡아야 SRT 싱크가
                        # 어긋나지 않는다(원본 mp3 기준으로 재면 자막이 늦어진다).
                        if trim_edges:
                            segment, cut_head, cut_tail = trim_edge_silence(segment)
                            if cut_head or cut_tail:
                                _saved = (cut_head + cut_tail) / 1000.0
                                _saved_total += _saved
                                print(f"DEBUG: [TTS EdgeTrim] idx={idx} "
                                      f"앞 {cut_head}ms / 뒤 {cut_tail}ms 제거 "
                                      f"(-{_saved:.2f}s, 누적 -{_saved_total:.2f}s)")

                        combined_audio += segment

                        # 길이는 '실제로 붙인 조각' 기준으로 잰다. 파일을 다시 열면
                        # mp3 인코딩 오차(±20ms)가 누적되어 자막이 미끄러진다.
                        duration_sec = len(segment) / 1000.0
                        segment_duration = timedelta(seconds=duration_sec)

                        os.remove(temp_wav_path)
                    else:
                        raise Exception("Failed to convert MP3 to WAV for pydub")
                except Exception as e:
                    print(f"DEBUG: Failed to load segment {idx} into pydub: {e}")
                    # 폴백: 대략적인 길이 계산 (파일 크기 기반 또는 무음 처리)
                    success = False

            if success:
                start_time = current_time_offset
                end_time = current_time_offset + segment_duration

                # 청크 분할 + 쉼 반영 타이밍: 한 씬을 의미 단위 한 줄씩 나눠
                # 각 청크에 실제 음성 길이를 잰 시간을 준다 (글자수 비례 X).
                # 청크는 상한(12자) 이하라 프론트가 재분할하지 않으므로
                # 여기서 잰 타이밍이 미리보기·렌더에 그대로 산다.
                try:
                    _entries = _chunk_srt_entries(
                        text_to_speak, segment, start_time, duration_sec)
                except Exception as _ce:
                    print(f"DEBUG: chunk split fallback ({_ce})")
                    _entries = [(text_to_speak, start_time, end_time)]
                for _ct, _cs, _ce2 in _entries:
                    srt_no += 1
                    combined_srt_lines.append(
                        f"{srt_no}\n{delta_to_time_str(_cs)} --> {delta_to_time_str(_ce2)}\n{_ct}\n\n")

                # 문장 간 간격 추가 (마지막 문장이 아닐 때만)
                if idx < total_lines - 1:
                    combined_audio += silence
                    current_time_offset = end_time + timedelta(seconds=gap_duration)
                else:
                    current_time_offset = end_time
            else:
                print(f"CRITICAL: Failed to generate TTS for index {idx}. Speaker: {speaker}, Text: {text_to_speak[:30]}...")
                # 실패 시 빈 무음이라도 추가하여 인덱스 유지
                combined_audio += silence

                start_time = current_time_offset
                end_time = current_time_offset + timedelta(seconds=gap_duration)

                # 실패한 문장도 SRT에 추가 (타이밍은 gap_duration 만큼만 할당)
                srt_no += 1
                srt_line = f"{srt_no}\n{delta_to_time_str(start_time)} --> {delta_to_time_str(end_time)}\n[TTS 생성 실패] {text_to_speak}\n\n"
                combined_srt_lines.append(srt_line)

                current_time_offset = end_time

            if os.path.exists(temp_segment_path):
                os.remove(temp_segment_path)

        print(f"DEBUG: TTS segments generation finished. Total duration: {current_time_offset.total_seconds()}s")
        if _saved_total:
            print(f"DEBUG: [TTS EdgeTrim] 총 {_saved_total:.2f}초가 앞뒤 패딩이라 제거됨 "
                  f"(내부 호흡·gap_duration 은 유지)")
        with open(final_audio_path, 'wb') as _out:
            combined_audio.export(_out, format="mp3")
        print(f"DEBUG: Exported final audio to {final_audio_path}. Size: {os.path.getsize(final_audio_path)}")

        # --- SRT Time Offset Correction ---
        # gap_duration을 반영하여 각 문장의 시작/종료 시간을 재계산
        # (이미 current_time_offset이 gap_duration을 포함하고 있으므로 combined_srt_lines를 그대로 사용해도 되지만, 
        #  루프 내에서 end_time 계산 시 gap_duration이 누락되었을 가능성을 위해 안전하게 current_time_offset 활용)

        with open(final_srt_path, "w", encoding="utf-8") as f:
            f.writelines(combined_srt_lines)

        return final_audio_path, final_srt_path
    except Exception as e:
        print(f"Error in create_audio_and_srt: {e}")
        raise e

    return final_audio_path, final_srt_path


if __name__ == "__main__":
    test_script = [
        {'speaker': 'BJ', 'text': '형님들 안녕하세요!'},
        {'speaker': 'Anchor', 'text': '반갑습니다. 뉴스입니다.'}
    ]
    voice_map = {'BJ': 'ko-KR-InJoonNeural', 'Anchor': 'ko-KR-SunHiNeural'}
    asyncio.run(create_audio_and_srt(test_script, voice_map, "test_multi"))
