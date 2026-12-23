# claude-plugins

Four Claude Code plugins for people who run a lot of agent work: plan it, see what it cost, and tidy up after it.

| Plugin | What it does | Install |
|---|---|---|
| [health](health/README.md) | Finds quiet sessions, old servers, merged worktrees and branches, and test logs. Tells you weekly, cleans up only what you pick, deletes nothing. | `/plugin install health --marketplace adamospalak/claude-plugins` |
| [audit](audit/README.md) | Shows where your usage and time went, estimates what a launch will cost, and compares two versions of a plugin or skill. | `/plugin install audit --marketplace adamospalak/claude-plugins` |
| [operations](operations/README.md) | Draws plain progress bars for long jobs, counted from a plan or checklist file. | `/plugin install operations --marketplace adamospalak/claude-plugins` |
| [orchestration](orchestration/README.md) | Runs plan, build and verify jobs from files in your repository, with records and approval hooks that only accept your own yes. | `/plugin install orchestration --marketplace adamospalak/claude-plugins` |

Start with health: install it and say "show me the health demo". It uses made-up names and touches nothing.

## Requirements

- Claude Code 2.1.337 or later.
- Python 3.9 or later. The plugins use only the standard library.
- macOS for health. CI runs every plugin's tests on macOS.

## Tests

```
python3 -m unittest discover -s health/tests
```

The same command works for `audit`, `operations` and `orchestration`.

## License

MIT. See [LICENSE](LICENSE).
