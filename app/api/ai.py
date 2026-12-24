"""最小通用 AI 调用口：给声明了 ``ai:invoke`` 的插件复用 AI 配置中心。

只做一件事：按当前工作区 ``config.toml`` 里的 ``ai_center``（录题工作台的账号池与
任务指派）解析「解题 → 元数据 → 首个可用账号」，没有时回退到环境变量预置档，
然后走 OpenAI 兼容 ``/chat/completions``。密钥只从环境变量 / 工作区 ``.env``
读取，永不回传、永不写日志；AI 不可用回 400 人话，绝不伪造模型结果。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from starlette.concurrency import run_in_threadpool

from app.core import toml_io
from app.core.config import env_file_path, settings
from app.core.security import require_write_token

router = APIRouter(prefix="/api/ai", tags=["ai"])

ENV_PREFIX = "JZO_AIPOOL_"
DEFAULT_TIMEOUT = 60
MAX_PROMPT = 20000
MAX_SYSTEM = 8000
MAX_OUTPUT_TOKENS = 4000


@dataclass(frozen=True)
class AiBinding:
    base_url: str
    api_key: str
    model: str
    label: str = ""


class AiUnavailable(Exception):
    """配置缺失或调用失败；消息直接给老师看。"""


def _workspace_env_values() -> dict[str, str]:
    values: dict[str, str] = {}
    path: Path = env_file_path()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        if key.strip():
            values[key.strip()] = value.strip()
    return values


def _secret(*names: str) -> str:
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    file_values = _workspace_env_values()
    for name in names:
        value = file_values.get(name, "").strip()
        if value:
            return value
    return ""


def _ai_center_state() -> dict[str, Any]:
    raw = toml_io.load(settings.config_path, {})
    block = raw.get("ai_center") if isinstance(raw, dict) else None
    if not isinstance(block, dict):
        return {"accounts": [], "assignments": {}}
    accounts = [item for item in block.get("accounts") or [] if isinstance(item, dict)]
    assignments = block.get("assignments") if isinstance(block.get("assignments"), dict) else {}
    return {"accounts": accounts, "assignments": assignments}


def resolve_binding(requested_model: str = "") -> AiBinding:
    state = _ai_center_state()
    accounts = state["accounts"]
    by_id = {str(item.get("id") or ""): item for item in accounts}
    for task in ("solve", "meta", "ocr", "mineru"):
        assigned = state["assignments"].get(task)
        if not isinstance(assigned, dict):
            continue
        account = by_id.get(str(assigned.get("account_id") or ""))
        if not account:
            continue
        account_id = str(account.get("id") or "")
        key = _secret(
            ENV_PREFIX + account_id[4:].upper() + "_API_KEY"
            if account_id.startswith("acc_") else ENV_PREFIX + account_id.upper() + "_API_KEY"
        )
        base_url = str(account.get("base_url") or "").strip().rstrip("/")
        model = requested_model.strip() or str(assigned.get("model") or "").strip()
        if base_url and key and model:
            return AiBinding(base_url, key, model, str(account.get("name") or task))
    for account in accounts:
        account_id = str(account.get("id") or "")
        suffix = account_id[4:].upper() if account_id.startswith("acc_") else account_id.upper()
        key = _secret(ENV_PREFIX + suffix + "_API_KEY")
        base_url = str(account.get("base_url") or "").strip().rstrip("/")
        if base_url and key and requested_model.strip():
            return AiBinding(base_url, key, requested_model.strip(),
                             str(account.get("name") or "AI 账号"))
    base = os.environ.get("JZO_AI_BASE_URL", "").strip().rstrip("/")
    key = _secret("JZO_AI_API_KEY")
    model = requested_model.strip() or os.environ.get("JZO_AI_MODEL", "").strip()
    if base and key and model:
        return AiBinding(base, key, model, "预置档")
    raise AiUnavailable(
        "AI 未配置：请先在「录题工作台 → AI 配置中心」保存账号，并为「解题」任务分配模型"
        "（或配置 JZO_AI_BASE_URL / JZO_AI_API_KEY / JZO_AI_MODEL）。AI 选题不可用不影响手动组卷。"
    )


def _complete(binding: AiBinding, system: str, prompt: str, *,
              temperature: float, max_tokens: int) -> dict[str, Any]:
    payload = {
        "model": binding.model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    request = urllib.request.Request(
        binding.base_url + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + binding.api_key,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    timeout = DEFAULT_TIMEOUT
    raw_timeout = os.environ.get("JZO_AI_TIMEOUT_SECONDS", "").strip()
    if raw_timeout.isdigit() and 0 < int(raw_timeout) <= 600:
        timeout = int(raw_timeout)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        exc.close()
        raise AiUnavailable(f"AI 接口返回 {exc.code}：{detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AiUnavailable(f"AI 调用失败：{exc}") from exc
    except ValueError as exc:
        raise AiUnavailable("AI 接口返回了无法解析的内容") from exc
    choices = body.get("choices") if isinstance(body, dict) else None
    message = choices[0].get("message", {}) if isinstance(choices, list) and choices else {}
    content = str(message.get("content") or "").strip()
    if not content:
        raise AiUnavailable("AI 返回为空（可能被服务商内容策略拦截），请调整要求后重试")
    return {
        "content": content,
        "model": str(body.get("model") or binding.model),
        "account_name": binding.label,
        "usage": body.get("usage") if isinstance(body.get("usage"), dict) else {},
    }


@router.post(
    "/complete",
    summary="最小通用 AI 对话调用（需写令牌；插件经宿主 ai.complete 转发）",
    dependencies=[Depends(require_write_token)],
)
async def complete(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    system = payload.get("system")
    system = system if isinstance(system, str) else ""
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise HTTPException(status_code=400, detail="缺少 prompt")
    if len(system) > MAX_SYSTEM:
        raise HTTPException(status_code=400, detail=f"system 超过 {MAX_SYSTEM} 字上限")
    if len(prompt) > MAX_PROMPT:
        raise HTTPException(status_code=400, detail=f"prompt 超过 {MAX_PROMPT} 字上限")
    try:
        temperature = float(payload.get("temperature", 0.2))
    except (TypeError, ValueError):
        temperature = 0.2
    temperature = max(0.0, min(1.5, temperature))
    try:
        max_tokens = int(payload.get("max_tokens", 1200))
    except (TypeError, ValueError):
        max_tokens = 1200
    max_tokens = max(1, min(MAX_OUTPUT_TOKENS, max_tokens))
    requested_model = payload.get("model") if isinstance(payload.get("model"), str) else ""
    try:
        binding = resolve_binding(requested_model[:128])
        result = await run_in_threadpool(
            _complete, binding, system, prompt.strip(),
            temperature=temperature, max_tokens=max_tokens,
        )
    except AiUnavailable as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


__all__ = ["router", "resolve_binding"]
