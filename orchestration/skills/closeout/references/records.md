# Finding receipts without a verdict

Records live in the repo's `.records/` folder (beside the git common dir; outside git the plugin data folder). One
JSON file per record, one folder per type:

- `.records/receipt/*.json`: each has an `id`.
- `.records/verdict/*.json`: each has `receipt_id` and `verdict` (accept, fix or reject).

A receipt has no verdict when no verdict file names its `id` as `receipt_id`. Only judge receipts whose brief belongs
to this job (the brief path sits under the job's `briefs/` folder).

`orch verdict` refuses an id it does not know and prints `no receipt <id>`; check the id and try again.
