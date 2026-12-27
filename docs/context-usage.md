# Context usage

How full a model's context window was on a request. The code is `src/analysis/context_window.py`; this page and that module are the one definition, also for other tools that report the same measure so the numbers compare.

## Definition

```
context % = 100 × prompt tokens of one model call (cached included) / model window
```

- **Prompt tokens** are everything sent to the model in that call: uncached input, cache read and cache write. Output is not counted.
- **One call, never a sum.** A request (one of your prompts) can make many model calls. Adding them up counts the same context again and again and passes 100%, so a request's figure is that of its largest single call.
- **Unknown is not zero.** A model missing from the table, or a request with no single-call figure, has no context %. It is left out of peaks, averages, medians and threshold counts, and counted separately.
- **Session and trend figures** are over the requests with a known %: peak, average, median, and how many are strictly above 20% and above 30%. Trend buckets use local dates, like every other chart.

## Where the figure comes from

| Source | Prompt tokens used |
|---|---|
| VS Code chat logs | the request's `promptTokens`, the one prompt figure the log records; the log does not say how many calls it covers |
| Copilot CLI `session-store.db` | the largest total input among the request's model calls, sub-agent calls on the same model included |
| Copilot CLI `events.jsonl` | unknown: the file holds session totals, not single calls |

## Windows

The window is the model vendor's published context window at its default size, not the prompt limit Copilot applies (which can be lower) nor an opt-in extended size. A model name is matched exactly after normalising case, spaces, underscores, hyphens and a release date (`Claude Haiku 4.5` is `claude-haiku-4.5`); a Claude version written `4-5` reads as `4.5`. User model merges do not change which window applies. A model never inherits a sibling's window: add a row here and in the module, with its source.

| Model | Window (tokens) |
|---|---|
| `claude-haiku-4.5` | 200,000 |
| `claude-haiku-5.5` | 1,000,000 |
| `claude-sonnet-4` | 200,000 |
| `claude-sonnet-4.5` | 200,000 |
| `claude-sonnet-4.6` | 1,000,000 |
| `claude-sonnet-5` | 1,000,000 |
| `claude-sonnet-5.5` | 1,000,000 |
| `claude-sonnet-5.6` | 1,000,000 |
| `claude-opus-4.5` | 200,000 |
| `claude-opus-4.6` | 1,000,000 |
| `claude-opus-4.7` | 1,000,000 |
| `claude-opus-4.8` | 1,000,000 |
| `claude-opus-5` | 1,000,000 |
| `claude-opus-5.5` | 1,000,000 |
| `claude-opus-5.6` | 1,000,000 |
| `claude-fable-5` | 1,000,000 |
| `claude-fable-5.2` | 1,000,000 |
| `gpt-4.1` | 1,047,576 |
| `gpt-4o` | 128,000 |
| `gpt-5` | 400,000 |
| `gpt-5-mini` | 400,000 |
| `gpt-5.1` | 400,000 |
| `gpt-5.2` | 400,000 |
| `gpt-5.3-codex` | 400,000 |
| `gpt-5.4` | 1,050,000 |
| `gpt-5.4-mini` | 400,000 |
| `gpt-5.5` | 1,050,000 |
| `gpt-5.6-luna` | 1,050,000 |
| `gpt-5.6-terra` | 1,050,000 |
| `gpt-5.6-sol` | 1,050,000 |
| `gpt-6-luna` | 1,050,000 |
| `gpt-6.1-terra` | 1,050,000 |
| `gpt-6.1-sol` | 1,050,000 |
| `gemini-3-flash` | 1,048,576 |
| `gemini-3-flash-preview` | 1,048,576 |
| `gemini-3.1-pro` | 1,048,576 |
| `gemini-3.1-pro-preview` | 1,048,576 |
| `mai-code-2` | 1,050,000 |
| `mai-code-2-flash` | 1,050,000 |

Sources:

- Claude: the context window column of <https://platform.claude.com/docs/en/about-claude/models/overview>
- GPT: each model's page under <https://developers.openai.com/api/docs/models>
- Gemini: the input token limit of each model page under <https://ai.google.dev/gemini-api/docs/models>
- MAI Code 2: the context length in <https://microsoft.ai/pdf/MAI-Code-2-And-MAI-Code-2-Flash-Model-Card.pdf>

Models with no published figure found (for example `mai-code-1.1-flash`, `grok-code-fast-1`) read as unknown.

## Reading it from this app

| Call | Carries |
|---|---|
| `GET /api/sessions` | per session: `context_peak_pct`, `context_avg_pct`, `context_median_pct`, `context_above_20`, `context_above_30`, `context_requests`, `context_unknown_requests` |
| `GET /api/sessions/{id}` | the same, plus `context_tokens`, `context_window` and `context_pct` on every request |
| `GET /api/trends?period=&offset=&model=&project=` | the same figures per bucket, under each bucket's `context`, narrowed to a model key and a project key |
| `GET /api/export.csv` | `context_tokens`, `context_window`, `context_pct` per request |
