"""價格變動偵測：把這次爬到的結果和上一次快照比較。"""
from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass
class Change:
    product_id: str
    title: str
    change_type: str  # price_drop | price_rise | new | removed | availability
    old_price: float | None
    new_price: float | None
    diff: float | None
    pct: float | None
    old_availability: str
    new_availability: str
    url: str

    def to_row(self) -> dict:
        return asdict(self)


def _index(rows: list[dict]) -> dict[str, dict]:
    return {str(r["product_id"]): r for r in rows}


def detect_changes(previous: list[dict] | None, current: list[dict],
                   threshold_pct: float = 0.0) -> list[Change]:
    """比較兩次快照。

    - previous 為 None：第一次執行，沒有基準可比，回傳空清單。
    - threshold_pct：價格變動百分比絕對值小於此門檻時忽略（預設 0，任何變動都回報）。
    """
    if previous is None:
        return []
    prev, cur = _index(previous), _index(current)
    changes: list[Change] = []

    for pid, c in cur.items():
        p = prev.get(pid)
        if p is None:
            changes.append(Change(pid, c["title"], "new", None, float(c["price"]), None, None,
                                  "", c.get("availability", ""), c.get("url", "")))
            continue
        old, new = float(p["price"]), float(c["price"])
        if abs(new - old) > 1e-9:
            diff = round(new - old, 2)
            pct = round(diff / old * 100, 2) if old else None
            if pct is None or abs(pct) >= threshold_pct:
                changes.append(Change(
                    pid, c["title"], "price_drop" if diff < 0 else "price_rise",
                    old, new, diff, pct, p.get("availability", ""), c.get("availability", ""),
                    c.get("url", "")))
                continue
        if p.get("availability", "") != c.get("availability", ""):
            changes.append(Change(pid, c["title"], "availability", old, new, 0.0, 0.0,
                                  p.get("availability", ""), c.get("availability", ""),
                                  c.get("url", "")))

    for pid, p in prev.items():
        if pid not in cur:
            changes.append(Change(pid, p["title"], "removed", float(p["price"]), None, None, None,
                                  p.get("availability", ""), "", p.get("url", "")))

    order = {"price_drop": 0, "price_rise": 1, "availability": 2, "new": 3, "removed": 4}
    changes.sort(key=lambda ch: (order[ch.change_type], ch.title))
    return changes
