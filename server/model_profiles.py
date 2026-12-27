# -*- coding: utf-8 -*-
"""Per-user chat model profiles (OpenAI-compatible chat/completions only).

Stored as models.json inside the user's data directory. API keys never leave
the server except masked last-4 hints; connection tests use submitted form
values without saving them.
"""
import json
import os
import secrets
import time
import urllib.error
import urllib.request
from pathlib import Path

PROTOCOL = "chat/completions"
FILE_NAME = "models.json"

PROVIDERS = [
    {
        "id": "qwen",
        "name": "千问",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "models": ["qwen-plus-character", "qwen-plus", "qwen-max", "qwen-turbo"],
        "default_model": "qwen-plus-character",
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "default_model": "deepseek-chat",
    },
    {
        "id": "kimi",
        "name": "Kimi",
        "base_url": "https://api.moonshot.cn/v1",
        "models": ["kimi-latest", "moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k"],
        "default_model": "kimi-latest",
    },
    {
        "id": "zhipu",
        "name": "智谱",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "models": ["glm-4-plus", "glm-4-flash", "glm-4-air", "glm-4-long"],
        "default_model": "glm-4-plus",
    },
    {
        "id": "custom",
        "name": "自定义",
        "base_url": "",
        "models": [],
        "default_model": "",
    },
]
PROVIDER_MAP = {p["id"]: p for p in PROVIDERS}


class ProfileError(Exception):
    pass


def _store_path(data_dir):
    return Path(data_dir) / FILE_NAME


def _clean_base_url(raw):
    url = str(raw or "").strip().rstrip("/")
    if url.lower().endswith("/chat/completions"):
        url = url[: -len("/chat/completions")].rstrip("/")
    return url


def endpoint(base_url):
    url = _clean_base_url(base_url)
    if not url:
        return ""
    return url + "/chat/completions"


def _clean_models(raw):
    out = []
    for item in raw if isinstance(raw, list) else []:
        m = str(item or "").strip()[:80]
        if m and m not in out:
            out.append(m)
        if len(out) >= 40:
            break
    return out


def _load_raw(data_dir):
    path = _store_path(data_dir)
    if not path.is_file():
        return {"profiles": [], "default": ""}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"profiles": [], "default": ""}
    if not isinstance(obj, dict):
        return {"profiles": [], "default": ""}
    profiles = []
    for p in obj.get("profiles") or []:
        if not isinstance(p, dict) or not p.get("id"):
            continue
        models = _clean_models(p.get("models"))
        model = str(p.get("model") or "").strip()
        if not model and models:
            model = models[0]
        profiles.append({
            "id": str(p["id"]),
            "name": str(p.get("name") or "").strip()[:40],
            "provider": p.get("provider") if p.get("provider") in PROVIDER_MAP else "custom",
            "api_key": str(p.get("api_key") or "").strip(),
            "base_url": _clean_base_url(p.get("base_url")),
            "protocol": PROTOCOL,
            "models": models,
            "model": model,
            "created_at": float(p.get("created_at") or 0),
            "updated_at": float(p.get("updated_at") or 0),
        })
    default = str(obj.get("default") or "")
    ids = [p["id"] for p in profiles]
    if default not in ids:
        default = ids[0] if ids else ""
    return {"profiles": profiles, "default": default}


def _save_raw(data_dir, store):
    path = _store_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(str(tmp), str(path))


def _mask_key(key):
    key = str(key or "")
    if not key:
        return ""
    tail = key[-4:] if len(key) >= 4 else "****"
    return "已保存（尾号 " + tail + "）"


def load(data_dir):
    return _load_raw(data_dir)


def public_store(data_dir):
    raw = _load_raw(data_dir)
    profiles = []
    for p in raw["profiles"]:
        profiles.append({
            "id": p["id"],
            "name": p["name"],
            "provider": p["provider"],
            "provider_name": PROVIDER_MAP[p["provider"]]["name"],
            "base_url": p["base_url"],
            "protocol": p["protocol"],
            "models": list(p["models"]),
            "model": p["model"],
            "key_set": bool(p["api_key"]),
            "key_hint": _mask_key(p["api_key"]),
            "is_default": p["id"] == raw["default"],
        })
    return {"profiles": profiles, "default": raw["default"]}


def active(data_dir):
    raw = _load_raw(data_dir)
    for p in raw["profiles"]:
        if p["id"] == raw["default"]:
            if not (p["api_key"] and p["base_url"] and p["model"]):
                return None
            return {
                "id": p["id"],
                "name": p["name"],
                "provider": p["provider"],
                "api_key": p["api_key"],
                "endpoint": endpoint(p["base_url"]),
                "model": p["model"],
            }
    return None


def save(data_dir, payload, profile_id=""):
    payload = payload if isinstance(payload, dict) else {}
    raw = _load_raw(data_dir)
    pid = str(profile_id or payload.get("id") or "").strip()
    existing = None
    if pid:
        existing = next((p for p in raw["profiles"] if p["id"] == pid), None)
        if existing is None:
            raise ProfileError("没找到这个模型档案")
    protocol = str(payload.get("protocol") or PROTOCOL).strip()
    if protocol != PROTOCOL:
        raise ProfileError("目前只支持 chat/completions 接口协议")
    provider = str(payload.get("provider") or "").strip()
    if provider not in PROVIDER_MAP:
        provider = "custom"
    name = str(payload.get("name") or "").strip()[:40]
    if not name:
        name = (existing.get("name") if existing else "") or PROVIDER_MAP[provider]["name"]
    base_url = _clean_base_url(payload.get("base_url"))
    if not base_url:
        base_url = PROVIDER_MAP[provider]["base_url"]
    if not base_url:
        raise ProfileError("请填写 Base URL")
    if not (base_url.startswith("http://") or base_url.startswith("https://")):
        raise ProfileError("Base URL 需要以 http:// 或 https:// 开头")
    if len(base_url) > 400:
        raise ProfileError("Base URL 太长了")
    api_key = str(payload.get("api_key") or "").strip()
    if not api_key and existing:
        api_key = existing["api_key"]
    if not api_key:
        raise ProfileError("请填写 API Key")
    if len(api_key) > 400:
        raise ProfileError("API Key 太长了")
    models = _clean_models(payload.get("models"))
    model = str(payload.get("model") or "").strip()[:80]
    if model and model not in models:
        models.insert(0, model)
    if not models:
        raise ProfileError("至少添加一个模型名称")
    if not model:
        model = PROVIDER_MAP[provider]["default_model"]
        if model not in models:
            model = models[0]
    if model not in models:
        raise ProfileError("默认模型不在模型清单里")
    now = time.time()
    if existing:
        existing.update({
            "name": name, "provider": provider, "api_key": api_key,
            "base_url": base_url, "protocol": PROTOCOL, "models": models,
            "model": model, "updated_at": now,
        })
        pid = existing["id"]
    else:
        pid = "p_" + secrets.token_hex(5)
        raw["profiles"].append({
            "id": pid, "name": name, "provider": provider, "api_key": api_key,
            "base_url": base_url, "protocol": PROTOCOL, "models": models,
            "model": model, "created_at": now, "updated_at": now,
        })
    if not raw["default"]:
        raw["default"] = pid
    if payload.get("is_default"):
        raw["default"] = pid
    _save_raw(data_dir, raw)
    return pid


def delete(data_dir, profile_id):
    raw = _load_raw(data_dir)
    before = len(raw["profiles"])
    raw["profiles"] = [p for p in raw["profiles"] if p["id"] != profile_id]
    if len(raw["profiles"]) == before:
        raise ProfileError("没找到这个模型档案")
    if raw["default"] == profile_id:
        raw["default"] = raw["profiles"][0]["id"] if raw["profiles"] else ""
    _save_raw(data_dir, raw)
    return True


def set_default(data_dir, profile_id):
    raw = _load_raw(data_dir)
    if not any(p["id"] == profile_id for p in raw["profiles"]):
        raise ProfileError("没找到这个模型档案")
    raw["default"] = profile_id
    _save_raw(data_dir, raw)
    return True


def _error_text(raw_bytes):
    try:
        obj = json.loads(raw_bytes.decode("utf-8", "replace"))
    except Exception:
        return raw_bytes.decode("utf-8", "replace")[:160]
    err = obj.get("error") if isinstance(obj, dict) else None
    if isinstance(err, dict):
        return str(err.get("message") or err.get("msg") or err)[:200]
    if err:
        return str(err)[:200]
    if isinstance(obj, dict):
        msg = obj.get("message") or obj.get("msg") or obj.get("err")
        if msg:
            return str(msg)[:200]
    return "接口返回了无法识别的错误"


def test_connection(payload, existing=None, timeout=25):
    """Test submitted form values (or stored key for an edited profile) without saving."""
    payload = payload if isinstance(payload, dict) else {}
    provider = str(payload.get("provider") or "").strip()
    if provider not in PROVIDER_MAP:
        provider = "custom"
    base_url = _clean_base_url(payload.get("base_url")) or PROVIDER_MAP[provider]["base_url"]
    api_key = str(payload.get("api_key") or "").strip()
    if not api_key and existing:
        api_key = existing.get("api_key") or ""
    models = _clean_models(payload.get("models"))
    model = str(payload.get("model") or "").strip()[:80]
    if not model:
        model = PROVIDER_MAP[provider]["default_model"] or (models[0] if models else "")
    if not base_url or not (base_url.startswith("http://") or base_url.startswith("https://")):
        raise ProfileError("请先填写正确的 Base URL（http:// 或 https:// 开头）")
    if not api_key:
        raise ProfileError("请先填写 API Key")
    if not model:
        raise ProfileError("请先选择或添加一个模型名称")
    url = endpoint(base_url)
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": "你好，请只回复：连接成功"}],
        "max_tokens": 24,
        "temperature": 0.2,
        "stream": False,
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
        "User-Agent": "XiaoQianQian-Portal/1.0",
    })
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(1024 * 1024)
    except urllib.error.HTTPError as e:
        try:
            raw_err = e.read(64 * 1024)
        except Exception:
            raw_err = b""
        raise ProfileError("接口返回 HTTP %d：%s" % (e.code, _error_text(raw_err)))
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        raise ProfileError("连接失败：%s" % reason)
    except Exception as e:
        raise ProfileError("连接失败：%s" % e)
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        raise ProfileError("接口返回的不是 JSON，请检查 Base URL 是否正确")
    reply = ""
    try:
        content = data["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(str(x.get("text") or "") for x in content if isinstance(x, dict))
        reply = str(content or "").strip()
    except Exception:
        reply = ""
    if not reply:
        raise ProfileError("接口通了，但没有返回聊天内容：%s" % _error_text(raw))
    return {
        "reply": reply[:100],
        "model": model,
        "latency_ms": int((time.time() - t0) * 1000),
    }
