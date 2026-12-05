"""Where Claude Code keeps its files, and where this plugin keeps its own."""
from __future__ import annotations

import os
from pathlib import Path


def config_dir() -> Path:
    """The Claude Code config folder: $CLAUDE_CONFIG_DIR when set, else ~/.claude."""
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    if env:
        return Path(env)
    return Path.home() / ".claude"


def projects_dir() -> Path:
    """Session logs live under <config>/projects/<project>/<session>.jsonl."""
    return config_dir() / "projects"


def plugin_data_dir() -> Path:
    """$CLAUDE_PLUGIN_DATA when set (Claude Code sets it for a plugin), else a cache folder."""
    env = os.environ.get("CLAUDE_PLUGIN_DATA")
    if env:
        return Path(env)
    return Path.home() / ".cache" / "claude-audit"
