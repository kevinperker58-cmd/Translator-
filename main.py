#!/usr/bin/env python3
"""Telegram Android APK / AAB builder (GitHub Actions edition).

Flow:  Telegram (link to the project ZIP: Dropbox / Google Drive / GitHub / any https link)
       -> the bot asks: [Debug APK] [Release APK] [AAB (Play Store)]
       -> GitHub Actions opens the project, maps every folder/file/path, detects the needed versions
          (AGP / Gradle / JDK ...), remembers them, then builds ONLY the chosen APK type (auto-fix loop in
          build.yml: it keeps repairing the project and retrying until the build passes or nothing more can be fixed)
       -> APK is published as a GitHub Release -> the bot sends the download link.

Features: live progress bar + log tail, inline Cancel button, queue, per-user limit, /last,
          structured build report (attempts, fixes, diagnosis), retry/back-off for Telegram and GitHub API.
The bot only talks to Telegram and the GitHub API, so it can run anywhere. Long polling.

Environment variables:  BOT_TOKEN, GITHUB_TOKEN, ALLOWED_USER_IDS
                        optional: GH_REPO, BUILD_TIMEOUT_SECONDS, MAX_QUEUE, MAX_PER_USER, ENABLE_HEALTH, PORT
"""
import html
import json
import logging
import os
import queue
import re
import signal
import threading
import time
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse

import requests

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

def load_env_file():
    """Load .env values without requiring python-dotenv.

    Hosting-panel environment variables take priority; .env only fills
    variables that are not already present in the process environment.
    """
    candidates = [Path(__file__).resolve().parent / ".env", Path.cwd() / ".env"]
    seen = set()
    for env_path in candidates:
        try:
            resolved = env_path.resolve()
            if resolved in seen or not resolved.is_file():
                continue
            seen.add(resolved)
            for raw_line in resolved.read_text(encoding="utf-8-sig").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("export "):
                    line = line[7:].strip()
                if "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip()
                if not key or not key.replace("_", "").isalnum():
                    continue
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                    value = value[1:-1]
                elif " #" in value:
                    value = value.split(" #", 1)[0].rstrip()
                os.environ.setdefault(key, value)
        except OSError:
            # A missing/unreadable .env is fine when the host injects variables.
            continue


load_env_file()


def env(name, default=""):
    value = os.environ.get(name, default)
    return value.strip() if isinstance(value, str) else str(value).strip()


def env_int(name, default):
    try:
        return int(env(name) or default)
    except ValueError:
        return default


BOT_TOKEN = env("BOT_TOKEN")
GH_TOKEN = env("GITHUB_TOKEN")  # kept in an environment variable on purpose: a token written
#                                 into code in a public repo is revoked by GitHub automatically
GH_REPO = env("GH_REPO", "kevinperker58-cmyk/Translator-")  # owner/repo that holds .github/workflows/build.yml
GH_WORKFLOW = "build.yml"
GH_API = "https://api.github.com"

ALLOWED_USER_IDS = {
    int(x) for x in re.split(r"[,\s]+", env("ALLOWED_USER_IDS")) if x.lstrip("-").isdigit()
}

BUILD_TIMEOUT = env_int("BUILD_TIMEOUT_SECONDS", 11400)  # a bit more than the workflow's own 180 min limit
MAX_QUEUE = env_int("MAX_QUEUE", 5)
MAX_PER_USER = env_int("MAX_PER_USER", 2)
STALE_SECONDS = env_int("STALE_UPDATE_SECONDS", 900)
ENABLE_HEALTH = env("ENABLE_HEALTH", "1") == "1"  # Render needs an open port
PORT = env_int("PORT", 10000)
MEMORY_FILE = Path(env("MEMORY_FILE", "project_memory.json"))  # remembered project info (best effort on Render's disk)
PENDING_TTL = 3600  # seconds a Debug/Release choice stays valid

API = f"https://api.telegram.org/bot{BOT_TOKEN}"
START_TIME = time.time()
SESSION = requests.Session()
SESSION.headers["User-Agent"] = "telegram-apk-builder/6.1"
GH_HEADERS = {
    "Authorization": f"Bearer {GH_TOKEN}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}

# --------------------------------------------------------------------------
# Logging (secrets are scrubbed from every line)
# --------------------------------------------------------------------------


class RedactingFormatter(logging.Formatter):
    def format(self, record):
        text = super().format(record)
        for secret in (BOT_TOKEN, GH_TOKEN):
            if secret:
                text = text.replace(secret, "***")
        return re.sub(r"bot\d{6,}:[A-Za-z0-9_-]{20,}", "bot***", text)


_handler = logging.StreamHandler()
_handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(message)s"))
logging.basicConfig(level=logging.INFO, handlers=[_handler], force=True)
log = logging.getLogger("apk-builder")
logging.getLogger("urllib3").setLevel(logging.WARNING)


class BuildError(Exception):
    """Error whose message is safe to show to the user."""


class TelegramError(Exception):
    pass


# --------------------------------------------------------------------------
# Telegram helpers
# --------------------------------------------------------------------------


def tg(method, data=None, timeout=60, retries=3):
    """Telegram Bot API call with back-off for network errors and flood limits (HTTP 429)."""
    for attempt in range(1, retries + 1):
        try:
            response = SESSION.post(f"{API}/{method}", data=data, timeout=timeout)
        except requests.RequestException as exc:
            if attempt < retries:
                time.sleep(2 * attempt)
                continue
            raise TelegramError(f"{method}: network error ({type(exc).__name__})") from None
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if payload.get("ok"):
            return payload["result"]
        if response.status_code == 429 and attempt < retries:
            wait = int((payload.get("parameters") or {}).get("retry_after", 3))
            time.sleep(min(wait, 30) + 1)
            continue
        if response.status_code >= 500 and attempt < retries:
            time.sleep(2 * attempt)
            continue
        raise TelegramError(f"{method}: HTTP {response.status_code} {payload.get('description', '')}".strip())
    raise TelegramError(f"{method}: failed")


def say(chat_id, text):
    """Send plain text; long messages are split in several parts."""
    text = str(text)
    parts, current = [], ""
    for line in text.split("\n"):
        while len(line) > 3900:
            parts.append(line[:3900])
            line = line[3900:]
        if len(current) + len(line) + 1 > 3900:
            parts.append(current)
            current = ""
        current += line + "\n"
    if current.strip():
        parts.append(current)
    for part in parts[:4]:
        try:
            tg("sendMessage", {"chat_id": chat_id, "text": part.rstrip(),
                               "link_preview_options": json.dumps({"is_disabled": True})})
        except TelegramError as exc:
            log.warning("sendMessage failed: %s", exc)


def esc(text):
    return html.escape(str(text), quote=False)


KINDS = ("debug", "release", "aab")


def kind_label(kind):
    """Human name of a build type: 'DEBUG APK', 'RELEASE APK' or 'AAB (release bundle)'."""
    return "AAB (release bundle)" if kind == "aab" else f"{(kind or 'debug').upper()} APK"


def bar(pct, width=12):
    pct = max(0, min(100, int(pct)))
    full = pct * width // 100
    return "\u2588" * full + "\u2591" * (width - full) + f" {pct}%"


def tail_log(lines, count=14, width=64, limit=2400):
    out = [ln.rstrip()[:width] for ln in lines if ln.strip()][-count:]
    return "\n".join(out)[-limit:]


def render(title, pct, started, status="", tail=""):
    mins, secs = divmod(int(time.time() - started), 60)
    out = [f"<b>{esc(title)}</b>", f"{bar(pct)}   {mins:02d}:{secs:02d}"]
    if status:
        out.append(esc(status[:200]))
    if tail:
        out.append("\n<b>Live log</b>\n<pre>" + esc(tail) + "</pre>")
    return "\n".join(out)[:4000]


LIVE_RE = re.compile(r"^@@ pct=(\d+) status=(.*)$")


def parse_live(body):
    """Release notes written by build.yml: first line '@@ pct=NN status=...', then the log tail."""
    lines = body.replace("\r", "").split("\n")
    match = LIVE_RE.match(lines[0].strip()) if lines else None
    if not match:
        return None
    return int(match.group(1)), match.group(2).strip(), tail_log(lines[1:])


class Progress:
    """One status message edited in place, with an inline Cancel button while the build runs."""

    def __init__(self, chat_id, job_id=None):
        self.chat_id = chat_id
        self.job_id = job_id
        self.message_id = None
        self.last = None

    def _markup(self, keyboard):
        buttons = []
        if keyboard and self.job_id:
            buttons = [[{"text": "Cancel build", "callback_data": f"c:{self.job_id}"}]]
        return json.dumps({"inline_keyboard": buttons})

    def set(self, html_text, keyboard=True):
        html_text = html_text[:4000]
        if (html_text, keyboard) == self.last:
            return
        data = {"chat_id": self.chat_id, "text": html_text, "parse_mode": "HTML"}
        try:
            if self.message_id is None:
                if keyboard:
                    data["reply_markup"] = self._markup(True)
                self.message_id = tg("sendMessage", data)["message_id"]
            else:
                data["message_id"] = self.message_id
                data["reply_markup"] = self._markup(keyboard)
                tg("editMessageText", data, retries=2)
            self.last = (html_text, keyboard)
        except TelegramError as exc:
            log.debug("progress update skipped: %s", exc)

    def final(self, text, pct=None):
        body = f"<b>{esc(text)}</b>"
        if pct is not None:
            body += f"\n{bar(pct)}"
        self.set(body, keyboard=False)


# --------------------------------------------------------------------------
# Link / text helpers
# --------------------------------------------------------------------------


def normalize_share_url(url):
    """Dropbox share links open a preview page by default -> force a real download (?dl=1).
    A plain GitHub repository link -> the ZIP of its default branch."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host == "dropbox.com" or host.endswith(".dropbox.com"):
        query = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k not in ("dl", "raw")]
        query.append(("dl", "1"))
        return parsed._replace(query=urlencode(query)).geturl()
    if host == "github.com":
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) == 2 or (len(parts) >= 4 and parts[2] == "tree"):
            owner, repo = parts[0], re.sub(r"\.git$", "", parts[1])
            ref = "/".join(parts[3:]) if len(parts) >= 4 else ""
            zip_path = f"/{owner}/{repo}/archive/refs/heads/{ref}.zip" if ref else f"/{owner}/{repo}/archive/HEAD.zip"
            return parsed._replace(path=zip_path, query="", fragment="").geturl()
    return url


def project_name(url):
    parsed = urlparse(url)
    parts = [p for p in parsed.path.split("/") if p]
    if (parsed.hostname or "").lower() == "github.com" and len(parts) >= 2:
        return re.sub(r"\.git$", "", parts[1])
    return Path(parsed.path).name or "project.zip"


def safe_name(text):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("._") or "app"


def gh(method, path, retries=3, **kwargs):
    """GitHub API call; retries network errors, 5xx and rate limits."""
    if not GH_TOKEN:
        raise BuildError("GITHUB_TOKEN is not set. The owner must add it as an environment variable.")
    headers = dict(GH_HEADERS)
    headers.update(kwargs.pop("headers", {}))
    for attempt in range(1, retries + 1):
        try:
            resp = SESSION.request(method, f"{GH_API}{path}", headers=headers, timeout=30, **kwargs)
        except requests.RequestException as exc:
            if attempt < retries:
                time.sleep(2 * attempt)
                continue
            raise BuildError(f"GitHub network error ({type(exc).__name__}). Try again.") from None
        limited = resp.status_code in (403, 429) and resp.headers.get("x-ratelimit-remaining") == "0"
        if (resp.status_code >= 500 or limited) and attempt < retries:
            reset = int(resp.headers.get("x-ratelimit-reset", "0") or 0)
            time.sleep(min(60, max(3, reset - int(time.time()))) if limited else 2 * attempt)
            continue
        return resp
    raise BuildError("GitHub API is not reachable. Try again.")


def fetch_asset(asset, as_json=False):
    """Download a small release asset (works for public and private repositories)."""
    text = None
    try:
        resp = gh("GET", f"/repos/{GH_REPO}/releases/assets/{asset['id']}",
                  headers={"Accept": "application/octet-stream"}, allow_redirects=True)
        if resp.status_code == 200:
            text = resp.text
    except (BuildError, KeyError):
        pass
    if text is None:
        try:
            text = SESSION.get(asset["browser_download_url"], timeout=30).text
        except (requests.RequestException, KeyError):
            return None
    if as_json:
        try:
            return json.loads(text)
        except ValueError:
            return None
    return text


def autofix_lines(text):
    seen = []
    for line in text.splitlines():
        if line.startswith("[auto-fix]") and not line.startswith(("[auto-fix] stopped", "[auto-fix] diagnosis")):
            clean = line.replace("[auto-fix]", "", 1).strip()
            if clean and clean not in seen:
                seen.append(clean)
    return seen[:12]


def summarize_failure(text):
    text = text.rsplit("=== Attempt", 1)[-1]  # only the last attempt matters
    match = re.search(r"\* What went wrong:\n(.*?)(?:\n\* Try:|\Z)", text, re.S)
    if match:
        seen, lines = set(), []
        for line in match.group(1).splitlines():  # Gradle repeats the same lines many times
            key = line.strip()
            if key and key not in seen:
                seen.add(key)
                lines.append(line.rstrip()[:150])
        summary = "\n".join(lines[:14])
    else:
        summary = "\n".join(text.strip().splitlines()[-18:])
    errs = []
    for ln in re.findall(r"^.*(?:fatal error|error): .*$", text, re.M):  # compiler errors (clang/javac/kotlinc)
        ln = re.sub(r"^(?:C/C\+\+:\s*)?\s*", "", ln)[-170:]
        if ln not in errs:
            errs.append(ln)
    for ln in re.findall(r"^e: .*$", text, re.M):  # kotlinc
        ln = re.sub(r"file:///\S*/src/", "", ln)[-170:]
        if ln not in errs:
            errs.append(ln)
    if errs:
        summary = "Compiler error:\n" + "\n".join(errs[:4]) + "\n\n" + summary
    summary = summary[:1500]
    if re.search(r"(?i)could not (resolve|get|GET)|status code 40[134]|UnknownHost|Connection reset", text):
        summary += "\n\nA dependency download failed (network or removed library)."
    return summary or "No details in the build log."


def human_time(seconds):
    mins, secs = divmod(int(seconds), 60)
    return f"{mins}m {secs:02d}s" if mins else f"{secs}s"


def success_message(apks, report, fixes, elapsed, kind="", info=None, map_url=None):
    attempts = (report or {}).get("attempts")
    head = "Build successful"
    if attempts and attempts > 1:
        head += f" (after {attempts} attempts)"
    lines = [head + (f" [{kind.upper()}]" if kind else "") + f" - {human_time(elapsed)}"]
    summary = project_summary(info, report)
    if summary:
        lines.append("\n" + summary)
    if map_url:
        lines.append(f"Folder/file map: {map_url}")

    def kind_of(name):
        if name.lower().endswith(".aab"):
            return "aab"
        found = re.findall(r"debug|release", name.lower())
        return found[-1] if found else ""

    has_aab = False
    for asset in sorted(apks, key=lambda a: (KINDS.index(kind_of(a["name"])) if kind_of(a["name"]) in KINDS else 9, a["name"])):
        kind = kind_of(asset["name"])
        has_aab = has_aab or kind == "aab"
        label = {"debug": "[DEBUG] ", "release": "[RELEASE] ", "aab": "[AAB] "}.get(kind, "")
        lines.append(f"\n{label}{asset['name']}  ({asset['size'] / 1048576:.1f} MB)\n{asset['browser_download_url']}")
    if has_aab:
        lines.append("\nNote: an .aab is for uploading to Google Play. It cannot be installed on a phone directly "
                     "(build a Debug or Release APK for that). If the project had no release keystore it is signed "
                     "with a generated key, so for Play upload use your own upload key.")
    if fixes:
        lines.append(f"\nAuto-fixed {len(fixes)} problem(s):")
        lines += [f"- {fx[:170]}" for fx in fixes[:10]]
    env_line = []
    if report:
        for key, label in (("gradle", "Gradle"), ("jdk", "JDK"), ("agp", "AGP")):
            if report.get(key):
                env_line.append(f"{label} {report[key]}")
    if env_line:
        lines.append("\nBuilt with " + ", ".join(env_line))
    return "\n".join(lines)


def failure_message(report, fixes, log_text, conclusion, log_url, run_url, kind="", info=None):
    attempts = (report or {}).get("attempts")
    lines = [(f"{kind.upper()} " if kind else "") + "build failed" + (f" after {attempts} attempt(s)." if attempts else ".")]
    summary = project_summary(info, report)
    if summary:
        lines.append("\n" + summary)
    diagnosis = (report or {}).get("diagnosis") or []
    if diagnosis:
        lines.append("\nWhat is wrong:")
        lines += [f"- {d[:260]}" for d in diagnosis]
    if log_text:
        lines.append("\nLast error:\n" + summarize_failure(log_text))
    elif not diagnosis:
        lines.append(f"\n(workflow result: {conclusion})")
    if fixes:
        lines.append(f"\nAuto-fix already applied ({len(fixes)}):")
        lines += [f"- {fx[:150]}" for fx in fixes[:8]]
    stopped = (report or {}).get("stopped")
    if stopped:
        lines.append(f"\nAuto-fix stopped: {stopped}.")
    if log_url:
        lines.append(f"\nFull log: {log_url}")
    lines.append(f"Run: {run_url}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Job pipeline (GitHub Actions does the building)
# --------------------------------------------------------------------------


@dataclass
class Job:
    chat_id: int
    url: str
    name: str
    build_type: str = "debug"
    created: float = field(default_factory=time.time)
    cancel: threading.Event = field(default_factory=threading.Event)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    progress: object = None


registry = {}  # job id -> Job (queued or running), used by the Cancel button
reg_lock = threading.Lock()
jobs: "queue.Queue[Job]" = queue.Queue()
current_job = None
current_lock = threading.Lock()
last_result = {}  # chat id -> last result text, for /last
pending = {}  # token -> (chat_id, url, name, created): link received, waiting for the Debug/Release choice
pending_lock = threading.Lock()
memory_lock = threading.Lock()


def load_memory():
    try:
        data = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


project_memory = load_memory()  # chat id (str) -> {project name -> info}; also written to MEMORY_FILE


def remember_project(chat_id, name, kind, info, report):
    """Keep what the build learned about the project (structure summary + versions used)."""
    if not info:
        return
    entry = {
        "time": int(time.time()), "build_type": kind, "root": info.get("root"), "modules": info.get("modules"),
        "agp": (report or {}).get("agp") or info.get("agp"), "gradle": (report or {}).get("gradle") or info.get("gradle"),
        "jdk": (report or {}).get("jdk") or info.get("jdk"), "kotlin": info.get("kotlin"),
        "compileSdk": info.get("compileSdk"), "minSdk": info.get("minSdk"), "targetSdk": info.get("targetSdk"),
        "applicationId": info.get("applicationId"), "native": info.get("native"), "files": info.get("files"),
        "wrapper": info.get("wrapper"), "build_files": info.get("build_files"),
    }
    with memory_lock:
        project_memory.setdefault(str(chat_id), {})[name] = entry
        try:
            tmp = MEMORY_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(project_memory, indent=1), encoding="utf-8")
            tmp.replace(MEMORY_FILE)
        except OSError as exc:
            log.warning("could not save project memory: %s", exc)


def project_summary(info, report=None):
    if not info:
        return ""
    report = report or {}
    parts = []
    if info.get("modules"):
        parts.append("modules: " + ", ".join(info["modules"][:8]))
    if info.get("files"):
        parts.append(f"{info['files']} files")
    versions = []
    for key, label in (("agp", "AGP"), ("gradle", "Gradle"), ("jdk", "JDK"), ("kotlin", "Kotlin")):
        val = report.get(key) or info.get(key)
        if val:
            versions.append(f"{label} {val}")
    for key, label in (("compileSdk", "compileSdk"), ("minSdk", "minSdk")):
        if info.get(key):
            versions.append(f"{label} {info[key]}")
    lines = []
    if parts:
        lines.append("Project: " + ", ".join(parts))
    if versions:
        lines.append("Versions: " + ", ".join(versions))
    if info.get("root"):
        lines.append("Root path: " + info["root"].split("/src/", 1)[-1] if "/src/" in info["root"] else "Root path: " + info["root"])
    return "\n".join(lines)


def cancel_run(run_id):
    try:
        gh("POST", f"/repos/{GH_REPO}/actions/runs/{run_id}/cancel")
    except BuildError as exc:
        log.warning("cancel failed: %s", exc)


def build_on_github(job, progress, url, stem):
    """Start the workflow, wait for it, return (run_url, tag, conclusion)."""
    tag = f"b{int(time.time())}"
    t0 = time.time()
    progress.set(render("Starting", 1, t0, "Sending build request to GitHub..."))

    repo = gh("GET", f"/repos/{GH_REPO}")
    if repo.status_code != 200:
        raise BuildError(f"Cannot open repo {GH_REPO} (HTTP {repo.status_code}). Check GH_REPO and the token.")
    branch = repo.json().get("default_branch", "main")

    resp = gh(
        "POST",
        f"/repos/{GH_REPO}/actions/workflows/{GH_WORKFLOW}/dispatches",
        json={"ref": branch, "inputs": {"url": url, "tag": tag, "name": stem, "type": job.build_type}},
    )
    if resp.status_code != 204:
        raise BuildError(
            f"GitHub refused the build request (HTTP {resp.status_code}). Is .github/workflows/{GH_WORKFLOW} "
            "in the repo, and does the token have the 'repo' and 'workflow' scopes?"
        )

    run = None
    deadline = time.time() + 180
    while time.time() < deadline and not run:
        if job.cancel.wait(4):
            raise BuildError("Build cancelled.")
        try:
            r = gh("GET", f"/repos/{GH_REPO}/actions/workflows/{GH_WORKFLOW}/runs",
                   params={"event": "workflow_dispatch", "per_page": 10})
        except BuildError:
            continue
        if r.status_code == 200:
            for item in r.json().get("workflow_runs", []):
                if item.get("display_title") == f"Build {tag}":
                    run = item
                    break
    if not run:
        raise BuildError("GitHub did not start the build in time. Try again.")

    run_id, run_url = run["id"], run["html_url"]
    started = time.time()
    step = "Waiting for a GitHub runner..."
    pct, log_tail = 2, ""
    errors = 0
    while True:
        if job.cancel.is_set() or time.time() - started > BUILD_TIMEOUT:
            cancel_run(run_id)
            raise BuildError("Build cancelled." if job.cancel.is_set() else "Build timed out.")
        try:
            info = gh("GET", f"/repos/{GH_REPO}/actions/runs/{run_id}")
            if info.status_code == 200:
                data = info.json()
                if data.get("status") == "completed":
                    progress.set(render("Finishing", 100, started, "Collecting results..."), keyboard=False)
                    return run_url, tag, data.get("conclusion")
                live = None
                rel = gh("GET", f"/repos/{GH_REPO}/releases/tags/{tag}")
                if rel.status_code == 200:
                    live = parse_live(rel.json().get("body") or "")
                if live:
                    pct = max(pct, live[0])
                    step = live[1] or step
                    log_tail = live[2]
                else:
                    jobs_resp = gh("GET", f"/repos/{GH_REPO}/actions/runs/{run_id}/jobs")
                    if jobs_resp.status_code == 200:
                        for j in jobs_resp.json().get("jobs", []):
                            steps = j.get("steps", [])
                            done = sum(1 for x in steps if x.get("status") == "completed")
                            pct = max(pct, min(9, 2 + 2 * done))
                            for x in steps:
                                if x.get("status") == "in_progress":
                                    step = x.get("name", step)
                progress.set(render(f"Building {kind_label(job.build_type)} on GitHub", pct, started, step, log_tail))
            errors = 0
        except BuildError as exc:  # a short GitHub/network hiccup must not kill a long build
            errors += 1
            log.warning("poll error %d: %s", errors, exc)
            if errors > 20:
                raise
        job.cancel.wait(6)


def run_job(job):
    chat_id = job.chat_id
    progress = job.progress or Progress(chat_id, job.id)
    t0 = time.time()
    if job.cancel.is_set():
        progress.final("Cancelled before it started.")
        return
    try:
        stem = safe_name(Path(job.name).stem or "project")
        run_url, tag, conclusion = build_on_github(job, progress, normalize_share_url(job.url), stem)

        apks, log_asset, report_asset, info_asset, map_asset = [], None, None, None, None
        rel = gh("GET", f"/repos/{GH_REPO}/releases/tags/{tag}")
        if rel.status_code == 200:
            for asset in rel.json().get("assets", []):
                if asset["name"].endswith((".apk", ".aab")):
                    apks.append(asset)
                elif asset["name"] == "build-log.txt":
                    log_asset = asset
                elif asset["name"] == "build-report.json":
                    report_asset = asset
                elif asset["name"] == "project-info.json":
                    info_asset = asset
                elif asset["name"] == "project-map.txt":
                    map_asset = asset

        log_text = fetch_asset(log_asset) if log_asset else ""
        report = fetch_asset(report_asset, as_json=True) if report_asset else None
        info = fetch_asset(info_asset, as_json=True) if info_asset else None
        map_url = map_asset["browser_download_url"] if map_asset else None
        kind = job.build_type
        if info:
            remember_project(chat_id, stem, kind, info, report)
        fixes = (report or {}).get("fixes") or autofix_lines(log_text or "")
        log_url = log_asset["browser_download_url"] if log_asset else None
        elapsed = time.time() - t0

        if apks:
            progress.final(f"{kind_label(kind)} build successful ({human_time(elapsed)})", 100)
            message = success_message(apks, report, fixes, elapsed, kind, info, map_url)
        else:
            if job.cancel.is_set():
                progress.final("Build cancelled.")
                return
            message = failure_message(report, fixes, log_text, conclusion, log_url, run_url, kind, info)
            progress.final("Build failed.")
        last_result[chat_id] = message
        say(chat_id, message)

    except BuildError as exc:
        progress.final(str(exc))
        if not job.cancel.is_set():
            say(chat_id, f"{exc}")
    except Exception:  # noqa: BLE001
        log.exception("Unexpected build error")
        progress.final("Unexpected error.")
        say(chat_id, "Unexpected error. Check the bot logs.")


def worker_loop():
    global current_job
    while True:
        job = jobs.get()
        with current_lock:
            current_job = job
        try:
            run_job(job)
        except Exception:  # noqa: BLE001
            log.exception("Worker crashed on a job")
        finally:
            with current_lock:
                current_job = None
            with reg_lock:
                registry.pop(job.id, None)
            jobs.task_done()


# --------------------------------------------------------------------------
# Telegram update handling
# --------------------------------------------------------------------------

HELP = (
    "Upload your zipped Android Studio project (Dropbox, Google Drive, GitHub or any public https link) "
    "and send me the link. A plain GitHub repository link also works.\n\n"
    "The ZIP must contain the project root: settings.gradle(.kts) and, ideally, the gradle wrapper.\n"
    "After the link I show three buttons: Debug APK, Release APK or AAB (Android App Bundle for Google Play). "
    "I open the project, map every folder/file/path, "
    "detect the versions it needs (AGP / Gradle / JDK), remember them and build the one you tapped. "
    "If the build fails, it is repaired automatically and retried "
    "(old libraries, JCenter, Windows paths, upper/lowercase includes, wrong JDK/Gradle, missing SDK parts, "
    "memory, network...). You get a live log, a progress bar and a direct download link.\n"
    "Tap the Cancel button under the progress message, or use /cancel.\n\n"
    "Commands: /status  /cancel  /last  /project  /id"
)

URL_RE = re.compile(r"https://[^\s<>\"']+")


def ask_type(chat_id, url, name):
    """A link arrived: let the user choose Debug or Release before anything is built."""
    now = time.time()
    with pending_lock:
        for key in [k for k, v in pending.items() if now - v[3] > PENDING_TTL]:
            pending.pop(key, None)
        while len(pending) >= 50:
            pending.pop(next(iter(pending)), None)
        token = uuid.uuid4().hex[:8]
        pending[token] = (chat_id, url, name, now)
    keyboard = {"inline_keyboard": [
        [{"text": "Debug APK", "callback_data": f"t:debug:{token}"},
         {"text": "Release APK", "callback_data": f"t:release:{token}"}],
        [{"text": "AAB (Play Store)", "callback_data": f"t:aab:{token}"}],
        [{"text": "Cancel", "callback_data": f"x:{token}"}],
    ]}
    try:
        tg("sendMessage", {"chat_id": chat_id, "reply_markup": json.dumps(keyboard),
                           "text": f"Project: {name}\n\nWhat do you want to build?"})
    except TelegramError as exc:
        log.warning("could not send the choice buttons: %s", exc)
        with pending_lock:
            pending.pop(token, None)


def enqueue(chat_id, url, name, build_type="debug"):
    if jobs.qsize() >= MAX_QUEUE:
        say(chat_id, f"Queue is full ({MAX_QUEUE} waiting). Try again later.")
        return
    with reg_lock:
        mine = sum(1 for j in registry.values() if j.chat_id == chat_id and not j.cancel.is_set())
    if mine >= MAX_PER_USER:
        say(chat_id, f"You already have {mine} build(s) running or queued. Wait for them or use /cancel.")
        return
    ahead = jobs.qsize() + (1 if current_job else 0)
    job = Job(chat_id, url, name, build_type)
    job.progress = Progress(chat_id, job.id)
    with reg_lock:
        registry[job.id] = job
    jobs.put(job)
    job.progress.set(render(f"Queued ({kind_label(build_type)})", 0, time.time(), "Starting now." if ahead == 0 else f"{ahead} build(s) ahead of you."))


def cancel_chat(chat_id):
    count = 0
    with reg_lock:
        for j in registry.values():
            if j.chat_id == chat_id and not j.cancel.is_set():
                j.cancel.set()
                count += 1
    return count


def handle_choice(cb, user_id, data):
    """Debug / Release / AAB / Cancel buttons under the 'What do you want to build?' message."""
    parts = data.split(":")
    token = parts[-1]
    with pending_lock:
        item = pending.get(token)
        if item is not None and item[0] != user_id:
            return "Not your build."
        if item is not None:
            pending.pop(token, None)
    msg = cb.get("message") or {}
    target = {"chat_id": (msg.get("chat") or {}).get("id"), "message_id": msg.get("message_id")}

    def edit(text):
        if target["chat_id"] is None or target["message_id"] is None:
            return
        try:
            tg("editMessageText", {**target, "text": text, "reply_markup": json.dumps({"inline_keyboard": []})}, retries=1)
        except TelegramError as exc:
            log.debug("edit choice message: %s", exc)

    if item is None:
        edit("This choice expired. Send the link again.")
        return "Expired. Send the link again."
    _, url, name, _ = item
    if parts[0] == "x":
        edit(f"Cancelled: {name}")
        return "Cancelled."
    kind = parts[1] if len(parts) == 3 and parts[1] in KINDS else "debug"
    edit(f"Project: {name}\nSelected: {kind_label(kind)}")
    enqueue(user_id, url, name, kind)
    return f"{kind_label(kind)} build requested."


def handle_callback(cb):
    user_id = (cb.get("from") or {}).get("id")
    data = cb.get("data") or ""
    answer = "Unknown action."
    if user_id not in ALLOWED_USER_IDS:
        answer = "Not authorized."
    elif data.startswith(("t:", "x:")):
        answer = handle_choice(cb, user_id, data)
    elif data.startswith("c:"):
        with reg_lock:
            job = registry.get(data[2:])
        if job is None:
            answer = "This build already finished."
        elif job.chat_id != user_id:
            answer = "Not your build."
        else:
            job.cancel.set()
            answer = "Cancelling..."
    try:
        tg("answerCallbackQuery", {"callback_query_id": cb.get("id"), "text": answer}, retries=1)
    except TelegramError as exc:
        log.debug("answerCallbackQuery: %s", exc)


def handle_update(update):
    if isinstance(update.get("callback_query"), dict):
        handle_callback(update["callback_query"])
        return
    message = update.get("message")
    if not isinstance(message, dict):
        return
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    user_id = (message.get("from") or {}).get("id")
    if chat_id is None or user_id is None:
        return
    if time.time() - message.get("date", time.time()) > STALE_SECONDS:
        return  # old backlog (e.g. sent while the bot was down)

    text = (message.get("text") or "").strip()
    command = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""

    if command == "/id":
        say(chat_id, f"Your Telegram ID: {user_id}")
        return
    if user_id not in ALLOWED_USER_IDS:
        say(
            chat_id,
            f"Not authorized. Your Telegram ID is {user_id}. "
            "The owner must add it to the ALLOWED_USER_IDS environment variable.",
        )
        return
    if chat.get("type") != "private":
        say(chat_id, "Please use this bot in a private chat.")
        return

    if command in ("/start", "/help"):
        say(chat_id, HELP)
    elif command == "/status":
        with current_lock:
            running = current_job
        state = "idle" if not running else f"building (started {int(time.time() - running.created)}s ago)"
        say(chat_id, f"Status: {state}. Waiting in queue: {jobs.qsize()}. Uptime: {human_time(time.time() - START_TIME)}.")
    elif command == "/cancel":
        count = cancel_chat(chat_id)
        say(chat_id, "Cancelling your build..." if count else "You have no running or queued build.")
    elif command == "/project":
        mine = project_memory.get(str(chat_id)) or {}
        if not mine:
            say(chat_id, "I have not remembered any project yet. Send a link and build one first.")
        else:
            blocks = []
            for pname, e in list(mine.items())[-5:]:
                blocks.append(f"{pname} ({(e.get('build_type') or '').upper()})\n" + project_summary(e, e))
            say(chat_id, "\n\n".join(blocks))
    elif command == "/last":
        say(chat_id, last_result.get(chat_id) or "No finished build yet.")
    elif message.get("document"):
        say(chat_id, "I cannot take files directly. Upload the ZIP to Dropbox / Google Drive and send me the share link.")
    elif URL_RE.search(text):
        url = URL_RE.search(text).group(0).rstrip(".,;)")
        ask_type(chat_id, url, project_name(url))
    else:
        say(chat_id, HELP)


def poll_loop():
    try:
        tg("deleteWebhook", {"drop_pending_updates": "false"})
    except TelegramError as exc:
        log.warning("deleteWebhook: %s", exc)

    offset = None
    delay = 1
    while True:
        try:
            data = {"timeout": 50, "allowed_updates": json.dumps(["message", "callback_query"])}
            if offset is not None:
                data["offset"] = offset
            for update in tg("getUpdates", data, timeout=70, retries=1):
                offset = update["update_id"] + 1
                try:
                    handle_update(update)
                except Exception:  # noqa: BLE001
                    log.exception("update handler failed")
            delay = 1
        except TelegramError as exc:
            conflict = "409" in str(exc)
            log.warning("polling: %s%s", exc, " (another instance is running?)" if conflict else "")
            time.sleep(5 if conflict else delay)
            delay = min(delay * 2, 30)


class Health(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = json.dumps(
            {"status": "ok", "uptime": int(time.time() - START_TIME), "queue": jobs.qsize(), "building": bool(current_job)}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


def _shutdown(signum, _frame):
    log.info("signal %s received, shutting down", signum)
    os._exit(0)


def main():
    if not BOT_TOKEN:
        raise SystemExit("Missing environment variable: BOT_TOKEN")
    signal.signal(signal.SIGTERM, _shutdown)

    me = tg("getMe")
    log.info("Telegram bot @%s ready", me.get("username"))
    if not ALLOWED_USER_IDS:
        log.warning("ALLOWED_USER_IDS is empty: nobody can build. Send /id to the bot and set the variable.")
    if not GH_TOKEN:
        log.error("GITHUB_TOKEN is not set: builds will fail until it is added.")
    else:
        try:
            r = gh("GET", f"/repos/{GH_REPO}/actions/workflows/{GH_WORKFLOW}")
            if r.status_code == 200:
                log.info("GitHub OK: %s / %s", GH_REPO, GH_WORKFLOW)
            else:
                log.error("GitHub check failed (HTTP %s): is .github/workflows/%s in %s and is the token valid?",
                          r.status_code, GH_WORKFLOW, GH_REPO)
        except BuildError as exc:
            log.error("GitHub check failed: %s", exc)

    threading.Thread(target=worker_loop, daemon=True, name="worker").start()
    poller = threading.Thread(target=poll_loop, daemon=True, name="poller")
    poller.start()
    if ENABLE_HEALTH:
        log.info("Health server on port %s", PORT)
        ThreadingHTTPServer(("0.0.0.0", PORT), Health).serve_forever()
    else:
        poller.join()


if __name__ == "__main__":
    main()
