# ByteSloth Code Review Style Guide

Keep review feedback concise, actionable, and focused on correctness, security, and Raspberry Pi reliability. Skip trivial formatting nitpicks outside the diff.

## 1. Language & E-Ink Captions
- **English only:** All code, comments, documentation, UI copy, plugin metadata, and generated captions must be in English.
- **E-ink caption rules:** Captions rendered on the 250x122 e-ink display must stay under **70 plain ASCII characters** with **no emojis** (1-bit DejaVu font rendering).

## 2. Raspberry Pi Zero 2 W Constraints (<150 MB RAM)
- Flag heavy new dependencies, large in-memory caches, or unbounded lists/logs that can push runtime RAM toward or past 150 MB on a 512 MB Pi Zero 2 W.
- Ensure PIL `Image` objects and streams are closed or bounded, and avoid unnecessary full-resolution image retention.
- Flag blocking I/O (network calls, subprocesses, sleep) inside async FastAPI handlers or background loops, and remember Uvicorn runs with `--workers 1`.

## 3. Security & Secrets
- **No raw secrets:** API keys and tokens must never be committed or stored in YAML/JSON/code. LLM router configs (`config/llm_router.yaml`, `data/config/llm_router.yaml`) must reference secrets via `api_key_env`.
- **Upload safety:** Check zip/file upload and plugin install endpoints for path traversal / zip-slip (`..`, absolute paths, symlinks) and oversized archive decompression.
- **Web UI XSS:** Dynamic content inserted into DOM templates in `app/web/app.js` must be properly escaped (`escapeHtml` / `textContent`).
- **Input validation & timeouts:** Validate request payloads with Pydantic/FastAPI and enforce explicit timeouts on outbound HTTP and LLM calls.

## 4. Plugin & Runtime Isolation
- Built-in tracked plugins live in `./plugins/`; Hub-installed plugins live in `./data/plugins/`; local and Evolution overrides belong in `./data/local_plugins/` and `./data/local_sprites/`. Flag runtime code that writes into git-tracked `./plugins/`.
- Plugins must implement `app/core/plugin_base.py` (`BasePlugin`, `PluginContext`, `Scenario`) and handle errors gracefully without crashing the main service loop.

## 5. Testing & Signal
- Non-trivial backend, LLM router, plugin manager, or evolution engine changes should include deterministic `pytest` unit tests with mocked external calls (no live network/LLM dependencies).
