# LLM providers — model name to a strategy, settings to a local server

> The prefix before the first slash picks the provider strategy; each service's peculiarity lives
> in its own file, and the local server reads old machine-shaped names without spelling them.

Search: llm provider by model name, assemble a model from a model string, local llm server settings, old machine shaped config names

## 1. Purpose

`ai_provider_registry_get` returns the strategy for a model name without assembling a model, for
raw HTTP callers such as a ping. `ai_provider_registry_model_get` assembles the ready model and
raises on an unknown prefix. `ai_local` holds the settings of the local OpenAI-compatible server:
legacy files, machine `.env` and process environment merged into one answer.

## 2. How to run

```python
from clacoto_tools.ai_.provider.ai_provider_registry import (
    ai_provider_registry_get, ai_provider_registry_model_get)
from clacoto_tools.ai_.ai_local import ai_local_env, ai_local_bin, ai_local_config

strategy = ai_provider_registry_get('openrouter/deepseek/deepseek-v4-flash-0731')
model = ai_provider_registry_model_get('openrouter/deepseek/deepseek-v4-flash-0731',
                                       framework_model, http_client)
url = ai_local_env('LARGE_API_URL')          # LLM_LARGE_API_URL
binary = ai_local_bin()
```

There is no CLI; the modules are library code.

## 3. How it works

- **Registry.** `AI_PROVIDER_REGISTRY` maps the service prefix to a class: `openrouter`, `local`,
  `gemini`, `openai`, `claude`, `ollama`, `groq`, `mistral`, `huggingface`, `cerebras` and `fake`.
  The registry is an explicit list, not a module walk. A machine-shaped prefix (letters then
  digits) whose variables exist in the machine config is treated as a local server of an older
  deployment.
- **Strategy.** `ai_provider.py` holds the `AiProvider` base: it declares `name`,
  `model_get`, `raw_endpoint`, `raw_model` and
  `raw_body_no_thinking`. `model_assemble` builds the model and rebuilds it with the thinking ban
  when the run asks for it; what silences thinking is read from the assembled model's profile.
- **The services.** `ai_provider_openai.py` is the OpenAI-protocol family: OpenAI itself plus
  subclasses for Claude, Ollama, Groq, Mistral, Hugging Face and Cerebras.
  `ai_provider_gemini.py` is the one service that does not speak that protocol.
  `ai_provider_openrouter.py` routes to foreign models over the same protocol,
  `ai_provider_local.py` wraps the machine's own vLLM server (its thinking budget is a
  constant there), and `ai_provider_fake.py` answers `fake/…` names through a small
  HTTP server so route tests never take answers from the live node.
- **Settings.** `ai_local_config` merges legacy `~/.claude/<machine>.env`, the machine
  `.clacoto/.env` and the real environment, with the real environment winning. `ai_local_env`
  takes the new `LLM_<SUFFIX>` name and falls back to a machine-shaped name with the same suffix
  while the new one is unset; a value equal to the generic default reads as unset. `ai_local_bin`
  returns `LLM_LOCAL_BIN`, or the newest executable with a machine-shaped name in
  `~/.claude/bin`, or an empty string.

## 4. Known problems

1. **An unknown prefix is refused by name** in `ai_provider_registry_model_get`; the raw
   `registry_get` returns `None` so a ping can report "could not check".
2. **A model name needs the service prefix.** A name without a slash has no strategy.
3. **The local server is not pinged** (`local=True`): an aliveness check would take a tick from
   the one card that serves real work.
4. **`fake/echo` is a normal provider name** and is parsed by the same rule; no process mode is
   needed.
5. **The real environment beats every file**, so a stale `.env` cannot override an exported value.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          a2186231
ai_local      ee90a74b  unverified
ai_provider   da594343  unverified
ai_provider_fake 023aef04  unverified
ai_provider_gemini 623d70d9  unverified
ai_provider_local dd3d7f1f  unverified
ai_provider_openai 9084629f  unverified
ai_provider_openrouter c0482fba  unverified
ai_provider_registry 1c3e932f  unverified
-->
