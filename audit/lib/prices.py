"""List prices, dollars per million tokens, for a dollar equivalent only (plan users pay a window, not dollars).

Checked 2026-12-04 against the Claude API model table (cached 2026-11-03), and against Claude Code's own
cost-state totals on one machine: this table reproduced the harness cost per model at a median ratio of
1.000. Cache writes cost 1.25x input (5-minute) and 2x input (1-hour).
"""
from __future__ import annotations

CHECKED = "2026-12-04"

# model: (input, output, cache_read)
PRICES = {
    "claude-fable-5-2": (8.00, 40.00, 0.20),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),   # prompts over 100K tokens cost 0.50 / 2.50: not modelled
}
CACHE_5M_X = 1.25
CACHE_1H_X = 2.0


def _base(model: str) -> str:
    # "claude-opus-5-5[1m]" and similar suffixes price as the base model
    return model.split("[", 1)[0]


def known(model: str) -> bool:
    return _base(model) in PRICES


def dollars(model: str, tokens: dict) -> float | None:
    """List-price dollars for one model's tokens (keys as rows.TOKEN_KEYS). None for an unknown model."""
    p = PRICES.get(_base(model))
    if p is None:
        return None
    inp, out, cr = p
    return (tokens.get("input", 0) * inp + tokens.get("output_est", tokens.get("output", 0)) * out
            + tokens.get("cache_read", 0) * cr + tokens.get("cache_write_5m", 0) * inp * CACHE_5M_X
            + tokens.get("cache_write_1h", 0) * inp * CACHE_1H_X) / 1e6


def weight(model: str) -> float | None:
    """Relative draw of one input token of this model, Sonnet = 1. For window-share calibration."""
    p = PRICES.get(_base(model))
    return None if p is None else p[0] / PRICES["claude-sonnet-5-5"][0]
