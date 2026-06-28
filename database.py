"""
database.py

Простое хранилище подписчиков для демо-бота.
В реальном проекте этот файл легко заменить на SQLite/PostgreSQL —
вся остальная логика бота останется без изменений, т.к. работает
только через функции этого модуля.
"""

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

DB_PATH = os.path.join(os.path.dirname(__file__), "subscribers.json")


def _load() -> dict:
    if not os.path.exists(DB_PATH):
        return {}
    with open(DB_PATH, "r", encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError:
            return {}


def _save(data: dict) -> None:
    with open(DB_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def add_subscription(user_id: int, username: str, plan: str, days: int, charge_id: str) -> None:
    """Сохраняет нового подписчика или продлевает существующую подписку."""
    data = _load()
    now = datetime.now(timezone.utc)
    user_key = str(user_id)

    existing = data.get(user_key)
    if existing and existing.get("active"):
        # продлеваем от текущей даты окончания, если подписка ещё активна
        current_end = datetime.fromisoformat(existing["expires_at"])
        start_from = max(current_end, now)
    else:
        start_from = now

    expires_at = start_from + timedelta(days=days)

    data[user_key] = {
        "user_id": user_id,
        "username": username,
        "plan": plan,
        "subscribed_at": existing.get("subscribed_at") if existing else now.isoformat(),
        "renewed_at": now.isoformat(),
        "expires_at": expires_at.isoformat(),
        "active": True,
        "last_charge_id": charge_id,
    }
    _save(data)


def get_subscription(user_id: int) -> Optional[dict]:
    data = _load()
    return data.get(str(user_id))


def is_active(user_id: int) -> bool:
    sub = get_subscription(user_id)
    if not sub or not sub.get("active"):
        return False
    expires_at = datetime.fromisoformat(sub["expires_at"])
    return datetime.now(timezone.utc) < expires_at


def cancel_subscription(user_id: int) -> None:
    data = _load()
    user_key = str(user_id)
    if user_key in data:
        data[user_key]["active"] = False
        _save(data)


def all_subscribers() -> list:
    """Возвращает список всех подписчиков (для рассылок и админ-команд)."""
    return list(_load().values())


def active_subscribers() -> list:
    return [s for s in all_subscribers() if is_active(s["user_id"])]
