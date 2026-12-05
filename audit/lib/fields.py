"""The session-log fields audit reads, pinned against the Claude Code versions they were checked on.

The session-log format is internal to Claude Code and changes between versions. The reader reads
only the fields named here and stops with an error naming the field when a log does not match,
never a silent zero.
"""
from __future__ import annotations

# Versions whose logs were walked (key paths and value types only) when this list was pinned.
CHECKED_ON = ("2.1.332", "2.1.334", "2.1.335", "2.1.336", "2.1.337")

# Every record.
TYPE = "type"                    # "assistant", "user", others ignored
SESSION_ID = "sessionId"
AGENT_ID = "agentId"             # subagent logs only
IS_SIDECHAIN = "isSidechain"
UUID = "uuid"
PARENT_UUID = "parentUuid"
REQUEST_ID = "requestId"
TIMESTAMP = "timestamp"          # ISO 8601 string
CWD = "cwd"
GIT_BRANCH = "gitBranch"
VERSION = "version"              # Claude Code version that wrote the record
MESSAGE = "message"

# message.* on assistant records.
MSG_ID = "id"                    # a streamed message repeats one id over several records
MSG_MODEL = "model"
MSG_STOP_REASON = "stop_reason"
MSG_USAGE = "usage"
MSG_CONTENT = "content"

# message.usage.*
USAGE_INPUT = "input_tokens"
USAGE_OUTPUT = "output_tokens"
USAGE_CACHE_READ = "cache_read_input_tokens"
USAGE_CACHE_CREATION = "cache_creation_input_tokens"
USAGE_CACHE_CREATION_SPLIT = "cache_creation"          # dict holding the two TTL buckets
USAGE_CACHE_5M = "ephemeral_5m_input_tokens"
USAGE_CACHE_1H = "ephemeral_1h_input_tokens"
USAGE_OUTPUT_DETAILS = "output_tokens_details"         # present: output_tokens already holds thinking
USAGE_THINKING = "thinking_tokens"
USAGE_SERVER_TOOL_USE = "server_tool_use"
USAGE_WEB_SEARCH = "web_search_requests"
USAGE_WEB_FETCH = "web_fetch_requests"

# message.content[] blocks.
BLOCK_TYPE = "type"
BLOCK_TOOL_USE = "tool_use"
BLOCK_TOOL_RESULT = "tool_result"
TOOL_USE_NAME = "name"
TOOL_USE_ID = "id"
TOOL_USE_INPUT = "input"
TOOL_RESULT_ID = "tool_use_id"
TOOL_RESULT_IS_ERROR = "is_error"

# Tool names the reader looks inside (input keys only, for repeated reads and skills).
TOOL_READ = "Read"
TOOL_GREP = "Grep"
TOOL_GLOB = "Glob"
TOOL_SKILL = "Skill"
TOOL_AGENT_NAMES = ("Agent", "Task")
INPUT_FILE_PATH = "file_path"
INPUT_PATTERN = "pattern"
INPUT_PATH = "path"
INPUT_SKILL = "skill"

# Subagent meta file: <session>/subagents/agent-<id>.meta.json
META_AGENT_TYPE = "agentType"
META_DESCRIPTION = "description"
META_FINISHED = "finished"
META_MODEL = "model"
META_TOOL_USE_ID = "toolUseId"   # matches the parent's message.content[tool_use].id
META_SPAWN_DEPTH = "spawnDepth"

# A main session counts as finished after this long with no new entry.
MAIN_IDLE_FINISHED_S = 2 * 60 * 60

# Active time sums the gaps between consecutive timestamps, each gap capped here, so a session
# left open for days does not count its idle time.
ACTIVE_GAP_CAP_S = 5 * 60

# Added by the reader build (keys the first pin missed).
RECORD_COST_STATE = "cost-state"       # record type holding the harness running total
COST_TOTAL = "totalCostUSD"
BLOCK_THINKING = "thinking"            # content block type; its "thinking" key holds the text
MODEL_SYNTHETIC = "<synthetic>"        # API-error stand-in records, skipped
