"""应用配置、供应商预设与密钥保护。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT_DIR / "web"

PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    "DeepSeek": {
        "base_url": "https://api.deepseek.com/v1",
        "default_strong": "deepseek-chat",
        "default_fast": "deepseek-chat",
        "default_embedding": "",
    },
    "OpenAI": {
        "base_url": "https://api.openai.com/v1",
        "default_strong": "gpt-4o",
        "default_fast": "gpt-4o-mini",
        "default_embedding": "text-embedding-3-small",
    },
    "阿里云百炼（北京）": {
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_strong": "qwen-max",
        "default_fast": "qwen-turbo",
        "default_embedding": "text-embedding-v3",
    },
    "Gemini（OpenAI 兼容）": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_strong": "gemini-2.5-pro",
        "default_fast": "gemini-2.5-flash",
        "default_embedding": "text-embedding-004",
    },
    "OpenRouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "default_strong": "anthropic/claude-sonnet-4",
        "default_fast": "google/gemini-2.5-flash",
        "default_embedding": "openai/text-embedding-3-small",
    },
    "Ollama（本地）": {
        "base_url": "http://127.0.0.1:11434/v1",
        "default_strong": "qwen2.5:14b",
        "default_fast": "qwen2.5:7b",
        "default_embedding": "nomic-embed-text",
    },
    "硅基流动（开源/免费语音）": {
        "base_url": "https://api.siliconflow.cn/v1",
        "default_strong": "deepseek-ai/DeepSeek-V3",
        "default_fast": "Qwen/Qwen2.5-7B-Instruct",
        "default_embedding": "BAAI/bge-m3",
    },
    "自定义兼容接口": {
        "base_url": "",
        "default_strong": "",
        "default_fast": "",
        "default_embedding": "",
    },
}

MODEL_TIERS = ("strong", "fast", "vision", "embedding", "audio")


def get_data_dir() -> Path:
    raw = os.environ.get("HEJIA_DATA")
    return Path(raw).resolve() if raw else (ROOT_DIR / "data")


def is_https_enabled() -> bool:
    return os.environ.get("HEJIA_HTTPS", "0") == "1"


def get_master_key() -> bytes | None:
    raw = os.environ.get("HEJIA_MASTER_KEY", "").strip()
    if not raw:
        return None
    return hashlib.sha256(raw.encode("utf-8")).digest()


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def protect_secret(plaintext: str) -> str:
    """若配置了 HEJIA_MASTER_KEY，使用认证流加密保护落库密钥。"""
    if not plaintext:
        return ""
    key = get_master_key()
    if not key:
        return plaintext
    nonce = secrets.token_bytes(16)
    data = plaintext.encode("utf-8")
    stream = _keystream(key, nonce, len(data))
    ct = bytes(a ^ b for a, b in zip(data, stream))
    mac = hmac.new(key, nonce + ct, hashlib.sha256).digest()
    token = base64.urlsafe_b64encode(nonce + mac + ct).decode("ascii")
    return f"enc1:{token}"


def unprotect_secret(stored: str) -> str:
    """解密落库密钥；兼容未加密历史值。"""
    if not stored:
        return ""
    if not stored.startswith("enc1:"):
        return stored
    key = get_master_key()
    if not key:
        raise RuntimeError("数据库包含加密密钥，请配置 HEJIA_MASTER_KEY 环境变量")
    raw = base64.urlsafe_b64decode(stored[5:].encode("ascii"))
    nonce, mac, ct = raw[:16], raw[16:48], raw[48:]
    expected = hmac.new(key, nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(mac, expected):
        raise RuntimeError("HEJIA_MASTER_KEY 校验失败，无法解密模型密钥")
    stream = _keystream(key, nonce, len(ct))
    return bytes(a ^ b for a, b in zip(ct, stream)).decode("utf-8")
