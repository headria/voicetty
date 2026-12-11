"""Speech-to-text backends."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import urllib.request
import uuid
from pathlib import Path

from .config import MODELS_DIR, Config

# Models are downloaded from a fixed commit of the whisper.cpp model repository and checked
# against these SHA-256 hashes (from Hugging Face's LFS records), so a tampered or corrupted
# file is rejected.
MODEL_REPO_COMMIT = "5359861c739e955e79d9a303bcbc70fb988958b1"
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/{commit}/ggml-{name}.bin"
MODEL_SHA256 = {
    "tiny": "be07e048e1e599ad46341c8d2a135645097a538221678b7acdd1b1919c6e1b21",
    "tiny.en": "921e4cf8686fdd993dcd081a5da5b6c365bfde1162e72b08d75ac75289920b1f",
    "base": "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe",
    "base.en": "a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002",
    "small": "1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b",
    "small.en": "c6138d6d58ecc8322097e0f987c32f1be8bb0a18532a3f88f734d1bbf9c41e5d",
    "medium": "6c14d5adee5f86394037b4e4e8b59f1673b6cee10e3cf0b11bbdbee79c156208",
    "medium.en": "cc37e93478338ec7700281a7ac30a10128929eb8f427dda2e865faa8f6da4356",
    "large-v3": "64d182b440b98d5203c4f9bd541544d84c605196c4f7b845dfa11fb23594d1e2",
    "large-v3-turbo": "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69",
}
KNOWN_MODELS = list(MODEL_SHA256)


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


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def download_model(name: str, dest_dir: Path = MODELS_DIR, progress=print) -> Path:
    if name not in MODEL_SHA256:
        raise TranscribeError(f"unknown model {name!r}; choose from: {', '.join(KNOWN_MODELS)}")
    expected = MODEL_SHA256[name]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"ggml-{name}.bin"
    if dest.is_file():
        if file_sha256(dest) == expected:
            progress(f"already downloaded and verified: {dest}")
            return dest
        progress(f"{dest} does not match its checksum; downloading it again")
    url = MODEL_URL.format(commit=MODEL_REPO_COMMIT, name=name)
    tmp = dest.with_suffix(".part")
    progress(f"downloading {url}")
    h = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=60) as resp, tmp.open("wb") as fh:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while chunk := resp.read(1 << 20):
                fh.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if total:
                    print(f"\r  {done * 100 // total:3d}%  {done >> 20} / {total >> 20} MB", end="", flush=True)
        print()
        if h.hexdigest() != expected:
            raise TranscribeError(f"checksum mismatch for {name}: expected {expected}, got {h.hexdigest()}; "
                                  "the download was corrupted or tampered with, so it was deleted")
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, dest)
    progress(f"verified (sha256 {expected[:12]}…) and saved {dest}")
    return dest
