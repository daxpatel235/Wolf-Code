"""
Bring-your-own-key AI providers.

Every provider is reached through one small interface, ChatClient.complete(), so the
analysis and chat code doesn't care which company (or local server) answers:

  * Anthropic (Claude) uses the official `anthropic` SDK.
  * Everything else speaks the OpenAI-compatible chat API and uses the `openai` SDK
    with that provider's base URL: OpenAI, Google Gemini, Groq, OpenRouter, DeepSeek,
    Mistral, xAI, and the local servers Ollama and LM Studio.

The model lists below are only suggestions shown before a key is entered; the app
loads the live list from each provider with list_models().
"""
import json
import os
import re

PROVIDERS = {
    "anthropic": {
        "name": "Anthropic", "kind": "anthropic", "env": "ANTHROPIC_API_KEY",
        "key_url": "https://console.anthropic.com/settings/keys", "key_prefix": "sk-ant-",
        "models": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"],
    },
    "openai": {
        "name": "OpenAI", "kind": "openai", "env": "OPENAI_API_KEY",
        "base_url": "https://api.openai.com/v1", "key_url": "https://platform.openai.com/api-keys",
        "key_prefix": "sk-", "models": ["gpt-5", "gpt-5-mini"],
    },
    "gemini": {
        "name": "Google Gemini", "kind": "openai", "env": "GEMINI_API_KEY",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "key_url": "https://aistudio.google.com/apikey", "models": ["gemini-2.5-pro", "gemini-2.5-flash"],
    },
    "groq": {
        "name": "Groq", "kind": "openai", "env": "GROQ_API_KEY",
        "base_url": "https://api.groq.com/openai/v1", "key_url": "https://console.groq.com/keys",
        "key_prefix": "gsk_",
        "models": ["llama-3.3-70b-versatile", "openai/gpt-oss-120b", "qwen/qwen3-32b", "llama-3.1-8b-instant"],
    },
    "openrouter": {
        "name": "OpenRouter", "kind": "openai", "env": "OPENROUTER_API_KEY",
        "base_url": "https://openrouter.ai/api/v1", "key_url": "https://openrouter.ai/keys",
        "key_prefix": "sk-or-", "models": ["openrouter/auto"],
    },
    "deepseek": {
        "name": "DeepSeek", "kind": "openai", "env": "DEEPSEEK_API_KEY",
        "base_url": "https://api.deepseek.com/v1", "key_url": "https://platform.deepseek.com/api_keys",
        "key_prefix": "sk-", "models": ["deepseek-chat", "deepseek-reasoner"],
    },
    "mistral": {
        "name": "Mistral", "kind": "openai", "env": "MISTRAL_API_KEY",
        "base_url": "https://api.mistral.ai/v1", "key_url": "https://console.mistral.ai/api-keys",
        "models": ["mistral-large-latest", "codestral-latest"],
    },
    "xai": {
        "name": "xAI", "kind": "openai", "env": "XAI_API_KEY",
        "base_url": "https://api.x.ai/v1", "key_url": "https://console.x.ai", "key_prefix": "xai-",
        "models": ["grok-4", "grok-code-fast-1"],
    },
    "ollama": {
        "name": "Ollama (local)", "kind": "openai", "local": True,
        "base_url": "http://localhost:11434/v1", "key_url": "https://ollama.com/download",
        "models": ["qwen2.5-coder:7b", "qwen2.5-coder:3b", "qwen3:4b"],
    },
    "lmstudio": {
        "name": "LM Studio (local)", "kind": "openai", "local": True,
        "base_url": "http://localhost:1234/v1", "key_url": "https://lmstudio.ai", "models": [],
    },
    # Any other OpenAI-compatible server on this PC: Jan, GPT4All, llama.cpp, KoboldCpp, vLLM...
    # The model scanner (local_models.py) fills in the URL of the one it found.
    "local_server": {
        "name": "Other local server", "kind": "openai", "local": True,
        "base_url": "http://127.0.0.1:8080/v1", "key_url": "", "models": [],
    },
}

# OpenAI-compatible providers known to accept response_format={"type": "json_object"}.
_JSON_MODE = {"openai", "gemini", "groq", "openrouter", "deepseek", "mistral", "xai", "ollama"}

# Claude models that take output_config.effort and the server-side refusal fallback.
_CLAUDE_EFFORT = re.compile(r"^claude-(fable|mythos|opus|sonnet|haiku)-5|^claude-(opus|sonnet)-4-[678]")
_CLAUDE_FALLBACK = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}

# Model ids that aren't chat models, hidden from the picker.
_NOT_CHAT = re.compile(r"whisper|tts|guard|playai|embed|dall-e|image|audio|realtime|moderation|transcribe|search",
                       re.I)


class ProviderError(Exception):
    pass


def provider_info(provider_id):
    if provider_id not in PROVIDERS:
        raise ProviderError(f"Unknown provider: {provider_id}")
    return PROVIDERS[provider_id]


def is_local(provider_id):
    return bool(PROVIDERS.get(provider_id, {}).get("local"))


def strip_thinking(text):
    """Some reasoning models wrap their thinking in <think> tags."""
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


def parse_json_loose(text):
    """Parses a JSON object from a model reply, tolerating code fences and text around it."""
    text = strip_thinking(text)
    try:
        return json.loads(text)
    except ValueError:
        pass
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fenced:
        return json.loads(fenced.group(1))
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        return json.loads(text[start:end + 1])
    raise ValueError("The model did not return JSON.")


class ChatClient:
    """complete() returns the reply text. system is a string; messages are user/assistant turns."""

    def complete(self, model, system, messages, max_tokens=16000, temperature=None, json_mode=False):
        raise NotImplementedError

    def list_models(self):
        raise NotImplementedError


class AnthropicClient(ChatClient):
    def __init__(self, api_key):
        import anthropic  # imported lazily so the app starts fast and tests don't need it
        # Our own with_retry() does the backoff, so the SDK must not retry as well.
        self._sdk = anthropic.Anthropic(api_key=api_key, max_retries=0)

    def complete(self, model, system, messages, max_tokens=16000, temperature=None, json_mode=False):
        # temperature is not sent: current Claude models reject sampling parameters.
        kwargs = {"model": model, "max_tokens": max_tokens, "system": system, "messages": messages}
        if _CLAUDE_EFFORT.match(model):
            kwargs["output_config"] = {"effort": "high"}
        if model in _CLAUDE_FALLBACK:
            # If a safety classifier declines, the API re-runs the request on a fallback model.
            kwargs["betas"] = ["server-side-fallback-2026-07-01"]
            kwargs["fallbacks"] = "default"
            stream = self._sdk.beta.messages.stream(**kwargs)
        else:
            stream = self._sdk.messages.stream(**kwargs)
        with stream as s:  # streamed so long fixes don't hit HTTP timeouts
            message = s.get_final_message()
        if message.stop_reason == "refusal":
            raise ProviderError("The model declined this request.")
        text = "".join(block.text for block in message.content if block.type == "text")
        if message.stop_reason == "max_tokens" and json_mode:
            raise ProviderError("The reply was cut off (output limit reached). Try a smaller file.")
        return text

    def list_models(self):
        return [m.id for m in self._sdk.models.list(limit=100)]


class OpenAICompatClient(ChatClient):
    def __init__(self, provider_id, api_key, base_url):
        import openai
        self.provider_id = provider_id
        self._sdk = openai.OpenAI(api_key=api_key or "not-needed", base_url=base_url, max_retries=0)

    def complete(self, model, system, messages, max_tokens=16000, temperature=None, json_mode=False):
        import openai
        kwargs = {"model": model, "messages": [{"role": "system", "content": system}, *messages]}
        if self.provider_id == "openai":
            # OpenAI's reasoning models take max_completion_tokens and only the default temperature.
            kwargs["max_completion_tokens"] = max_tokens
        else:
            kwargs["max_tokens"] = max_tokens
            if temperature is not None:
                kwargs["temperature"] = temperature
        if json_mode and self.provider_id in _JSON_MODE:
            kwargs["response_format"] = {"type": "json_object"}
        try:
            completion = self._sdk.chat.completions.create(**kwargs)
        except openai.BadRequestError:
            # Some models reject JSON mode or a custom temperature. Retry once without them.
            if "response_format" not in kwargs and "temperature" not in kwargs:
                raise
            kwargs.pop("response_format", None)
            kwargs.pop("temperature", None)
            completion = self._sdk.chat.completions.create(**kwargs)
        return strip_thinking(completion.choices[0].message.content or "")

    def list_models(self):
        return [m.id for m in self._sdk.models.list().data]


class OllamaClient(ChatClient):
    """
    Ollama through its native API instead of the OpenAI-compatible one, because only the native
    API can set the context window. Ollama's default (4096 tokens) silently cuts off a prompt
    plus a full fixed file; here the window is sized to each request, up to what the model
    supports and (ctx_limit, from the model profile) what fits in GPU memory.

    Windows come in powers of two (8K, 16K, 32K, ... up to whatever the model supports, 128K,
    1M): Ollama reloads a model whenever num_ctx changes, so requests of similar size share one.
    """
    MIN_CTX = 4096
    UNKNOWN_CTX = 8192
    KEEP_ALIVE = "15m"

    def __init__(self, base_url):
        root = re.sub(r"/v1/?$", "", (base_url or "http://127.0.0.1:11434").rstrip("/"))
        self.root = root.replace("//localhost", "//127.0.0.1")  # localhost tries IPv6 first: ~1 s per call on Windows
        self._trained_ctx = {}
        self.ctx_limit = None  # set from the model profile
        self.loads = None  # a model_loading.LoadTracker, set by the bridge, so the UI can show loads

    def _post(self, path, body, timeout):
        import requests
        try:
            r = requests.post(self.root + path, json=body, timeout=timeout)
        except requests.ConnectionError:
            raise ProviderError("Could not reach Ollama. Start Ollama (Settings → Local AI & GPU), then try again.")
        except requests.Timeout:
            raise ProviderError("The local model took too long to answer.")
        if r.status_code == 404:
            raise ProviderError(f"Model not found in Ollama: {body.get('model', '')}. Pull it first.")
        if r.status_code >= 400:
            try:
                message = r.json().get("error") or r.text
            except ValueError:
                message = r.text
            raise ProviderError(f"Ollama error: {message}")
        return r.json()

    def trained_context(self, model):
        """The longest context the model was trained for (from /api/show), cached."""
        if model not in self._trained_ctx:
            try:
                info = self._post("/api/show", {"model": model}, 15).get("model_info") or {}
            except ProviderError:
                return self.UNKNOWN_CTX  # not cached: Ollama may still be starting
            self._trained_ctx[model] = next(
                (int(v) for k, v in info.items() if k.endswith(".context_length")), self.UNKNOWN_CTX)
        return self._trained_ctx[model]

    def context_for(self, model, prompt_chars, max_tokens):
        """Context window for a request: the prompt (about 3 characters per token) plus room for
        a reply as long as the prompt, rounded up to a power of two and capped by what the model
        supports and what fits in memory."""
        prompt_tokens = prompt_chars // 3 + 64
        need = prompt_tokens + min(max_tokens, max(1024, prompt_tokens))
        ctx = self.MIN_CTX
        while ctx < need:
            ctx *= 2
        limit = self.trained_context(model)
        if self.ctx_limit:
            limit = min(limit, self.ctx_limit)
        return max(min(ctx, limit), min(self.MIN_CTX, limit)), prompt_tokens

    def _load(self, model, num_ctx):
        """Loads the model for this context window first, if Ollama doesn't have it loaded that way:
        a request without a prompt makes Ollama load the model with these settings and return (when
        it's already loaded, at once). The chat request then reuses that load, and the UI can show
        the load on its own, with its progress, instead of a long silent first request."""
        body = {"model": model, "keep_alive": self.KEEP_ALIVE, "options": {"num_ctx": num_ctx}}
        if self.loads is None:
            self._post("/api/generate", body, timeout=900)
            return
        with self.loads.track("ollama", self.root, model):
            self._post("/api/generate", body, timeout=900)

    def complete(self, model, system, messages, max_tokens=16000, temperature=None, json_mode=False):
        chars = len(system) + sum(len(m.get("content", "")) for m in messages)
        num_ctx, prompt_tokens = self.context_for(model, chars, max_tokens)
        options = {"num_ctx": num_ctx, "num_predict": max(256, min(max_tokens, num_ctx - prompt_tokens))}
        if temperature is not None:
            options["temperature"] = temperature
        self._load(model, num_ctx)
        body = {"model": model, "stream": False, "keep_alive": self.KEEP_ALIVE, "options": options,
                "messages": [{"role": "system", "content": system}, *messages]}
        if json_mode:
            body["format"] = "json"
        data = self._post("/api/chat", body, timeout=900)
        text = strip_thinking((data.get("message") or {}).get("content", ""))
        if json_mode and data.get("done_reason") == "length":
            raise ProviderError("The local model's reply was cut off (context full). Try a smaller file.")
        return text

    def list_models(self):
        import requests
        try:
            r = requests.get(self.root + "/api/tags", timeout=5)
            r.raise_for_status()
        except requests.RequestException:
            raise ProviderError("Could not reach Ollama. Is it running?")
        return [m["name"] for m in r.json().get("models", [])]


def make_client(provider_id, api_key, base_url=None):
    info = provider_info(provider_id)
    if info["kind"] == "anthropic":
        return AnthropicClient(api_key)
    if provider_id == "ollama":
        client = OllamaClient(base_url or info["base_url"])
    else:
        client = OpenAICompatClient(provider_id, api_key, base_url or info["base_url"])
    if info.get("local"):
        client.local = True  # fixed code comes in a code block, not escaped inside JSON
        # Safe default until the bridge applies the model's profile (model_profile.py), which
        # sizes parts to the model's context window and the GPU memory.
        client.chunk_chars = LOCAL_CHUNK_CHARS
    return client


LOCAL_CHUNK_CHARS = 6000


def chat_models(ids):
    return sorted({i for i in ids if not _NOT_CHAT.search(i)})


def env_key(provider_id):
    env = PROVIDERS.get(provider_id, {}).get("env")
    return os.environ.get(env, "") if env else ""
