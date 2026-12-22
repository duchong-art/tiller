"""Playwright 适配层：观测（快照+截图）与执行（动作落到真实 DOM）。

运行时与浏览器之间只隔这一层；所有 ref 在这里映射回具体元素。
"""
from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any, Optional

from .types import ElementInfo, Observation

# 与前端注入脚本共用同一选择器列表，保证 ref 序号稳定可复现。
JS_SNAPSHOT = """
() => {
  const sel = 'a[href],button,input,select,textarea,[role="button"],[role="link"],[role="combobox"],[role="textbox"],[data-danger]';
  const els = Array.from(document.querySelectorAll(sel)).filter(el => {
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none';
  }).slice(0, 60);
  return els.map((el, i) => {
    const role = el.getAttribute('role') || el.tagName.toLowerCase();
    const name = (el.innerText || el.getAttribute('aria-label') || el.getAttribute('placeholder')
                  || el.getAttribute('name') || '').trim().slice(0, 60);
    return {
      ref: 'e' + i,
      role,
      name,
      tag: el.tagName.toLowerCase(),
      value: (el.value ?? '').toString().slice(0, 80),
      disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true',
      danger: el.hasAttribute('data-danger'),
    };
  });
}
"""

JS_TEXT = """
() => {
  const clone = document.body.cloneNode(true);
  clone.querySelectorAll('script,style').forEach(n => n.remove());
  const inputs = Array.from(document.querySelectorAll('input,textarea,select'))
    .map(el => (el.value || '').trim()).filter(Boolean);
  return (clone.innerText.replace(/\\s+/g, ' ').trim() + ' | ' + inputs.join(' | ')).slice(0, 2400);
}
"""

JS_SIG = """
() => performance.getEntriesByType('navigation').length + '|' + document.querySelectorAll('[data-sig]').length + '|' + (document.body.innerText || '').length
"""


class PageActor:
    """单浏览器、单页面：一个 run 一个实例。"""

    def __init__(self, base_url: str, shots_dir: Path, run_id: str):
        self.base_url = base_url.rstrip("/")
        self.shots_dir = shots_dir / run_id
        self.run_id = run_id
        self._pw = None
        self._browser = None
        self.page: Optional[Any] = None
        self._epoch = 0
        self._last_sig = ""
        self._shot_seq = 0

    async def start(self, start_url: str) -> None:
        from playwright.async_api import async_playwright

        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(headless=True)
        ctx = await self._browser.new_context(viewport={"width": 1280, "height": 800})
        self.page = await ctx.new_page()
        await self.page.goto(self.base_url + start_url)
        await self.page.wait_for_load_state("networkidle")

    async def stop(self) -> None:
        if self._browser:
            await self._browser.close()
        if self._pw:
            await self._pw.stop()

    async def snapshot(self) -> Observation:
        page = self.page
        assert page is not None
        elements_raw = await page.evaluate(JS_SNAPSHOT)
        text = await page.evaluate(JS_TEXT)
        sig = await page.evaluate(JS_SIG)
        if sig != self._last_sig:
            self._epoch += 1
            self._last_sig = sig
        elements = [ElementInfo(**e) for e in elements_raw]
        shot = await self._screenshot(page)
        return Observation(
            url=page.url,
            title=await page.title(),
            elements=elements,
            shot_url=shot,
            text_digest=text,
            epoch=self._epoch,
        )

    async def _screenshot(self, page: Any) -> str:
        self.shots_dir.mkdir(parents=True, exist_ok=True)
        self._shot_seq += 1
        name = f"{self._shot_seq:03d}.png"
        await page.screenshot(path=str(self.shots_dir / name), type="png")
        return f"/api/shots/{self.run_id}/{name}"

    async def execute(self, action: dict[str, Any]) -> dict[str, Any]:
        """执行已校验的动作。返回执行摘要；ref 失效时抛 LookupError。"""
        page = self.page
        assert page is not None
        name = action["action"]
        if name == "goto":
            await page.goto(self.base_url + action["path"])
            await page.wait_for_load_state("networkidle")
            return {"action": name, "path": action["path"]}
        if name == "back":
            await page.go_back(wait_until="networkidle")
            return {"action": name}
        if name == "scroll":
            dy = 600 if action["direction"] == "down" else -600
            await page.mouse.wheel(0, dy)
            await asyncio.sleep(0.15)
            return {"action": name, "direction": action["direction"]}

        idx = int(action["ref"][1:])
        handles = await page.query_selector_all(
            'a[href],button,input,select,textarea,[role="button"],[role="link"],[role="combobox"],[role="textbox"],[data-danger]'
        )
        visible: list[Any] = []
        for h in handles:
            if await h.is_visible():
                visible.append(h)
        if idx >= len(visible):
            raise LookupError(f"ref {action['ref']} 在重新枚举后失效（现有 {len(visible)} 个元素）")
        el = visible[idx]
        if name == "click":
            await el.click()
            await self._settle(page)
            return {"action": name, "ref": action["ref"]}
        if name == "fill":
            await el.fill(action["text"])
            return {"action": name, "ref": action["ref"], "typed": len(action["text"])}
        if name == "select":
            try:
                await el.select_option(label=action["value"])
            except Exception:
                await el.select_option(value=action["value"])
            return {"action": name, "ref": action["ref"], "value": action["value"]}
        raise AssertionError(name)  # pragma: no cover

    async def _settle(self, page: Any) -> None:
        try:
            await page.wait_for_load_state("networkidle", timeout=1500)
        except Exception:
            pass


def digest_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]
