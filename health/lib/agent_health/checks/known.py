"""Known kinds of leftover process, and the programs that are never touched."""
from __future__ import annotations

import os
import re
from typing import Optional

KINDS = [
    {"name": "dev server", "regex": r"http\.server|\buvicorn\b|\bflask\s+run\b|-m\s+flask\b|(^|[\s/])vite(\s|$)|(^|[\s/])next\s+dev\b",
     "example": "python3 -m http.server 8000"},
    {"name": "MCP server", "regex": r"\b(npx|npm\s+exec)\b.*mcp|[\w.@/]*-mcp\b|@playwright/mcp",
     "example": "npx -y some-mcp"},
    {"name": "headless browser", "regex": r"(ms-playwright|puppeteer).*--headless|--headless.*(ms-playwright|puppeteer)",
     "example": "/c/ms-playwright/chromium-1/chrome --headless --remote-debugging-pipe"},
    {"name": "claude print run", "regex": r"(^|/)claude\s+(-\S+\s+)*-p(\s|$)",
     "example": "claude -p summarise"},
    {"name": "dev server", "regex": r"\bnext-server\b|\bwebpack-dev-server\b",
     "example": "node /x/node_modules/.bin/webpack-dev-server"},
]

# Never offered, whatever their command line says (a tmux holding an MCP server is still a tmux).
PROTECTED = {"tmux", "screen", "sh", "bash", "zsh", "-zsh", "-bash", "fish", "login", "ssh", "sshd",
             "code", "vim", "nvim", "emacs", "nano", "cursor", "idea"}

_COMPILED = [(k["name"], re.compile(k["regex"])) for k in KINDS]


def _base(command: str) -> str:
    first = command.strip().split(None, 1)[0] if command.strip() else ""
    return os.path.basename(first)


def is_protected(command: str) -> bool:
    return _base(command) in PROTECTED


def kind_of(command: str) -> Optional[str]:
    if _base(command) in PROTECTED:
        return None
    for name, rx in _COMPILED:
        if rx.search(command):
            return name
    return None
