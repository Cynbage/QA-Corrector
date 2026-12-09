"""DeepSeek 大模型客户端（OpenAI 兼容 chat/completions + JSON 结构化输出）。

设计要点：
- API Key **动态读取**：每次调用时依次检查 ``DEEPSEEK_API_KEY`` 环境变量、
  仓库根目录 ``.env`` 与启动时配置，兼容运行时才写入密钥的场景；
- 未配置或仍为模板占位符时抛 ``LLMNotConfiguredError``，由路由转换为 503；
- 网络瞬断（超时 / 连接失败）自动重试最多 2 次；
- 稳健解析模型返回的 JSON（兼容 ```json 代码块包裹），并校验核心字段类型。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

from ..config import PROJECT_ROOT, settings

PLACEHOLDER_API_KEY = "your_deepseek_api_key_here"

_JSON_FENCE_RE = re.compile(r"^```(?:json|JSON)?\s*", re.MULTILINE)
_JSON_FENCE_END_RE = re.compile(r"\s*```$")


class LLMNotConfiguredError(RuntimeError):
    """未配置可用的 DeepSeek API Key。"""


class LLMServiceError(RuntimeError):
    """大模型服务调用失败或返回内容不合法。"""


def _read_dotenv_api_key() -> str | None:
    """运行时读取仓库根目录 .env（兼容应用启动后才写入密钥）。"""
    env_file: Path = PROJECT_ROOT / ".env"
    if not env_file.exists():
        return None
    try:
        values = dotenv_values(env_file)
    except Exception:  # noqa: BLE001 - .env 损坏时不应阻断服务
        return None
    return values.get("DEEPSEEK_API_KEY")


class LLMClient:
    """线程安全的 DeepSeek JSON 客户端（支持注入 httpx 客户端用于测试）。"""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 45.0,
        max_retries: int = 2,
        http_client: Any | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url
        self._model = model
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self._http_client = http_client

    # ------------------------------------------------------------------ #
    # 配置解析
    # ------------------------------------------------------------------ #
    def _resolve_api_key(self) -> str:
        key = (
            self._api_key
            or os.getenv("DEEPSEEK_API_KEY")
            or _read_dotenv_api_key()
            or settings.deepseek_api_key
            or ""
        ).strip()
        if not key or key == PLACEHOLDER_API_KEY:
            raise LLMNotConfiguredError(
                "未配置 DeepSeek API Key：请在项目根目录 .env 或环境变量 "
                "DEEPSEEK_API_KEY 中填入有效密钥后重试。"
            )
        return key

    def _resolve_base_url(self) -> str:
        base = (
            self._base_url
            or os.getenv("DEEPSEEK_BASE_URL")
            or settings.deepseek_base_url
            or "https://api.deepseek.com"
        )
        return base.rstrip("/")

    def _resolve_model(self) -> str:
        return (
            self._model
            or os.getenv("DEEPSEEK_MODEL")
            or settings.deepseek_model
            or "deepseek-chat"
        )

    # ------------------------------------------------------------------ #
    # HTTP 调用
    # ------------------------------------------------------------------ #
    def _post(self, url: str, headers: dict[str, str], payload: dict[str, Any]):
        if self._http_client is not None:
            return self._http_client.post(url, headers=headers, json=payload)
        with httpx.Client(timeout=self.timeout) as client:
            return client.post(url, headers=headers, json=payload)

    def chat_json(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.0,
    ) -> dict[str, Any]:
        """调用 chat/completions 并返回解析后的 JSON 对象。"""
        api_key = self._resolve_api_key()
        url = f"{self._resolve_base_url()}/chat/completions"
        payload = {
            "model": self._resolve_model(),
            "messages": messages,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "stream": False,
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self._post(url, headers, payload)
                status_code = int(getattr(response, "status_code", 0))
                if status_code >= 500 and attempt < self.max_retries:
                    last_error = LLMServiceError(
                        f"大模型服务端异常 HTTP {status_code}"
                    )
                    self._sleep_before_retry(attempt)
                    continue
                if status_code != 200:
                    raise LLMServiceError(
                        f"大模型接口返回 HTTP {status_code}："
                        f"{self._short_text(getattr(response, 'text', ''))}"
                    )
                try:
                    data = response.json()
                except ValueError as exc:
                    raise LLMServiceError("大模型接口返回内容不是合法 JSON") from exc
                content = self._extract_content(data)
                return self._parse_content(content)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    self._sleep_before_retry(attempt)
                    continue
                raise LLMServiceError(
                    f"大模型网络请求失败（已重试 {self.max_retries} 次）：{exc}"
                ) from exc
            except LLMServiceError:
                raise
            except Exception as exc:  # noqa: BLE001 - 统一包装为服务异常
                raise LLMServiceError(f"大模型调用异常：{exc}") from exc

        raise LLMServiceError(f"大模型调用失败：{last_error}")

    @staticmethod
    def _sleep_before_retry(attempt: int) -> None:
        time.sleep(0.3 * (attempt + 1))

    @staticmethod
    def _short_text(text: Any, limit: int = 300) -> str:
        return str(text or "")[:limit]

    @staticmethod
    def _extract_content(data: Any) -> str:
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMServiceError("大模型返回结构缺少 choices[0].message.content") from exc
        if not isinstance(content, str) or not content.strip():
            raise LLMServiceError("大模型返回内容为空")
        return content

    @classmethod
    def _parse_content(cls, content: str) -> dict[str, Any]:
        text = content.strip()
        text = _JSON_FENCE_RE.sub("", text)
        text = _JSON_FENCE_END_RE.sub("", text)
        try:
            parsed = json.loads(text)
        except ValueError as exc:
            raise LLMServiceError(f"大模型返回内容无法解析为 JSON：{content[:200]}") from exc
        if not isinstance(parsed, dict):
            raise LLMServiceError("大模型返回 JSON 顶层必须是对象")
        cls._validate_payload(parsed)
        return parsed

    @staticmethod
    def _validate_payload(payload: dict[str, Any]) -> None:
        required_types = {
            "decision": str,
            "reject_reason_type": str,
            "llm_confidence": (int, float),
            "period_check_passed": bool,
            "numeric_check_passed": bool,
            "cited_chunk_ids": list,
            "guardrail_reason": str,
            "answer": str,
        }
        missing = [key for key in required_types if key not in payload]
        if missing:
            raise LLMServiceError(
                f"大模型返回 JSON 缺少必填字段：{', '.join(missing)}"
            )
        for field, expected in required_types.items():
            value = payload[field]
            if field == "llm_confidence" and isinstance(value, bool):
                raise LLMServiceError("大模型返回字段 llm_confidence 类型错误")
            if not isinstance(value, expected):
                raise LLMServiceError(
                    f"大模型返回字段 {field} 类型错误：期望 {expected}，"
                    f"实际 {type(value).__name__}"
                )
        if not all(isinstance(item, str) for item in payload["cited_chunk_ids"]):
            raise LLMServiceError("大模型返回字段 cited_chunk_ids 必须是字符串数组")
        if payload["decision"].upper() not in {"ANSWER", "REJECT_TO_HUMAN"}:
            raise LLMServiceError("大模型返回 decision 非法")


_default_client: LLMClient | None = None
_default_client_lock = threading.Lock()


def get_llm_client() -> LLMClient:
    """获取全局默认 LLMClient（可作为 FastAPI 依赖被测试覆盖）。"""
    global _default_client
    if _default_client is None:
        with _default_client_lock:
            if _default_client is None:
                _default_client = LLMClient()
    return _default_client


__all__ = [
    "PLACEHOLDER_API_KEY",
    "LLMNotConfiguredError",
    "LLMServiceError",
    "LLMClient",
    "get_llm_client",
]
