# Repo settings in detail

All keys live in `.claude/orchestration.json` at the repo root. Missing keys take the defaults.

| Key | Default | Values | What reads it |
|---|---|---|---|
| `gate_mode` | `observe` | `observe`, `enforce` | The approval gate hook. Observe logs what it would block. |
| `observe_since` | null (today on first use) | a date, YYYY-MM-DD | Shows how long the repo has observed before it enforces. |
| `sensitivity` | `normal` | `normal`, `private`, `restricted` | Records. Restricted never sends anything to a sink. |
| `sink` | null | a name from the sink map | Record flush. Null sends nothing. |
| `mockup_before_build` | false | true, false | Plan phase: a grey box structure mockup before a UI build. |

The sink name in the repo and the command in the user's sink map are kept apart on purpose: the repo can say where
records should go, but only the user's own config says how they are sent.
