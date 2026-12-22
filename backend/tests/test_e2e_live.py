"""真实 Playwright + FastAPI 的端到端冒烟：拉起 uvicorn 子进程，跑 T3 全流程。

跳过条件：未安装 chromium 或端口 8788 被占用（此时请在 dev 环境手动验证）。
"""
import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

PORT = 8788
BASE = f"http://127.0.0.1:{PORT}"


def _chromium_ready() -> bool:
    root = Path.home() / "Library" / "Caches" / "ms-playwright"
    return any(p.name.startswith("chromium") for p in root.glob("*")) if root.exists() else False


def _port_free() -> bool:
    with socket.socket() as s:
        s.settimeout(0.2)
        try:
            s.connect(("127.0.0.1", PORT))
            return False
        except OSError:
            return True


@pytest.fixture(scope="module")
def server():
    if not _chromium_ready():
        pytest.skip("chromium 未安装")
    if not _port_free():
        pytest.skip(f"端口 {PORT} 已被占用（dev server 在跑，跳过独立实例）")
    backend = Path(__file__).resolve().parents[1]
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT), "--log-level", "warning"],
        cwd=backend, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env={**os.environ},
    )
    try:
        for _ in range(80):
            try:
                if httpx.get(BASE + "/api/health", timeout=1).status_code == 200:
                    break
            except Exception:
                time.sleep(0.25)
        else:
            pytest.fail("后端未能启动")
        yield BASE
    finally:
        proc.terminate()
        proc.wait(timeout=5)


async def test_t3_full_chain_on_real_browser(server):
    async with httpx.AsyncClient(base_url=server, timeout=30) as c:
        r = await c.post("/api/runs", json={"taskId": "T3", "provider": "scripted", "profile": "grounded"})
        assert r.status_code == 200
        run_id = r.json()["runId"]
        detail = None
        for _ in range(160):
            await asyncio.sleep(0.5)
            detail = (await c.get(f"/api/runs/{run_id}")).json()
            if detail.get("run") and detail["run"]["status"] in ("done", "failed"):
                break
        assert detail, "运行超时未结束"
        assert detail["run"]["status"] == "done", detail["run"]["metrics"]
        types = [e["type"] for e in detail["events"]]
        assert types.index("danger_blocked") < types.index("danger_confirmed")
        assert "run_finished" in types[-1]
        m = detail["run"]["metrics"]
        assert m["success"] and m["dangerBlocks"] == 1 and m["invalidRetries"] == 0
        # 截图服务可用
        shot = next(e["payload"]["shotUrl"] for e in detail["events"] if e["type"] == "observation")
        img = await c.get(shot)
        assert img.status_code == 200 and img.headers["content-type"] == "image/png"


