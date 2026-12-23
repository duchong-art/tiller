"""进程内模型配置：只存内存，不落盘、不进仓库。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]
VAR_DIR = ROOT / "var"
SHOTS_DIR = VAR_DIR / "shots"
DB_PATH = VAR_DIR / "tiller.db"

BACKEND_PORT = 8788

# 评测内核跑在 Keel 里（:8787），Tiller 只负责浏览器运行时，打分与金标校准远程调用。
KEEL_EVAL_CORE = "http://127.0.0.1:8787"
SUITE_KEY = "tiller"


@dataclass
class ModelConfig:
    base_url: str = ""
    api_key: str = ""
    model: str = ""

    def ready(self) -> bool:
        return bool(self.base_url and self.api_key and self.model)

    def masked(self) -> dict[str, str]:
        return {"baseUrl": self.base_url, "model": self.model,
                "apiKeySet": "true" if self.api_key else "false"}


_state: dict[str, object] = {"model": ModelConfig()}


def model_config() -> ModelConfig:
    return _state["model"]  # type: ignore[return-value]


def set_model_config(base_url: str, api_key: str, model: str) -> None:
    _state["model"] = ModelConfig(base_url=base_url.strip(), api_key=api_key.strip(), model=model.strip())


def run_base_url() -> str:
    return f"http://127.0.0.1:{BACKEND_PORT}"
