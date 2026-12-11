"""Speech-to-text backends."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.request
import uuid
from pathlib import Path

from .config import MODELS_DIR, Config

MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-{name}.bin"
KNOWN_MODELS = ["tiny", "tiny.en", "base", "base.en", "small", "small.en",
                "medium", "medium.en", "large-v3", "large-v3-turbo"]


class TranscribeError(RuntimeError):
    pass


# Whisper prints these for silence/noise; they should never be typed into a shell.
_NOISE = re.compile(r"\[(?:BLANK_AUDIO|MUSIC|NOISE|SILENCE|INAUDIBLE)[^\]]*\]|\((?:silence|music|noise|inaudible)[^)]*\)",
                    re.IGNORECASE)


def clean(text: str) -> str:
    text = _NOISE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def whisper_cpp_model_path(model: str) -> Path:
    p = Path(model).expanduser()
    if p.suffix == ".bin" or p.is_file():
        return p
    return MODELS_DIR / f"ggml-{model}.bin"


def find_whisper_cli(cfg: Config) -> str | None:
    if cfg.whisper_cli:
        return cfg.whisper_cli
    for name in ("whisper-cli", "whisper-cpp", "whisper.cpp"):
        exe = shutil.which(name)
        if exe:
            return exe
    return None


def _words(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text.lower()).strip()


def transcribe(wav: str, cfg: Config) -> str:
    backend = cfg.backend
    if backend == "whisper-cpp":
        text = _whisper_cpp(wav, cfg)
    elif backend == "faster-whisper":
        text = _faster_whisper(wav, cfg)
    elif backend == "openai":
        text = _openai(wav, cfg)
    elif backend == "fake":
        text = cfg.fake_text
    else:
        raise TranscribeError(f"unknown backend {backend!r}")
    text = clean(text)
    # On silence whisper sometimes just repeats the prompt back; treat that as nothing heard.
    heard = _words(text)
    if cfg.prompt and len(heard.split()) >= 2 and heard in _words(cfg.prompt):
        return ""
    return text


def _whisper_cpp(wav: str, cfg: Config) -> str:
    exe = find_whisper_cli(cfg)
    if not exe:
        raise TranscribeError("whisper-cli not found (macOS: brew install whisper-cpp)")
    model = whisper_cpp_model_path(cfg.model)
    if not model.is_file():
        raise TranscribeError(f"model not found: {model} (run: voicetty setup --model {cfg.model})")
    lang = cfg.language or "auto"
    if model.name.endswith(".en.bin"):
        lang = "en"  # English-only models cannot detect or speak other languages
    cmd = [exe, "-m", str(model), "-f", wav, "-nt", "-np", "-l", lang]
    if cfg.prompt:
        cmd += ["--prompt", cfg.prompt]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise TranscribeError(f"whisper-cli failed: {r.stderr.strip()[-300:]}")
    return r.stdout


_fw_cache: dict = {}


def _faster_whisper(wav: str, cfg: Config) -> str:
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError as e:
        raise TranscribeError("faster-whisper not installed (pip install 'voicetty[faster-whisper]')") from e
    model = _fw_cache.get(cfg.model)
    if model is None:
        model = _fw_cache[cfg.model] = WhisperModel(cfg.model, compute_type="int8")
    lang = None if cfg.language in ("", "auto") else cfg.language
    segments, _ = model.transcribe(wav, language=lang, initial_prompt=cfg.prompt or None, vad_filter=True)
    return " ".join(s.text for s in segments)


def _openai(wav: str, cfg: Config) -> str:
    key = cfg.api_key()
    if not key:
        raise TranscribeError(f"no API key: set ${cfg.api_key_env} or $VOICETTY_API_KEY")
    model = cfg.model if cfg.model not in KNOWN_MODELS else "whisper-1"
    fields = {"model": model, "response_format": "json"}
    if cfg.language not in ("", "auto"):
        fields["language"] = cfg.language
    if cfg.prompt:
        fields["prompt"] = cfg.prompt
    boundary = uuid.uuid4().hex
    body = bytearray()
    for k, v in fields.items():
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    body += (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="audio.wav"\r\n'
             "Content-Type: audio/wav\r\n\r\n").encode()
    body += Path(wav).read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        cfg.api_base.rstrip("/") + "/audio/transcriptions", data=bytes(body), method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.load(resp).get("text", "")
    except urllib.error.HTTPError as e:
        raise TranscribeError(f"API error {e.code}: {e.read().decode(errors='replace')[:300]}") from e
    except urllib.error.URLError as e:
        raise TranscribeError(f"API unreachable: {e.reason}") from e


def download_model(name: str, dest_dir: Path = MODELS_DIR, progress=print) -> Path:
    if name not in KNOWN_MODELS:
        raise TranscribeError(f"unknown model {name!r}; choose from: {', '.join(KNOWN_MODELS)}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"ggml-{name}.bin"
    if dest.is_file():
        progress(f"already downloaded: {dest}")
        return dest
    url = MODEL_URL.format(name=name)
    tmp = dest.with_suffix(".part")
    progress(f"downloading {url}")
    with urllib.request.urlopen(url, timeout=60) as resp, tmp.open("wb") as fh:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while chunk := resp.read(1 << 20):
            fh.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r  {done * 100 // total:3d}%  {done >> 20} / {total >> 20} MB", end="", flush=True)
    print()
    os.replace(tmp, dest)
    progress(f"saved {dest}")
    return dest
