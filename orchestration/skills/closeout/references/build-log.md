# BUILD-LOG entry

`docs/jobs/BUILD-LOG.md` is append only: one entry per closed job, newest last.

```
## <YYYY-MM-DD> <job folder name>

- Built: <one line>
- Left: <one line, or none>
- Not checked: <one line, or none>
- Receipts: <n> accepted, <n> fix, <n> rejected
```

Take the date from the clock (`date +%F`), not from memory.
