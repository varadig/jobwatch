"""The language models jobwatch writes and reads with: DeepSeek first, Claude as the fallback (or the other way round).

Everything that needs a model asks an `Llm` for a JSON answer that matches a schema. The `Llm` tries its providers in
order: if the first one fails (no balance, a refusal, an answer that does not fit the schema), the next one answers.
The company research needs web search, which only Claude offers, so it goes to a provider that can search.

Claude is reached either with an API key or through the Claude Code CLI, which runs on a Claude subscription."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
from abc import ABC, abstractmethod
from dataclasses import dataclass

from jobwatch.env import log
from jobwatch.net import http

ANTHROPIC_MODEL = "claude-opus-5-5"
DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"
DEEPSEEK_MODELS = ("deepseek-chat", "deepseek-reasoner")


class LlmError(Exception):
    """A model could not answer; the message is meant for the user."""


@dataclass
class Completion:
    data: dict       # the answer, already checked against the schema
    model: str       # the model that wrote it
    provider: str    # "deepseek" or "anthropic"
    input_tokens: int = 0
    output_tokens: int = 0


# ---------------------------------------------------------------- checking an answer against a schema
def schema_error(schema, value, path="answer"):
    """Why `value` does not fit the JSON schema (type, required, enum, items), or None if it does. Only the parts of
    JSON Schema that jobwatch's schemas use. Claude's structured outputs guarantee this; other models need checking."""
    kind = schema.get("type")
    if "enum" in schema and value not in schema["enum"]:
        return "%s must be one of %s" % (path, ", ".join(map(str, schema["enum"])))
    checks = {"object": dict, "array": list, "string": str, "boolean": bool}
    if kind in checks and not isinstance(value, checks[kind]):
        return "%s must be %s" % (path, {"object": "an object", "array": "a list", "string": "text", "boolean": "true or false"}[kind])
    if kind == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
        return "%s must be a whole number" % path
    if kind == "object":
        for key in schema.get("required", []):
            if key not in value:
                return "%s is missing “%s”" % (path, key)
        for key, sub in (schema.get("properties") or {}).items():
            if key in value:
                err = schema_error(sub, value[key], "%s.%s" % (path, key))
                if err:
                    return err
    if kind == "array" and "items" in schema:
        for i, item in enumerate(value):
            err = schema_error(schema["items"], item, "%s[%d]" % (path, i))
            if err:
                return err
    return None


def parse_json_answer(text):
    """The JSON object in a model's text (code fences and a lead-in sentence are tolerated)."""
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    if not text.startswith("{") and "{" in text:
        text = text[text.index("{"):text.rindex("}") + 1]
    try:
        data = json.loads(text)
    except ValueError:
        raise LlmError("The model's answer is not valid JSON.")
    if not isinstance(data, dict):
        raise LlmError("The model's answer is not a JSON object.")
    return data


# ---------------------------------------------------------------- providers
class Provider(ABC):
    """One model service. A subclass answers JSON requests and says whether it can search the web."""
    name = ""
    label = ""
    searches_web = False

    @abstractmethod
    def json(self, system, user, schema, effort="medium", timeout=120.0, max_tokens=16000):
        """A Completion whose data fits the schema, or raises LlmError."""

    def research(self, system, user, timeout=600.0):
        raise LlmError("%s cannot search the web." % self.label)


class DeepSeekProvider(Provider):
    """DeepSeek's chat API (OpenAI-compatible). Cheap and good at structured text; it has no web search."""
    name = "deepseek"
    label = "DeepSeek"
    MAX_OUTPUT = 8192   # deepseek-chat's limit; asking for more is an error

    def __init__(self, api_key, model="deepseek-chat", client=http):
        self.api_key = api_key
        self.model = model if model in DEEPSEEK_MODELS else "deepseek-chat"
        self.http = client

    def json(self, system, user, schema, effort="medium", timeout=120.0, max_tokens=16000):
        # json mode needs the word "JSON" and a description of the shape; the schema is validated on the way back
        contract = ("\n\nReply with one JSON object only (no prose, no code fences) that fits this JSON schema:\n"
                    + json.dumps(schema, ensure_ascii=False))
        body = {"model": self.model, "response_format": {"type": "json_object"},
                "max_tokens": min(max_tokens, self.MAX_OUTPUT), "temperature": 0.2 if effort == "low" else 0.7,
                "messages": [{"role": "system", "content": system + contract}, {"role": "user", "content": user}]}
        reply = self._post(body, timeout)
        choice = (reply.get("choices") or [{}])[0]
        if choice.get("finish_reason") == "length":
            raise LlmError("DeepSeek's answer was too long, try again.")
        data = parse_json_answer((choice.get("message") or {}).get("content"))
        err = schema_error(schema, data)
        if err:
            raise LlmError("DeepSeek's answer does not fit: %s." % err)
        usage = reply.get("usage") or {}
        return Completion(data, reply.get("model") or self.model, self.name, usage.get("prompt_tokens", 0),
                          usage.get("completion_tokens", 0))

    def _post(self, body, timeout):
        try:
            raw = self.http.get(DEEPSEEK_URL, data=json.dumps(body).encode("utf-8"), timeout=timeout, headers={
                "Authorization": "Bearer " + self.api_key, "Content-Type": "application/json"})
        except urllib.error.HTTPError as ex:
            raise LlmError(self._http_message(ex))
        except (urllib.error.URLError, TimeoutError, OSError):
            raise LlmError("Cannot reach the DeepSeek API (network error).")
        try:
            return json.loads(raw)
        except ValueError:
            raise LlmError("DeepSeek sent something that is not JSON.")

    @staticmethod
    def _http_message(ex):
        try:
            detail = json.loads(ex.read().decode("utf-8", "replace")).get("error", {}).get("message", "")
        except Exception:
            detail = ""
        known = {401: "Invalid DeepSeek API key (Settings → AI).", 402: "The DeepSeek balance is used up (top it up at platform.deepseek.com).",
                 429: "DeepSeek: too many requests, try again in a few minutes."}
        if ex.code in known:
            return known[ex.code]
        return "DeepSeek API error (%s): %s" % (ex.code, detail or ex.reason)


class AnthropicProvider(Provider):
    """Claude: structured outputs are guaranteed by the API, and it can search the web."""
    name = "anthropic"
    label = "Claude"
    searches_web = True

    def __init__(self, api_key, model=ANTHROPIC_MODEL):
        self.api_key = api_key
        self.model = model

    def json(self, system, user, schema, effort="medium", timeout=120.0, max_tokens=16000):
        resp = self._create(timeout, max_tokens=max_tokens, system=system,
                            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
                            messages=[{"role": "user", "content": user}])
        self._check(resp)
        data = parse_json_answer("".join(b.text for b in resp.content if b.type == "text"))
        usage = getattr(resp, "usage", None)
        return Completion(data, resp.model, self.name, getattr(usage, "input_tokens", 0) or 0, getattr(usage, "output_tokens", 0) or 0)

    def research(self, system, user, timeout=600.0):
        """(text, sources): a briefing written with Claude's web search and page reading. A long turn the server
        pauses (pause_turn) is continued a few times; every part of the answer is kept."""
        tools = [{"type": "web_search_20260209", "name": "web_search", "max_uses": 8},
                 {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 5}]
        messages = [{"role": "user", "content": user}]
        blocks = []
        for _ in range(5):
            resp = self._create(timeout, max_tokens=16000, system=system, tools=tools,
                                output_config={"effort": "medium"}, messages=messages)
            blocks.extend(resp.content)
            if resp.stop_reason != "pause_turn":
                break
            messages = [messages[0], {"role": "assistant", "content": blocks}]
        if resp.stop_reason == "refusal":
            raise LlmError("The model refused the request.")
        text = "".join(b.text for b in blocks if b.type == "text").strip()
        if not text:
            raise LlmError("The research came back empty (%s)." % resp.stop_reason)
        return text, research_sources(blocks)

    @staticmethod
    def _check(resp):
        if resp.stop_reason == "refusal":
            raise LlmError("The model refused the request.")
        if resp.stop_reason == "max_tokens":
            raise LlmError("The response was too long, try again.")

    def _create(self, timeout, **kw):
        """One request, with the API's errors turned into LlmError."""
        import anthropic
        client = anthropic.Anthropic(api_key=self.api_key or None, timeout=timeout, max_retries=2)
        try:
            return client.beta.messages.create(model=self.model, betas=["server-side-fallback-2026-07-01"],
                                               fallbacks="default", **kw)
        except anthropic.AuthenticationError:
            raise LlmError("Invalid Anthropic API key (Settings → AI).")
        except anthropic.PermissionDeniedError:
            raise LlmError("The API key has no permission for this model.")
        except anthropic.RateLimitError:
            raise LlmError("Claude API: too many requests, try again in a few minutes.")
        except anthropic.BadRequestError as ex:
            raise LlmError("Claude API bad request: %s" % ex.message)
        except anthropic.APIStatusError as ex:
            raise LlmError("Claude API error (%s): %s" % (ex.status_code, ex.message))
        except anthropic.APIConnectionError:
            raise LlmError("Cannot reach the Claude API (network error).")


class ClaudeCliProvider(Provider):
    """Claude through the Claude Code CLI on this machine, paid by the subscription it is logged in with."""
    name = "anthropic"
    label = "Claude"
    searches_web = True
    SUBSCRIPTION_LOGINS = ("claude.ai", "oauth_token")

    def __init__(self, model=ANTHROPIC_MODEL):
        self.model = model
        self._login_checked = False

    def json(self, system, user, schema, effort="medium", timeout=120.0, max_tokens=16000):
        events = self._run(system, user, timeout, ["--tools", "", "--effort", effort, "--output-format", "json",
                                                   "--json-schema", json.dumps(schema)])
        result = self._result(events)
        data = result.get("structured_output")
        if data is None:
            data = parse_json_answer(result.get("result"))
        err = schema_error(schema, data)
        if err:
            raise LlmError("Claude's answer does not fit: %s." % err)
        usage = result.get("usage") or {}
        tokens_in = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        model = next(iter(result.get("modelUsage") or {}), self.model)
        return Completion(data, model, self.name, tokens_in, usage.get("output_tokens") or 0)

    def research(self, system, user, timeout=600.0):
        events = self._run(system, user, timeout, [
            "--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch,WebFetch", "--effort", "medium",
            "--output-format", "stream-json", "--verbose"])
        text = (self._result(events).get("result") or "").strip()
        if not text:
            raise LlmError("The research came back empty.")
        return text, cli_sources(text, events)

    def _run(self, system, user, timeout, args):
        """The events the CLI printed for one prompt."""
        exe, env = claude_executable(), subscription_env()
        if not exe:
            raise LlmError("Claude Code is not installed here (the “claude” command), see Settings → AI.")
        # an empty folder, so no project instructions or files are picked up
        with tempfile.TemporaryDirectory() as folder:
            self._check_login(exe, env, folder)
            prompt_file = os.path.join(folder, "system.txt")
            with open(prompt_file, "w", encoding="utf-8") as f:
                f.write(system)
            command = [exe, "-p", "--safe-mode", "--setting-sources", "", "--strict-mcp-config",
                       "--no-session-persistence", "--model", self.model, "--system-prompt-file", prompt_file] + args
            out = self._call(command, env, folder, timeout, user)
        events = []
        for line in out.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                events.append(event)
        return events

    def _check_login(self, exe, env, folder):
        """A CLI logged in with an API key would bill the API, which this provider exists to avoid."""
        if self._login_checked:
            return
        try:
            status = json.loads(self._call([exe, "auth", "status"], env, folder, 30.0))
        except ValueError:
            status = {}
        if not status.get("loggedIn") or status.get("authMethod") not in self.SUBSCRIPTION_LOGINS:
            raise LlmError("Claude Code is not logged in with a subscription: run “claude auth login” on this machine.")
        self._login_checked = True

    @staticmethod
    def _call(command, env, folder, timeout, stdin=""):
        try:
            done = subprocess.run(command, input=stdin, env=env, cwd=folder, timeout=timeout, capture_output=True,
                                  encoding="utf-8", errors="replace",
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise LlmError("Claude Code did not answer in time.")
        except OSError as ex:
            raise LlmError("Claude Code could not be started: %s" % ex)
        if not done.stdout.strip():
            raise LlmError("Claude Code failed: %s" % (done.stderr.strip()[:300] or "exit code %d" % done.returncode))
        return done.stdout

    @staticmethod
    def _result(events):
        result = next((e for e in reversed(events) if e.get("type") == "result"), None)
        if result is None:
            raise LlmError("Claude Code sent no answer.")
        if result.get("stop_reason") == "refusal":
            raise LlmError("The model refused the request.")
        if result.get("is_error") or result.get("subtype") != "success":
            raise LlmError("Claude Code: %s" % str(result.get("result") or result.get("subtype"))[:300])
        return result


def claude_executable():
    """The path of the `claude` program, or None. JOBWATCH_CLAUDE_BIN names it when it is not on the PATH."""
    found = os.environ.get("JOBWATCH_CLAUDE_BIN") or shutil.which("claude")
    if found and found.lower().endswith(".cmd"):
        # npm's .cmd shim goes through cmd.exe, which mangles JSON arguments
        exe = os.path.join(os.path.dirname(found), "node_modules", "@anthropic-ai", "claude-code", "bin", "claude.exe")
        if os.path.exists(exe):
            return exe
    return found


def subscription_env():
    """The environment for the CLI without anything that would point it at a paid API (keys, Bedrock, Vertex)."""
    keep = ("CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH")
    return {k: v for k, v in os.environ.items()
            if k in keep or not (k.startswith(("ANTHROPIC_", "CLAUDE_CODE_")) or k == "CLAUDECODE")}


def subscription_allowed():
    """False in the hosted mode, where the users must not run on the owner's subscription."""
    return not os.environ.get("JOBWATCH_NO_SUBSCRIPTION")


def uses_subscription(cfg):
    return (cfg.get("llm") or {}).get("claude") == "subscription" and subscription_allowed()


def cli_sources(text, events):
    """[(title, url)] of a briefing written by the CLI: the links in the text; without them the pages read, then the
    search results."""
    cited = re.findall(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)", text)
    fetched, found = [], []
    for event in events:
        content = (event.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "tool_use" and block.get("name") == "WebFetch":
                fetched.append((None, (block.get("input") or {}).get("url")))
            elif block.get("type") == "tool_result" and isinstance(block.get("content"), str):
                links = re.search(r"Links: (\[.*?\}\])", block["content"])
                try:
                    found.extend((r.get("title"), r.get("url")) for r in json.loads(links.group(1)) if links)
                except (AttributeError, ValueError):
                    pass
    out, seen = [], set()
    for title, url in cited or (fetched + found[:12]):
        if url and url.startswith("http") and url not in seen:
            seen.add(url)
            out.append((title or url, url))
    return out


def research_sources(blocks):
    """[(title, url)] a web-searched briefing rests on: the citations; without them the pages read, then the search
    results."""
    cited, fetched, found = [], [], []
    for b in blocks:
        kind = getattr(b, "type", "")
        if kind == "text":
            for c in getattr(b, "citations", None) or []:
                cited.append((getattr(c, "title", None), getattr(c, "url", None)))
        elif kind == "web_fetch_tool_result":
            c = getattr(b, "content", None)
            fetched.append((getattr(getattr(c, "content", None), "title", None), getattr(c, "url", None)))
        elif kind == "web_search_tool_result":
            c = getattr(b, "content", None)
            for r in c if isinstance(c, list) else []:   # an error is an object, not a list
                found.append((getattr(r, "title", None), getattr(r, "url", None)))
    out, seen = [], set()
    for title, url in cited or (fetched + found[:12]):
        if url and url.startswith("http") and url not in seen:
            seen.add(url)
            out.append((title or url, url))
    return out


# ---------------------------------------------------------------- the router
def _no_observer(provider, purpose, seconds, error=None, completion=None, fell_back_from=None):
    """What a call to the models reports to (see services.activity.model_call); the server sets the real one."""


observer = _no_observer


class Llm:
    """The providers in the order they are tried. Falsy when no key is set at all."""

    def __init__(self, providers=()):
        self.providers = list(providers)

    def __bool__(self):
        return bool(self.providers)

    @property
    def can_search_web(self):
        return any(p.searches_web for p in self.providers)

    @property
    def names(self):
        return [p.label for p in self.providers]

    def json(self, purpose="", **request):
        """A Completion from the first provider that can answer; when all fail, one error that lists why. `purpose`
        says what it is for, in the activity log."""
        if not self.providers:
            raise LlmError("No AI key is set (Settings → AI).")
        errors, failed = [], None
        for provider in self.providers:
            started = time.monotonic()
            try:
                done = provider.json(**request)
            except LlmError as ex:
                observer(provider, purpose, time.monotonic() - started, error=str(ex), fell_back_from=failed)
                errors.append("%s: %s" % (provider.label, ex))
                failed = provider.label
                if provider is not self.providers[-1]:
                    log.warning("%s failed (%s); trying %s", provider.label, ex, self.providers[self.providers.index(provider) + 1].label)
                continue
            observer(provider, purpose, time.monotonic() - started, completion=done, fell_back_from=failed)
            return done
        raise LlmError(errors[0] if len(errors) == 1 else "; ".join(errors))

    def research(self, system, user, timeout=600.0):
        """(text, sources) from a provider that can search the web."""
        for provider in self.providers:
            if provider.searches_web:
                started = time.monotonic()
                try:
                    text, sources = provider.research(system, user, timeout)
                except LlmError as ex:
                    observer(provider, "company research", time.monotonic() - started, error=str(ex))
                    raise
                observer(provider, "company research", time.monotonic() - started)
                return text, sources
        raise LlmError("The company research needs web search: add an Anthropic API key or turn on the Claude subscription (Settings → AI).")


def llm_for(cfg):
    """The Llm for the settings: DeepSeek and Claude, whichever are set up, the preferred one first. With the Claude
    subscription the Anthropic API key is never used, and when Claude is first there is no paid fallback."""
    ai = cfg.get("llm") or {}
    providers = {}
    deepseek_key = cfg.get("deepseek_api_key") or os.environ.get("DEEPSEEK_API_KEY", "")
    if deepseek_key:
        providers["deepseek"] = DeepSeekProvider(deepseek_key, ai.get("deepseek_model") or "deepseek-chat")
    anthropic_key = cfg.get("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY", "")
    first = ai.get("primary") if ai.get("primary") in ("deepseek", "anthropic") else "deepseek"
    if uses_subscription(cfg):
        providers["anthropic"] = ClaudeCliProvider()
        if first == "anthropic":
            providers.pop("deepseek", None)
    elif anthropic_key:
        providers["anthropic"] = AnthropicProvider(anthropic_key)
    return Llm(sorted(providers.values(), key=lambda p: p.name != first))
