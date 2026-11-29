# tts-summarizer

Sidecar service that condenses a full reply body into **exactly two
complete, plain-prose sentences** suitable for text-to-speech. Used by
BizAgent's hub to offload the spoken two-sentence summary that opens
every substantive operator reply.

## API

- `POST /summarize` — `{"text": "<reply body>"}` →
  `200 {"summary": "...", "backend": "...", "attempts": n}` or
  `503 {"summary": null, "error": "...", "attempts": n}`.
- `POST /normalize` — `{"text": "<raw text>"}` →
  `200 {"text": "<TTS-friendly text>", "backend": "...|null", "mode": "...", "changed": bool, "degraded": bool}`.
  Never returns an error for model problems (see below).
- `GET /health` — liveness plus the active backend name/mode.

Default listen address: `127.0.0.1:9203` (9202 is occupied by
oddbeaker-stt on the shared host).

## Text normalization (`POST /normalize`)

Second capability alongside summarization: a TTS client sends raw text
and gets back TTS-friendly spoken prose — things TTS engines read badly
are rewritten into spoken words.

Pattern classes covered by the rule layer (deterministic, no model):

- **decimal numbers / versions** — `3.14` → `3 point 14`, `0.05` →
  `0 point 0 5`, `1.2.3` → `1 point 2 point 3`;
- **times & timestamps, time-of-day vs durations** — `3:45 pm` →
  `3 45 pm`, `9:05 a.m.` → `9 oh 5 am`, `at 9:00` → `at 9`, `14:30` →
  `14 30`; `1:30:00` → `1 hour 30 minutes`, `for 1:30` / `lasted 2:15` /
  `1:30 long` → hours+minutes (context heuristics), `2h30m` →
  `2 hours 30 minutes`, `45 min`, `30s`, `3d` (3D-graphics contexts
  like "3d printing" are left alone);
- **dates** — `2026-11-28` and `11/28/2026` → `November 28 2026`
  (invalid dates like `13/45/2026` are left untouched);
- **slash-separated tokens** — `24/7` → `24 7`, `and/or` → `and or`,
  `w/` → `with`, `w/o` → `without`, `input/output` → `input slash output`,
  fractions `1/2` → `one half`, `3/4` → `three quarters`;
- **abbreviations** — `e.g.` → `for example`, `i.e.` → `that is`,
  `etc.` → `etcetera`, `vs.` → `versus`, `approx.` → `approximately`,
  `Dr.`/`Mr.`/`Mrs.`/`Ms.`/`Prof.`, `No. 5` → `number 5`, `Fig.` → `figure`;
- **symbols** — `$40` → `40 dollars`, `€`/`£` likewise, `50%` →
  `50 percent`, `&` → `and`, `20°C` → `20 degrees Celsius`, `98°F` →
  `98 degrees Fahrenheit`.

### Normalization modes (`normalization.mode`)

| mode | behavior |
| --- | --- |
| `rules` (default) | deterministic rule layer only; the model is never called |
| `rules+llm` | rules first, then an LLM polish pass through the backend |
| `llm` | the model does the normalization from raw text |

The LLM pass is **pluggable across both backends** (local llama.cpp and
remote hub-credential — same `backend` selection as summarization) and
**degrades gracefully**: if the backend is unavailable or returns
unusable output, `rules+llm` returns the rule-normalized text and `llm`
passes the original text through unchanged — always a 200, so a broken
model can never fail synthesis. The response's `degraded: true` flag
says the model pass did not contribute.

Env var: `TTS_SUMMARIZER_NORMALIZE_MODE` (`rules` | `rules+llm` | `llm`).

## Backends

The same config flag selects the generation backend; the validation
layer is provider-agnostic and identical for both:

1. **`local` (default)** — a llama.cpp server (`llama-server`) speaking
   the OpenAI chat-completions API on localhost. No API key required.
   Recommended model class: 0.5–1.5B instruct model, Q4 quantization.
2. **`remote`** — any OpenAI-compatible hosted API.

## Credential modes (remote backend)

Operator decision (2026-11-28): for BizAgent's use the summarizer must
**not** require a separately-specified API key. The hub already
configures API keys for all agents, so the rule is: *whichever API key
the hub itself uses is the key the summarizer uses.*

- **`credential_mode: "hub"` (default for the remote backend)** — the
  sidecar reuses the hub's own key, resolved from the same provider
  environment variables the hub uses (`XAI_API_KEY`, `OPENAI_API_KEY`,
  `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`/`GOOGLE_API_KEY`,
  `VENICE_API_KEY`, `OLLAMA_API_KEY`). Resolution order:
  1. `remote.hub_key_env` — explicit env-var name override, if set;
  2. the variable matching `remote.provider_hint` (e.g. `"venice"`);
  3. first non-empty variable from the list above.
  **No additional key configuration is needed**: start the sidecar with
  the hub's environment (e.g. a systemd unit with
  `EnvironmentFile=` pointing at the hub env file) and it inherits the
  hub's key automatically. A missing key is a startup error with an
  actionable message — it never silently falls back to a wrong key.
- **`credential_mode: "explicit"`** — a dedicated per-summarizer key via
  `remote.api_key` or `TTS_SUMMARIZER_API_KEY`, for deployments that
  must not share the hub credential.

`TTS_SUMMARIZER_API_KEY` is deliberately ignored in hub mode so a stray
environment variable can never override the hub credential.

## Validation and fallback (provider-agnostic, unchanged by backend)

Every candidate output — local or remote — must pass the same
validation before it is returned with a 200:

- exactly two complete, terminated sentences;
- plain prose: no code fences, headings, bullets, or `TLDR`/`Summary`
  prefixes; single line; length bounds (default 20–480 chars);
- garbage rejection (instruction echo, degenerate repetition).

On invalid or garbage output the service retries **once**
(`validation.retries`, default 1). If the retry also fails, it returns
**503 with `summary: null`** — it never returns a malformed summary
with a 200. The hub treats any non-200 (or timeout) as "fall back to
the inline hub-generated summary", so a broken or missing model can
never degrade the spoken output.

## Configuration

Sources (later wins): built-in defaults → JSON file
(`TTS_SUMMARIZER_CONFIG`, default `etc/tts-summarizer.json`) → env vars.

| Variable | Meaning |
| --- | --- |
| `TTS_SUMMARIZER_BACKEND` | `local` (default) or `remote` |
| `TTS_SUMMARIZER_LOCAL_BASE_URL` / `_LOCAL_MODEL` | local llama.cpp endpoint/model |
| `TTS_SUMMARIZER_REMOTE_BASE_URL` / `_REMOTE_MODEL` | remote endpoint/model |
| `TTS_SUMMARIZER_CREDENTIAL_MODE` | `hub` (default) or `explicit` |
| `TTS_SUMMARIZER_HUB_KEY_ENV` | optional explicit hub-key env var name |
| `TTS_SUMMARIZER_PROVIDER_HINT` | e.g. `venice`, `openai` — disambiguates hub keys |
| `TTS_SUMMARIZER_API_KEY` | only honored in `explicit` mode (and optional for local) |
| `TTS_SUMMARIZER_NORMALIZE_MODE` | `rules` (default), `rules+llm`, or `llm` |
| `TTS_SUMMARIZER_HOST` / `_PORT` | listen address (default `127.0.0.1:9203`) |

## Running

```sh
pip install -e .[dev]
pytest                       # unit tests, no network
tts-summarizer               # serves 127.0.0.1:9203
```

Example remote-with-hub-key config:

```json
{
  "backend": "remote",
  "remote": {
    "base_url": "https://api.example.com/v1",
    "model": "your-model-name",
    "credential_mode": "hub"
  }
}
```
