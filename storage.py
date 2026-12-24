#!/usr/bin/env python3
"""Tiny persistent state layer. Survives Railway restarts."""
import json
import os

STATE_FILE = "state.json"


def _load() -> dict:
    if not os.path.exists(STATE_FILE):
        return {}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save(data: dict) -> None:
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass


class State:
    def __init__(self):
        self.data = _load()

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        _save(self.data)

    def add(self, key, item):
        s = set(self.data.get(key, []))
        s.add(item)
        self.data[key] = list(s)
        _save(self.data)

    def remove(self, key, item):
        s = set(self.data.get(key, []))
        s.discard(item)
        self.data[key] = list(s)
        _save(self.data)

    def clear(self, key):
        self.data.pop(key, None)
        _save(self.data)


state = State()