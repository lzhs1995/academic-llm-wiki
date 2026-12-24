#!/usr/bin/env python3
"""官方页面变化监测和任务收尾队列；只收集证据，不运行 LLM 或提升研究决策。

  python3 tools/research-watch.py discover-projects     # 只读列出待认领项目
  python3 tools/research-watch.py register-project --spec /absolute/project.json  # 默认预演
  python3 tools/research-watch.py watch                 # 联网预演，不写库
  python3 tools/research-watch.py watch --write --due   # 依配置时段检查官源，同时核对本地项目
  python3 tools/research-watch.py enqueue --project NAME --source SOURCE \
      --evidence /absolute/report.md --status candidate --write
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import email.parser
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import tempfile
import time
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

VAULT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = VAULT / "config/research-watch.json"
TAIPEI = ZoneInfo("Asia/Taipei")
# 配置可以收窄这些范围，不能添加任意外站。只接受 HTTPS 443。
OFFICIAL_SCOPES = {
    "charls.pku.edu.cn": "/",
    "isss.pku.edu.cn": "/cfps/",
    "www.isss.pku.edu.cn": "/cfps/",
}
CURL = "/usr/bin/curl"


class WatchError(RuntimeError):
    pass


class PolicyError(WatchError):
    pass


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encoded(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def canonical_url(url: str) -> str:
    if not isinstance(url, str) or len(url) > 4096 or re.search(r"[\x00-\x20\x7f\\]", url):
        raise PolicyError("URL 含空白、控制符、反斜杠或过长")
    try:
        parts = urlsplit(url)
        if (parts.scheme != "https" or parts.username is not None or parts.password is not None
                or parts.port not in (None, 443) or not parts.hostname):
            raise PolicyError("仅允许无凭据的 HTTPS 443 URL")
    except ValueError as exc:
        raise PolicyError("URL 无法解析") from exc
    path = parts.path or "/"
    decoded = path
    for _ in range(4):
        updated = unquote(decoded)
        if updated == decoded:
            break
        decoded = updated
    if ("%" in decoded or "\\" in decoded or re.search(r"[\x00-\x1f\x7f]", decoded)
            or any(p in (".", "..") for p in decoded.split("/"))):
        raise PolicyError("URL 路径包含不明确的转义或目录穿越")
    return urlunsplit(("https", parts.hostname.lower(), path, parts.query, ""))


def within(url: str, prefix: str) -> bool:
    value, scope = urlsplit(url), urlsplit(prefix)
    path, boundary = unquote(value.path), unquote(scope.path).rstrip("/")
    return value.hostname == scope.hostname and (not boundary or path == boundary or path.startswith(boundary + "/"))


def allowed_url(url: str, allowlist: list[str]) -> str:
    url = canonical_url(url)
    parts = urlsplit(url)
    root = OFFICIAL_SCOPES.get(parts.hostname)
    if root is None or not within(url, f"https://{parts.hostname}{root}"):
        raise PolicyError("URL 超出内置官源范围")
    if not any(within(url, prefix) for prefix in allowlist):
        raise PolicyError("URL 超出配置 allowlist")
    return url


def load_config(path: Path) -> dict:
    if path.stat().st_size > 65536:
        raise WatchError("配置超过 64 KiB")
    cfg = json.loads(path.read_text(encoding="utf-8"))
    if cfg.get("version") != 1 or cfg.get("timezone") != "Asia/Taipei":
        raise WatchError("配置必须为 version=1 / Asia/Taipei")
    sched = cfg.get("schedule")
    valid_daily = (
        isinstance(sched, dict)
        and sched.get("cadence") == "daily"
        and set(sched) == {"cadence", "hour", "minute"}
        and type(sched.get("hour")) is int and 0 <= sched["hour"] <= 23
        and type(sched.get("minute")) is int and 0 <= sched["minute"] <= 59
    )
    valid_weekly = sched == {"weekday": 0, "hour": 8, "minute": 30}
    if not (valid_daily or valid_weekly):
        raise WatchError("schedule 仅允许每日定时 {'cadence':'daily','hour':H,'minute':M} 或每周一 08:30 Asia/Taipei")
    for key, lo, hi in [("timeout_seconds", 1, 30), ("max_bytes", 1, 5242880),
                        ("retries", 0, 2), ("max_redirects", 0, 5)]:
        if type(cfg.get(key)) is not int or not lo <= cfg[key] <= hi:
            raise WatchError(f"{key} 必须是 {lo}..{hi} 的整数")
    scopes = cfg.get("allowlist")
    if not isinstance(scopes, list) or not scopes or len(scopes) > 10:
        raise WatchError("allowlist 必须是非空且不超过 10 项的列表")
    cfg["allowlist"] = [canonical_url(value) for value in scopes]
    for scope in cfg["allowlist"]:
        allowed_url(scope, cfg["allowlist"])
        if urlsplit(scope).query:
            raise WatchError("allowlist 范围不能带查询参数")
    sources = cfg.get("sources")
    if not isinstance(sources, list) or not 1 <= len(sources) <= 20:
        raise WatchError("sources 必须包含 1..20 个来源")
    ids, urls = set(), set()
    for source in sources:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", source.get("id", "")):
            raise WatchError("来源 id 格式错误")
        if not isinstance(source.get("project"), str) or not source["project"].strip():
            raise WatchError("来源必须指定 project")
        source["url"] = allowed_url(source["url"], cfg["allowlist"])
        if source["id"] in ids or source["url"] in urls:
            raise WatchError("重复来源 id 或 URL")
        ids.add(source["id"])
        urls.add(source["url"])
    return cfg


def curl_once(url: str, timeout: float, max_bytes: int) -> tuple[int, dict, bytes]:
    """不自动跳转；管道读取有大小上限，进程有总时限，stderr 上限 8 KiB。"""
    with tempfile.TemporaryDirectory(prefix="research-watch-http-") as tmp:
        headers_path = Path(tmp) / "headers"
        command = [CURL, "--disable", "--silent", "--show-error", "--proto", "=https",
                   "--max-time", str(timeout), "--connect-timeout", str(min(10, timeout)),
                   "--max-filesize", str(max_bytes), "--max-redirs", "0",
                   "--header", "Accept-Encoding: identity", "--user-agent", "research-vault-watch/1.0",
                   "--dump-header", str(headers_path), "--url", url]
        deadline = time.monotonic() + timeout
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            chunks = {"body": bytearray(), "stderr": bytearray()}
            try:
                with selectors.DefaultSelector() as selected:
                    selected.register(proc.stdout, selectors.EVENT_READ, "body")
                    selected.register(proc.stderr, selectors.EVENT_READ, "stderr")
                    while selected.get_map():
                        left = deadline - time.monotonic()
                        if left <= 0:
                            raise WatchError("HTTP 请求超过总时限")
                        for key, _ in selected.select(min(left, 0.2)):
                            data = os.read(key.fileobj.fileno(), 65536)
                            if not data:
                                selected.unregister(key.fileobj)
                                continue
                            chunks[key.data].extend(data)
                            limit = max_bytes if key.data == "body" else 8192
                            if len(chunks[key.data]) > limit:
                                raise WatchError(f"HTTP {key.data} 超过大小上限")
                        if headers_path.exists() and headers_path.stat().st_size > 65536:
                            raise WatchError("HTTP headers 超过 64 KiB")
                proc.wait(timeout=max(0.01, deadline - time.monotonic()))
                if proc.returncode:
                    message = chunks["stderr"].decode("utf-8", errors="replace").strip()[:500]
                    raise WatchError(f"curl exit {proc.returncode}: {message}")
            except BaseException:
                proc.kill()
                proc.wait()
                raise
        header_bytes = headers_path.read_bytes()
        if len(header_bytes) > 65536:
            raise WatchError("HTTP headers 超过 64 KiB")
        # 忽略代理 CONNECT/100 Continue，仅取最后一个 HTTP 头区。
        blocks = [b for b in re.split(rb"\r?\n\r?\n", header_bytes) if b.startswith(b"HTTP/")]
        if not blocks:
            raise WatchError("缺少 HTTP 响应头")
        head = blocks[-1].decode("iso-8859-1")
        first, _, rest = head.partition("\n")
        match = re.match(r"HTTP/\S+\s+(\d{3})", first)
        if not match:
            raise WatchError("HTTP 状态无法解析")
        parsed = email.parser.Parser().parsestr(rest)
        headers = {key.lower(): value for key, value in parsed.items()}
        if len(parsed.get_all("Location", [])) > 1:
            raise PolicyError("多个 Location，拒绝不明确跳转")
        return int(match[1]), headers, bytes(chunks["body"])


def fetch_once(url: str, cfg: dict) -> dict:
    url = allowed_url(url, cfg["allowlist"])
    chain, seen = [], set()
    deadline = time.monotonic() + cfg["timeout_seconds"]
    for _ in range(cfg["max_redirects"] + 1):
        if url in seen:
            raise PolicyError("HTTP 跳转循环")
        seen.add(url)
        left = deadline - time.monotonic()
        if left <= 0:
            raise WatchError("HTTP 跳转链超过总时限")
        status, headers, body = curl_once(url, left, cfg["max_bytes"])
        chain.append({"url": url, "http_status": status})
        if status in (301, 302, 303, 307, 308):
            if not headers.get("location"):
                raise WatchError("HTTP 跳转缺少 Location")
            # 跳转目标必须先验证，绝不先访问再判断。
            url = allowed_url(urljoin(url, headers["location"]), cfg["allowlist"])
            continue
        if status != 200:
            raise WatchError(f"HTTP {status}，未完成内容检查")
        if not body:
            raise WatchError("HTTP 200 但响应为空")
        if headers.get("content-encoding", "identity").lower() not in ("", "identity"):
            raise WatchError("服务端忽略 identity 编码，拒绝压缩响应")
        return {"body": body, "final_url": url, "content_type": headers.get("content-type", ""),
                "redirect_chain": chain, "http_status": status}
    raise PolicyError("HTTP 跳转次数超过上限")


def fetch(url: str, cfg: dict) -> tuple[dict | None, list[str]]:
    errors = []
    for _ in range(cfg["retries"] + 1):
        try:
            return fetch_once(url, cfg), errors
        except PolicyError as exc:
            errors.append(str(exc)[:500])
            break
        except (WatchError, OSError, subprocess.SubprocessError) as exc:
            errors.append(str(exc)[:500])
    return None, errors


def due_week(now: dt.datetime) -> str:
    if now.tzinfo is None:
        raise WatchError("时间必须带时区")
    local = now.astimezone(TAIPEI)
    monday = local.date() - dt.timedelta(days=local.weekday())
    scheduled = dt.datetime.combine(monday, dt.time(8, 30), TAIPEI)
    if local < scheduled:
        monday -= dt.timedelta(days=7)
    return monday.isoformat()


def due_day(now: dt.datetime, hour: int = 10, minute: int = 0) -> str:
    if now.tzinfo is None:
        raise WatchError("时间必须带时区")
    local = now.astimezone(TAIPEI)
    day = local.date()
    scheduled = dt.datetime.combine(day, dt.time(hour, minute), TAIPEI)
    if local < scheduled:
        day -= dt.timedelta(days=1)
    return day.isoformat()


def due_slot(now: dt.datetime, schedule: dict | None) -> str:
    if isinstance(schedule, dict) and schedule.get("cadence") == "daily":
        return f"day:{due_day(now, schedule['hour'], schedule['minute'])}"
    return f"week:{due_week(now)}"


def checked_path(path: Path, root: Path) -> Path:
    if (path.is_symlink() or '..' in path.parts or not path.resolve().is_relative_to(root.resolve())
            or any(p.is_symlink() for p in path.parents if p.is_relative_to(root))):
        raise WatchError(f"拒绝软链或队列外写入：{path}")
    return path


def file_sha(path: Path, root: Path) -> str | None:
    checked_path(path, root)
    return sha(path.read_bytes()) if path.exists() else None


def atomic_write(path: Path, data: bytes, root: Path, expected: str | None) -> None:
    if file_sha(path, root) != expected:
        raise WatchError(f"目标已被并发修改：{path}")
    if expected == sha(data):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".watch-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if file_sha(path, root) != expected:
            raise WatchError(f"目标已被并发修改：{path}")
        if expected is None:
            os.link(temporary, path)
        else:
            os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextlib.contextmanager
def inbox_lock(root: Path, write: bool, *, wait=0):
    lock = root / "watch.lock"
    if not write and not lock.exists():
        yield
        return
    checked_path(lock, root)
    if write:
        root.mkdir(parents=True, exist_ok=True)
    with lock.open("a+b" if write else "rb") as stream:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as exc:
                if time.monotonic() >= deadline:
                    raise WatchError("另一监测或收尾入队正在运行") from exc
                time.sleep(0.02)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def queue_item(root: Path, record: dict, identity: dict, write: bool) -> tuple[str, bool]:
    item_id = sha(encoded(identity))
    path = root / "items" / f"{item_id}.json"
    current = file_sha(path, root)
    if current is not None:
        existing = json.loads(path.read_text(encoding="utf-8"))
        if existing.get("identity") != identity or existing.get("id") != item_id:
            raise WatchError(f"队列项目内容与身份不匹配：{path}")
        return str(path), False
    if write:
        atomic_write(path, encoded({**record, "id": item_id, "identity": identity}), root, None)
    return str(path), True


def watch(cfg: dict, root: Path, *, write: bool, due: bool, now: dt.datetime | None = None) -> dict:
    now = (now or dt.datetime.now(TAIPEI)).astimezone(TAIPEI)
    sched = cfg.get("schedule", {})
    is_daily = isinstance(sched, dict) and sched.get("cadence") == "daily"
    stamp, week = now.isoformat(), due_week(now)
    slot = due_slot(now, sched)
    day = due_day(now, sched.get("hour", 10), sched.get("minute", 0)) if is_daily else None
    with inbox_lock(root, write):
        state_path = root / "watch-state.json"
        expected = file_sha(state_path, root)
        state = json.loads(state_path.read_text()) if expected else {"version": 1, "sources": {}}
        if state.get("version") != 1 or not isinstance(state.get("sources"), dict):
            raise WatchError("无法识别监测状态")
        source_keys = [sha(source["url"].encode()) for source in cfg["sources"]]
        def _src_done(entry: dict) -> bool:
            return entry.get("last_slot") == slot or (not is_daily and entry.get("last_week") == week)
        state_done = state.get("last_slot") == slot or (not is_daily and state.get("last_week") == week)
        already = state_done and all(_src_done(state["sources"].get(key, {})) for key in source_keys)
        run = {"version": 1, "kind": "official_watch", "observed_at": stamp, "timezone": "Asia/Taipei",
               "due_week": week, "due_slot": slot, "write": write, "due": due, "sources": []}
        if is_daily:
            run["due_day"] = day
        if due and already:
            return {**run, "schedule": "already_checked", "result": "skipped"}
        for source, key in zip(cfg["sources"], source_keys):
            url = source["url"]
            result, errors = fetch(url, cfg)
            item = {"source_id": source["id"], "url": url, "checked_at": stamp,
                    "attempts": len(errors) + int(result is not None), "attempt_errors": errors}
            if result is None:
                item.update(status="error", event="unavailable", error=errors[-1] if errors else "抓取失败")
                run["sources"].append(item)
                continue
            body = result["body"]
            result = {key: value for key, value in result.items() if key != "body"}
            content_hash = sha(body)
            old = state["sources"].get(key, {})
            seen = set(old.get("seen_sha256", []))
            event = "snapshot" if not old else ("unchanged" if old["sha256"] == content_hash
                                                 else "known_content" if content_hash in seen else "changed")
            snapshot = root / "snapshots" / key / f"{content_hash}.bin"
            if write:
                existing = file_sha(snapshot, root)
                if existing is not None and existing != content_hash:
                    raise WatchError(f"内容寻址快照被修改：{snapshot}")
                atomic_write(snapshot, body, root, existing)
            item.update(result, status="nochange" if event == "unchanged" else "success", event=event,
                        sha256=content_hash, bytes=len(body), snapshot=str(snapshot), queued=False)
            if event == "changed":
                record = {"kind": "official_page_change", "status": "candidate", "project": source["project"],
                          "source": url, "evidence": [{"path": str(snapshot), "sha256": content_hash}],
                          "previous_sha256": old["sha256"], "observed_at": stamp, "final_url": result["final_url"],
                          "research_decision": "not_evaluated",
                          "note": "检测到官方页面字节变化；尚未核实新发布、内容意义或研究可行性。"}
                path, created = queue_item(root, record, {"kind": "official_page_change", "url": url,
                                                         "sha256": content_hash}, write)
                item.update(queue_item=path, queued=created)
            seen.add(content_hash)
            state["sources"][key] = {"source_id": source["id"], "url": url, "sha256": content_hash,
                                      "seen_sha256": sorted(seen), "last_success": stamp, "last_week": week,
                                      "last_slot": slot, "snapshot": str(snapshot), "final_url": result["final_url"]}
            run["sources"].append(item)
        failed = any(item["status"] == "error" for item in run["sources"])
        run["result"] = "error" if failed else "success"
        if not failed:
            state["last_week"] = week
            state["last_slot"] = slot
        state["last_attempt"] = stamp
        if write:
            run_id = now.strftime("%Y%m%dT%H%M%S%f%z") + "-" + sha(encoded(run))[:12]
            log_path = root / "runs" / f"{run_id}.json"
            run["log"] = str(log_path)
            atomic_write(log_path, encoded(run), root, None)
            atomic_write(state_path, encoded(state), root, expected)
        return run


# Only an explicit controller registration may expand the monitored set.
QUESTIONS = ('能用', '还缺', '接下来', '待决定')
PROJECT_KEY = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}')
DISCOVERY_LIMIT = 20000
ITEM_LIMIT = 4096
MILESTONES = ('HANDOFF', 'LESSONS_LEARNED', 'THREE_WAY_CONSENSUS')
EXCLUDED = re.compile(r'(?i)^(?:[._]|(?:[0-9]+[_-])?(?:archive[ds]?|raw|data(?:sets?)?|microdata|private|backup|node_modules|vendor|venv|tmp|cache|outputs?)(?:[-_. ]|$))|归档|冷库|微观数据|原始数据|备份')
MICRO = re.compile(r'(?i)(?:^|[./_-])(?:dta|sav|zsav|sas7bdat|rds|rdata|parquet|feather|dat|xlsx?|sqlite|db|zip|gz|microdata|individuals?|row_id|crosswalk|private|respondents?)(?:$|[./_-])')


def mac_local(path):
    # macOS tempfile uses /var/folders, a platform alias for /private/var/folders.
    # Map only the OS prefix, leaving every lower path element for validation.
    if (sys.platform == 'darwin' and path.is_relative_to('/var/folders')
            and Path('/var').resolve() == Path('/private/var')):
        return Path('/private') / path.relative_to('/')
    return path


def safe_local(value, *, directory=False, limit=4_000_000):
    path = mac_local(Path(value))
    if (not path.is_absolute() or '..' in path.parts or path.resolve() != path
            or any(p.is_symlink() for p in (path, *path.parents))):
        raise WatchError('需要无软链及穿越的绝对路径')
    if directory:
        if not path.is_dir():
            raise WatchError('项目目录不可用')
    elif not path.is_file() or path.stat().st_size > limit:
        raise WatchError('需要可读且大小受限的文件')
    return path


def read_limited(path, limit=4_000_000):
    path = safe_local(path, limit=limit)
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise WatchError('文件超出读取预算')
    return data


# Discovery is metadata-only. Body checks run on explicitly submitted evidence.
MILESTONE = re.compile(r'^(?:20\d{2}[-_]?\d{2}[-_]?\d{2}[-_])?'
                       r'(?:HANDOFF|LESSONS_LEARNED|THREE_WAY_CONSENSUS)(?:$|[-_. ])', re.I)
SENSITIVE = re.compile(r'(?i)(?:secret|token|credential|password|passwd|id_rsa|id_ed25519|'
                       r'api[-_]?key|private[-_]?key|\.env|\.(?:bak|lock|pem|key|p12|log)(?:$|[._-])|'
                       r'(?:^|[-_.])(?:pid|person_id|participant_id|respondent_id)(?:$|[-_.])|身份证号)')
RESTRICTED_TEXT = re.compile(r'(?im)-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|'
                             r'(?:^|[{,|\t])\s*[\x27"]?(?:pid|person_id|respondent_id|row_id|'
                             r'participant_id|身份证号)[\x27"]?\s*[:,|\t]|'
                             r'(?:^|[{,|\t])\s*"?(?:api[_-]?key|password|access_token|client_secret)"?\s*[:=]')


def restricted_name(name):
    return bool(MICRO.search(name) or SENSITIVE.search(name))


def check_summary(raw):
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeError as exc:
        raise WatchError('证据需为 UTF-8 汇总材料') from exc
    if not text.strip() or '\0' in text or RESTRICTED_TEXT.search(text):
        raise WatchError('拒绝空文件、个案字段或敏感材料')
    if text.lstrip().startswith(('{', '[')):
        try:
            normalized = json.dumps(json.loads(text), ensure_ascii=False)
        except ValueError:
            pass  # Markdown with an opening bracket is not necessarily JSON.
        else:
            if RESTRICTED_TEXT.search(normalized):
                raise WatchError('汇总内容含受限字段')
    return text


def discovery_policy(vault):
    path = vault / 'config/research-discovery.json'
    if not path.exists() and not path.is_symlink():
        return {}
    doc = json.loads(read_limited(path, 32768))
    if not isinstance(doc, dict):
        raise WatchError('科研目录清单无效')
    normal, shared = doc.get('parents', []), doc.get('shared_parents', [])
    if not isinstance(normal, list) or not isinstance(shared, list) or not 1 <= len(normal + shared) <= 16:
        raise WatchError('科研目录清单无效')
    limits = doc.get('parent_limits', {})
    default = doc.get('per_parent_limit', DISCOVERY_LIMIT)
    if (not isinstance(limits, dict) or any(k not in normal + shared for k in limits)
            or any(type(n) is not int or not 1 <= n <= DISCOVERY_LIMIT for n in [default, *limits.values()])):
        raise WatchError('目录扫描限额不合规')
    result = {}
    for value in normal + shared:
        p = Path(value)
        if (not p.is_absolute() or '..' in p.parts or str(p) != value or p.resolve() != p
                or len(p.parts) < 3 or p == Path.home() or p == vault
                or p.is_relative_to(vault) or any(p != q and (q in p.parents or p in q.parents) for q in result)):
            raise WatchError('科研父目录不合规')
        result[p] = dict(mode='shared' if value in shared else 'standard', limit=limits.get(value, default))
    return result


def policy(vault):
    return tuple(discovery_policy(vault))


def registration_file(vault):
    return vault / 'config/research-progress.json'


def project_aliases(config):
    aliases = {}
    for name, cfg in config.items():
        for token in (name, cfg['id']):
            if aliases.setdefault(token, name) != name:
                raise WatchError('登记键与项目 id 冲突')
    return aliases


def exclusive_roots(parents, projects):
    return {Path(root) for cfg in projects.values() if cfg.get('scope', 'exclusive') == 'exclusive'
            for root in cfg.get('roots', []) if Path(root).parent in parents}


# Compatibility for local callers. Watching a file never grants its parent.
registered_roots = exclusive_roots


def pattern_prefix(value, roots):
    path = Path(value)
    # One trailing wildcard, fixed folder and project-specific literal prefix.
    if (not path.is_absolute() or str(path) != value or path.parent not in roots
            or '..' in path.parts or restricted_name(path.name)
            or not re.fullmatch(r'(?i)(?:HANDOFF|LESSONS_LEARNED|THREE_WAY_CONSENSUS)'
                                r'[-_][\w][\w.-]{0,90}\*\.md', path.name)):
        raise WatchError('仅允许根目录内有项目限定前缀的交接文件模式')
    return path.parent, path.name[:-4].casefold()


def covered_sources(parents, projects):
    exact, patterns = set(), set()
    for cfg in projects.values():
        for value in cfg.get('watch', []):
            path = Path(value)
            if any(p in path.parents for p in parents):
                exact.add(path)
        roots = {Path(v) for v in cfg.get('roots', [])}
        for value in cfg.get('watch_patterns', []):
            folder, prefix = pattern_prefix(value, roots)
            if folder in parents or folder.parent in parents:
                patterns.add((folder, prefix))
    return exact, patterns


def matches_pattern(path, patterns):
    return path.suffix.lower() == '.md' and any(
        path.parent == folder and path.name.casefold().startswith(prefix) for folder, prefix in patterns)


def claim_conflict(parents, cfg, projects):
    def intersects(a, b):
        return a == b or a in b.parents or b in a.parents

    new = {'new': cfg}
    new_files, new_patterns = covered_sources(parents, new)
    old_files, old_patterns = covered_sources(parents, projects)
    for exclusive, other_files, other_patterns, other in (
            (exclusive_roots(parents, new), old_files, old_patterns, projects),
            (exclusive_roots(parents, projects), new_files, new_patterns, new)):
        for root in exclusive:
            if (any(root in f.parents for f in other_files)
                    or any(intersects(root, folder) for folder, _ in other_patterns)
                    or any(root == Path(value) for item in other.values() for value in item.get('roots', []))):
                return True
    return (bool(new_files & old_files) or any(matches_pattern(p, old_patterns) for p in new_files)
            or any(matches_pattern(p, new_patterns) for p in old_files)
            or any(a == b and (x.startswith(y) or y.startswith(x))
                   for a, x in new_patterns for b, y in old_patterns))


def check_text(value, size):
    if (not isinstance(value, str) or not value.strip() or len(value) > size
            or re.search(r'[\x00-\x1f<>|\[\]{}\x7f\u2028\u2029]', value)):
        raise WatchError('项目字段必须是单行纯文本')
    return value.strip()


def load_spec(vault, spec):
    if not isinstance(spec, dict):
        raise WatchError('登记规格须为 JSON 对象')
    key, pid = spec['key'], spec['id']
    if any(not PROJECT_KEY.fullmatch(s) or s == 'all' for s in (key, pid)):
        raise WatchError('项目键或 id 不合法')
    owner = check_text(spec.get('maintenance_owner') or 'unknown', 128)
    title = check_text(spec['title'], 100)
    if set(spec['answers']) != set(QUESTIONS):
        raise WatchError('需要四问及答案')
    answers = {k: check_text(spec['answers'][k], 512) for k in QUESTIONS}
    checked = dt.datetime.fromisoformat(spec['checked_at'])
    as_of = dt.date.fromisoformat(spec['source_as_of'])
    if checked.tzinfo is None or as_of > checked.date():
        raise WatchError('核查时间需含时区且不早于依据日期')
    parents = discovery_policy(vault)
    scope = spec.get('scope', 'exclusive')
    if scope not in ('exclusive', 'shared'):
        raise WatchError('无效登记范围')
    if not isinstance(spec['roots'], list) or not 1 <= len(spec['roots']) <= 8:
        raise WatchError('需要项目根目录')
    roots = sorted(set(safe_local(x, directory=True) for x in spec['roots']))
    for root in roots:
        if (root.is_relative_to(vault) or EXCLUDED.search(root.name) or restricted_name(root.name)
                or not (root.parent in parents or (scope == 'shared' and root in parents))
                or (scope == 'exclusive' and parents[root.parent]['mode'] == 'shared')
                or any(other in root.parents for other in roots)):
            raise WatchError('项目根超出允许范围或需要共享登记')
    patterns = spec.get('watch_patterns', [])
    if (not isinstance(patterns, list) or len(patterns) > 8 or (patterns and scope != 'shared')
            or not all(isinstance(x, str) for x in patterns)):
        raise WatchError('仅共享登记可指定有限个交接文件模式')
    patterns = sorted(set(patterns))
    for value in patterns:
        pattern_prefix(value, roots)
    evidence = spec['evidence']
    if (not isinstance(evidence, list) or not 1 <= len(evidence) <= 20
            or not all(isinstance(name, str) for name in evidence)):
        raise WatchError('需要 1 至 20 份汇总回执')
    receipt = spec.get('controller_receipt')
    files = {}
    signed = False
    for name in sorted(set(evidence)):
        p = Path(name)
        if (p.is_relative_to(vault) or not any(p.is_relative_to(base) for base in roots) or str(p) != name
                or any(restricted_name(part) for part in p.parts) or EXCLUDED.search(p.name)
                or re.search(r'[*?\[\]\n\r]', name) or MICRO.search(str(p.relative_to(next(r for r in roots if p.is_relative_to(r)))))
                or p.suffix.lower() not in ('.md', '.json', '.txt')
                or any(EXCLUDED.search(part) for part in p.relative_to(next(r for r in roots if p.is_relative_to(r))).parts[:-1])):
            raise WatchError('仅接受项目根内的非个案说明、汇总和回执')
        safe_local(p)
        if p.stat().st_nlink != 1:
            raise WatchError('拒绝硬链接')
        raw = read_limited(p)
        if p.stat().st_nlink != 1:
            raise WatchError('拒绝硬链接')
        text = check_summary(raw)
        if p.suffix.lower() == '.json':
            document = json.loads(text)
            if not isinstance(document, dict):
                raise WatchError('JSON 仅接受单份汇总对象')
            # Parse keys as well, since JSON escaping can obscure a column name.
            if re.search(r'(?i)"(?:pid|person_id|respondent_id|row_id|participant_id|身份证号)"\s*:',
                         json.dumps(document, ensure_ascii=False)):
                raise WatchError('拒绝个案字段')
        files[name] = sha(raw)
        if name == receipt and p.suffix.lower() == '.json':
            rec = document
            signed = (isinstance(rec, dict) and owner != 'unknown' and rec.get('controller') == owner
                      and rec.get('project_id') == pid and rec.get('root') in list(map(str, roots))
                      and p.is_relative_to(Path(rec['root'])) and isinstance(rec.get('task'), str)
                      and rec['task'].strip()
                      and (len(roots) == 1 or (isinstance(rec.get('roots'), list)
                           and sorted(rec['roots']) == list(map(str, roots))))
                      and rec.get('formal_delivery') is True
                      and rec.get('scope', 'exclusive') == scope)
            if scope == 'shared':
                signed = (signed and isinstance(rec.get('evidence'), list)
                          and all(isinstance(v, str) for v in rec['evidence'])
                          and set(rec['evidence']) | {receipt} == set(evidence)
                          and isinstance(rec.get('watch_patterns', []), list)
                          and sorted(rec.get('watch_patterns', [])) == patterns
                          and ('roots' not in rec or sorted(rec['roots']) == list(map(str, roots))))
    if not all(any(Path(f).is_relative_to(r) for f in files if scope != 'shared' or f != receipt) for r in roots):
        raise WatchError('每个根均须有证据')
    cfg = dict(id=pid, title=title, roots=list(map(str, roots)), watch=list(files))
    if scope == 'shared':
        cfg.update(scope=scope, maintenance_owner=owner, watch_patterns=patterns)
    state = dict(key=key, config=cfg, owner=owner, receipt=receipt, checked=checked.isoformat(),
                 as_of=as_of.isoformat(), answers=answers, fingerprints=files)
    return state, bool(signed)


def project_page(state, write):
    # Use the same source registry as the rest of the vault. Store only the receipt's
    # delivery metadata, never the payload of a study report or a participant table.
    import source_registry as registry
    cfg, key = state['config'], state['key']
    for rel in ('sources/.registry.lock', 'sources/manifest.json', '.source-snapshots'):
        checked_path(VAULT / rel, VAULT)
    selected = dict(project_id=cfg['id'], controller=state['owner'], stage='formal_delivery',
                    files=state['fingerprints'], source_as_of=state['as_of'])
    source = registry.SourceSpec('project-registration/' + key, Path(state['receipt']),
                                 'project_delivery', suffix='.json', content=encoded(selected),
                                 extractor='delivery-metadata/v1', expected_hashes=state['fingerprints'],
                                 dependencies=[Path(p) for p in cfg['watch']])
    result = registry.publish_batch([source], vault=VAULT, write=write)
    source_id = 'src-' + sha(source.logical_id.encode())[:20]
    record, = [r for r in result['manifest']['sources'][source_id]['versions']
               if r['extracted_sha256'] == sha(source.content) and r['extractor'] == source.extractor]
    evidence = dict(source_id=source_id, version=record['version'], path=record['snapshot_path'],
                    locator='document', purpose='first_delivery_metadata')
    header = dict(type='status', title=cfg['title'], project_id=cfg['id'], status='needs_review',
                  maintenance_owner=state['owner'], checked_at=state['checked'], updated=state['checked'][:10],
                  source_as_of=state['as_of'], evidence=[evidence])
    lines = ['---', *(k + ': ' + json.dumps(v, ensure_ascii=False) for k,v in header.items()),
             '---', '# ' + cfg['title'], '']
    lines.extend('- **' + q + '** ' + state['answers'][q] for q in QUESTIONS)
    lines.extend(['', '## 首次交付依据', '', '登记仅确认原主控提交材料，研究采用另核。', ''])
    lines.extend('- ' + json.dumps(name, ensure_ascii=False) for name in cfg['watch'])
    return ('\n'.join(lines) + '\n').encode()


def project_registration(state, confirmed, write):
    """Called under inbox_lock. A prepared journal never grants permission on its own."""
    key, cfg = state['key'], state['config']
    inbox = VAULT / '.vault-meta/research-inbox'
    config = registration_file(VAULT)
    raw = read_limited(config)
    projects = json.loads(raw)
    aliases = project_aliases(projects)
    page = VAULT / 'wiki/status/projects' / (key + '.md')
    journal = inbox / 'registrations' / (key + '.json')
    checked_path(page, VAULT)
    original = file_sha(journal, inbox)
    tx = json.loads(journal.read_bytes()) if original else {}
    fingerprint = sha(encoded(state))
    same = tx.get('digest') == fingerprint
    published = projects.get(key) == cfg
    duplicate = same and published and tx.get('phase') == 'complete' and page.is_file() and not page.is_symlink()
    if confirmed and duplicate:
        return dict(result='duplicate', project=key, write=write)
    claimed = any(x in aliases for x in (key, cfg['id']))
    overlap = claim_conflict(policy(VAULT), cfg, projects)
    collision = claimed or overlap or page.exists() or page.is_symlink() or bool(tx)
    resumed = same and tx.get('phase') == 'prepared'
    recover = resumed and (published or (not claimed and not overlap and sha(raw) == tx.get('before')))
    if (not confirmed or (collision and not recover) or page.is_symlink()
            or (page.exists() and file_sha(page, VAULT) != tx.get('page'))):
        reason = 'owner_unverified' if not confirmed else 'registration_conflict'
        identity = dict(kind='registration_candidate', project=key, digest=fingerprint, reason=reason)
        record = dict(identity, status='candidate', research_decision='not_evaluated')
        location, new = queue_item(inbox, record, identity, write)
        return dict(result='candidate', project=key, reason=reason, status='unregistered_pending',
                    queue_item=location, write=write, created=write and new)
    if not write:
        project_page(state, False)
        return dict(result='preview', project=key, write=False, page=str(page), resume=resumed)
    if not resumed:
        preview = project_page(state, False)
        tx = dict(digest=fingerprint, before=sha(raw), page=sha(preview), phase='prepared')
        atomic_write(journal, encoded(tx), inbox, None)
    data = project_page(state, True)
    if sha(data) != tx['page']:
        raise WatchError('登记期间快照发生变化')
    if not page.exists():
        atomic_write(page, data, VAULT, None)
    if file_sha(page, VAULT) != tx['page']:
        raise WatchError('项目页已有其他修改，保留现场')
    if not published:
        projects[key] = cfg
        updated = (json.dumps(projects, ensure_ascii=False, indent=2) + '\n').encode()
        atomic_write(config, updated, VAULT, tx['before'])
    atomic_write(journal, encoded(dict(tx, phase='complete', navigation='pending')), inbox, sha(encoded(tx)))
    return dict(result='registered', project=key, write=True, page=str(page), resumed=resumed)


def finish_navigation(vault):
    """Must run after refresh() drops watch.lock. Only add missing registration routes."""
    inbox = vault / '.vault-meta/research-inbox'
    folder = inbox / 'registrations'
    if not folder.exists():
        return
    with inbox_lock(inbox, True):
        checked_path(folder, inbox)
        config = json.loads(read_limited(registration_file(vault)))
        index = vault / 'wiki/index.md'
        for path in sorted(folder.glob('*.json')):
            raw = read_limited(path, 16384)
            tx = json.loads(raw)
            if tx.get('phase') != 'complete' or tx.get('navigation') != 'pending':
                continue
            key = path.stem
            if not PROJECT_KEY.fullmatch(key) or key not in config:
                raise WatchError('待更新路由与项目配置冲突')
            nav = read_limited(index)
            target = 'wiki/status/projects/' + key
            text = nav.decode()
            if not re.search(r'(?m)^- \[\[' + re.escape(target) + r'(?:\||\]\])', text):
                marker = '## 项目与研究共识\n'
                if text.count(marker) != 1:
                    raise WatchError('研究项目导航区缺失或重复')
                title = check_text(config[key]['title'], 100)
                link = f'- [[{target}|{title}]] — needs_review\n'
                atomic_write(index, text.replace(marker, marker + '\n' + link).encode(), vault, sha(nav))
            atomic_write(path, encoded(dict(tx, navigation='complete')), inbox, sha(raw))


def register_project(spec, *, write=False):
    state, confirmed = load_spec(VAULT, spec)
    inbox = VAULT / '.vault-meta/research-inbox'
    checked_path(inbox, VAULT)
    with inbox_lock(inbox, write, wait=3 if write else 0):
        if load_spec(VAULT, spec) != (state, confirmed):
            raise WatchError('登记过程中交付材料发生变化')
        result = project_registration(state, confirmed, write)
    if write and result['result'] in ('registered', 'duplicate'):
        outcome = refresh_progress(state['key'])
        result['status'] = 'refresh_failed' if 'error' in outcome else 'refreshed'
        if 'error' in outcome:
            result['error'] = outcome['error']
    return result


def plain_label(text):
    # Neither Markdown links, HTML nor control characters may escape a dashboard line.
    return ''.join(c if c.isalnum() or c in ' .-_' else '·' for c in str(text)[:100]).strip() or '未命名'


def scan_parent(parent, rules, exclusive, covered):
    """Scan in breadth-first order. This budget belongs to just this parent."""
    exact, patterns = covered
    label = plain_label(parent.name)
    stats = dict(parent=str(parent), label=label, mode=rules['mode'], examined=0,
                 limit=rules['limit'], truncated=False, candidates=0, top_level_files=0,
                 errors=[], uncovered_note='')
    problems, groups, pattern_files = set(), {}, []
    layer = [(parent, parent)]
    for depth in range(3):
        children = []
        for folder, root in layer:
            try:
                safe_local(folder, directory=True)
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if stats['examined'] >= stats['limit']:
                            stats['truncated'] = True
                            problems.add('扫描已达上限 ' + label)
                            break
                        stats['examined'] += 1
                        name = entry.name
                        if EXCLUDED.search(name) or restricted_name(name):
                            continue
                        try:
                            if entry.is_symlink():
                                continue
                            path = Path(entry.path)
                            if entry.is_dir(follow_symlinks=False):
                                if depth < 2 and path not in exclusive:
                                    children.append((path, root if depth else path))
                            elif (name.lower().endswith('.md') and MILESTONE.match(name)
                                  and entry.is_file(follow_symlinks=False)
                                  and path not in exact):
                                info = entry.stat(follow_symlinks=False)
                                if info.st_nlink == 1 and 0 < info.st_size <= 4_000_000:
                                    proof = (str(path), info.st_size, info.st_mtime_ns)
                                    if matches_pattern(path, patterns):
                                        pattern_files.append(proof)
                                    else:
                                        groups.setdefault(root, []).append(proof)
                        except OSError:
                            problems.add('文件状态不可读 ' + label)
            except (OSError, WatchError, RuntimeError):
                problems.add(('目录缺失 ' if not os.path.lexists(folder) else '目录不可读 ') + label)
            if stats['truncated']:
                break
        if not children or stats['truncated']:
            break
        layer = sorted(children)
    candidates = []
    for root, files in sorted(groups.items()):
        files.sort()
        top = root == parent
        if top:
            stats['top_level_files'] = len(files)
        candidates.append(dict(root=str(root), title=plain_label(root.name),
                               scope='shared' if top or rules['mode'] == 'shared' else 'unclaimed',
                               kind='parent_top_level' if top else 'project',
                               files=len(files), digest=sha(encoded(files)),
                               sample_files=[plain_label(Path(f).name) for f, _, _ in files[:3]]))
    stats.update(pattern_files=len(pattern_files), pattern_digest=sha(encoded(sorted(pattern_files))),
                 candidates=len(candidates), errors=sorted(problems),
                 uncovered_note='本次未完整覆盖，待重查' if problems else '')
    return candidates, stats


def discover_projects(vault, projects=None):
    """Read metadata only. No discovery writes, automatic enrollment or content reads."""
    try:
        if projects is None:
            projects = json.loads(read_limited(registration_file(vault)))
        parents = discovery_policy(vault)
        exclusive = exclusive_roots(parents, projects) | {vault}
        covered = covered_sources(parents, projects)
    except (KeyError, ValueError, AttributeError, TypeError, OSError, WatchError, RuntimeError):
        return dict(candidates=[], errors=['科研目录清单不可用'], examined=0, by_parent=[])
    candidates, stats = [], []
    for parent, rules in parents.items():
        found, stat = scan_parent(parent, rules, exclusive, covered)
        candidates.extend(found)
        stats.append(stat)
    return dict(candidates=sorted(candidates, key=lambda row: row['root']), by_parent=stats,
                errors=[err for r in stats for err in r['errors']], examined=sum(r['examined'] for r in stats))


def save_discovery_status(inbox, scan, errors):
    path = inbox / 'discovery-status.json'
    old = file_sha(path, inbox)
    previous = json.loads(read_limited(path, 262144)) if old else {}
    prior = {r['parent']: r.get('last_success') for r in previous.get('by_parent', [])}
    checked = dt.datetime.now(TAIPEI).isoformat()
    records = [dict(r, last_success=prior.get(r['parent']) if r['errors'] else checked)
               for r in scan['by_parent']]
    status = dict(checked_at=checked, last_success=previous.get('last_success') if errors else checked,
                  by_parent=records, errors=sorted(set(errors))[:20])
    atomic_write(path, encoded(status), inbox, old)


def consumed_closeouts(inbox, errors):
    """Index exact prior maintenance receipts. Unknown dispositions remain visible."""
    folder = inbox / 'resolutions'
    done = set()
    if not folder.exists():
        return done
    try:
        safe_local(folder, directory=True)
        for i, entry in enumerate(folder.iterdir()):
            if i >= ITEM_LIMIT:
                errors.append('已处理收件扫描达上限')
                break
            if entry.suffix != '.json':
                continue
            try:
                row = json.loads(read_limited(entry, 262144))
                if row.get('result') != 'verified_maintenance_delta':
                    continue
                path = Path(row['queue_item'])
                if (path.parent != inbox / 'items' or not row['consumer'].strip()
                        or not dt.datetime.fromisoformat(row['consumed_at']).tzinfo
                        or not re.fullmatch('[a-f0-9]{64}[.]json', path.name)
                        or sha(read_limited(path, 262144)) != row['queue_sha256']):
                    raise ValueError
                done.add(path)
            except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError, WatchError):
                errors.append('收件处置回执待核')
    except (OSError, WatchError):
        errors.append('处置目录不可用')
    return done


def pending_section(vault, projects, write):
    """Called by refresh under the inbox lock. Discovery itself never creates state."""
    aliases = project_aliases(projects)
    inbox = vault / '.vault-meta/research-inbox'
    items = inbox / 'items'
    scan = discover_projects(vault, projects)
    errors = scan['errors'].copy()
    pending = set()
    consumed = consumed_closeouts(inbox, errors)
    if items.exists():
        try:
            safe_local(items, directory=True)
            for i, path in enumerate(items.iterdir()):
                if i >= ITEM_LIMIT:
                    errors.append('待认领收件扫描达上限')
                    break
                if not re.fullmatch('[a-f0-9]{64}[.]json', path.name):
                    continue
                try:
                    data = json.loads(read_limited(path, 262144))
                    kind = data.get('kind')
                    if kind not in ('task_closeout', 'registration_candidate'):
                        continue
                    ident = data['identity']
                    if (sha(encoded(ident)) != path.stem or data['id'] != path.stem
                            or ident['project'] != data['project'] or ident['kind'] != kind):
                        raise ValueError
                    if path in consumed and kind == 'task_closeout':
                        continue
                    name = ident['project']
                    if name not in aliases:
                        pending.add(plain_label(name))
                    elif ident.get('reason') == 'registration_conflict':
                        pending.add(plain_label(name) + '（归属冲突）')
                except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError, WatchError):
                    errors.append('收件内容待核 ' + path.stem[:10])
        except (OSError, WatchError):
            errors.append('收件目录不可用')
    baseline = inbox / 'project-discovery.json'
    rows = {r['root']:r['digest'] for r in scan['candidates']}
    previous, old = {}, None
    try:
        old = file_sha(baseline, inbox)
        if old:
            previous = json.loads(read_limited(baseline))
            if not isinstance(previous, dict):
                raise ValueError
        if write and not errors and (rows or old or policy(vault)):
            atomic_write(baseline, encoded(rows), inbox, old)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, WatchError):
        errors.append('发现基线待核')
    found = [r['title'] + ' · ' + r['digest'][:10] for r in scan['candidates']]
    stats = scan['by_parent']
    if write and (stats or errors):
        try:
            save_discovery_status(inbox, scan, errors)
        except (OSError, ValueError, AttributeError, TypeError, KeyError, RecursionError, WatchError):
            errors.append('查漏状态待核')
    total = len(pending) + len(found)
    lines = []
    if total or errors or stats:
        heading = f'未登记项目与待认领材料（{total}），仅作线索' if total else '目录覆盖状态'
        lines.append('> [!info]- ' + heading)
        for item in stats:
            flag = '截断' if item['truncated'] else '未全覆盖' if item['errors'] else '已扫'
            lines.append(f"> - {item['label']} · {flag} {item['examined']}/{item['limit']} · "
                         f"候选 {item['candidates']} · 顶层交接 {item['top_level_files']}")
            if item['pattern_files']:
                lines.append(f">   归属已知的模式匹配件待核 {item['pattern_files']} · {item['pattern_digest'][:10]}")
        if pending:
            lines.append(f'> **待认领收件** {len(pending)} 个项目')
            lines.extend('> - ' + name for name in sorted(pending)[:20])
            if len(pending) > 20:
                lines.append('> 其余收件见 .vault-meta/research-inbox/items。')
        if found:
            lines.append(f'> **目录发现** {len(found)} 组线索')
            lines.extend('> - ' + name for name in sorted(found)[:20])
            if len(found) > 20:
                lines.append('> 其余目录请查 discover-projects。')
        lines.extend('> 扫描异常 · ' + msg for msg in sorted(set(errors))[:5])
        lines.append('')
    return lines, dict(by_parent=stats, pending=total, unclaimed=len(pending), discovered=len(found), errors=sorted(set(errors))[:10],
                       changed=sum(previous.get(p) != h for p, h in rows.items()) if old is not None else 0)


def enqueue(root: Path, *, project: str, source: str, evidence: list[Path], status: str,
            write: bool, now: dt.datetime | None = None) -> dict:
    if status not in ("candidate", "confirmed_evidence"):
        raise WatchError("status 只能为 candidate 或 confirmed_evidence")
    if not project.strip() or len(project) > 200 or not source.strip() or len(source) > 4096:
        raise WatchError("project/source 为空或过长")
    if not evidence or len(evidence) > 20:
        raise WatchError("必须提供 1..20 个本地证据文件")
    proofs = []
    for path in evidence:
        path = mac_local(path)
        if ('..' in path.parts or any(p.is_symlink() for p in (path, *path.parents))
                or any(restricted_name(part) for part in path.parts) or path.name.startswith('.')):
            raise WatchError('证据须为无软链、无穿越的汇总文件')
        if not path.is_absolute() or not path.is_file():
            raise WatchError(f"证据必须是存在的绝对文件路径：{path}")
        resolved = path.resolve()
        before = resolved.stat()
        if before.st_nlink != 1 or before.st_size > 4_000_000:
            raise WatchError('证据须为受限的单链接汇总材料')
        data = read_limited(resolved)
        check_summary(data)
        hashed = hashlib.sha256(data)
        after = resolved.stat()
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns) or after.st_nlink != 1:
            raise WatchError(f"取证期间文件改变：{path}")
        proofs.append({"path": str(resolved), "sha256": hashed.hexdigest(), "bytes": before.st_size})
    proofs = sorted({p["path"]: p for p in proofs}.values(), key=lambda p: p["path"])
    vault = root.parent.parent
    config = registration_file(vault)
    project = project.strip()
    aliases = []
    pending = False
    with inbox_lock(root, write):
        # The same lock protects both the alias map and the claim. Preserve legacy
        # keying in vaults which have not enabled registration or discovery yet.
        if root == vault / '.vault-meta/research-inbox' and config.is_file():
            projects = json.loads(read_limited(config))
            key = project_aliases(projects).get(project)
            pending = key is None
            if key and ('roots' in projects[key] or (vault / 'config/research-discovery.json').is_file()):
                project = key
                if projects[key]['id'] != key:
                    aliases.append(projects[key]['id'])
        identity = {"kind": "task_closeout", "project": project, "source": source.strip(),
                    "evidence": proofs, "status": status}
        record = {**identity, "observed_at": (now or dt.datetime.now(TAIPEI)).isoformat(),
                  "research_decision": "not_evaluated",
                  "note": "confirmed_evidence 仅标记提交者已确认此证据，不自动形成研究决策。"}
        # A receipt may predate registration and use the id. Reuse it in place.
        for alias in aliases:
            path, created = queue_item(root, record, dict(identity, project=alias), False)
            if not created:
                break
        else:
            path, created = queue_item(root, record, identity, write)
    result = {"result": "queued" if write and created else "preview" if not write and created else "duplicate",
              "write": write, "queue_item": path, "record": record}
    if pending and write:
        result['status'] = 'unregistered_pending'
    return result


def refresh_progress(project: str | None = None) -> dict | None:
    """Refresh the existing dashboard without approving evidence or re-enqueuing a closeout."""
    try:
        if project is not None:
            projects = json.loads((VAULT / "config/research-progress.json").read_text())
            if project not in projects and not any(project == cfg["id"] for cfg in projects.values()):
                return dict(status='unregistered_pending', project=project)
        import runpy
        refresh = runpy.run_path(str(Path(__file__).with_name("research-progress.py")))["refresh"]
        progress = refresh(VAULT, True, watch=sys.modules.get(__name__))
        finish_navigation(VAULT)
    except Exception as exc:
        progress = {"error": str(exc)}
    print(json.dumps({"project_progress": progress}, ensure_ascii=False), file=sys.stderr)
    return progress


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--inbox", type=Path, default=VAULT / ".vault-meta/research-inbox")
    commands = parser.add_subparsers(dest="command", required=True)
    watch_parser = commands.add_parser("watch", help="联网检查官方来源")
    watch_parser.add_argument("--due", action="store_true", help="依配置检查尚未完成的周期")
    watch_parser.add_argument("--write", action="store_true", help="保存快照、日志及候选；默认只预演")
    enqueue_parser = commands.add_parser("enqueue", help="任务收尾证据入队，不调用 LLM")
    enqueue_parser.add_argument("--project", required=True,
                                help="使用进度配置中的项目键名或 id，首次写入默认队列后会刷新首页待核项")
    enqueue_parser.add_argument("--source", required=True)
    enqueue_parser.add_argument("--evidence", type=Path, action="append", required=True)
    enqueue_parser.add_argument("--status", choices=("candidate", "confirmed_evidence"), default="candidate")
    enqueue_parser.add_argument("--write", action="store_true")
    register = commands.add_parser('register-project', help='原主控凭正式交付登记，默认预演')
    register.add_argument('--spec', type=Path, required=True)
    register.add_argument('--write', action='store_true')
    commands.add_parser('discover-projects', help='只读扫描已授权的科研父目录')
    args = parser.parse_args(argv)
    root = args.inbox.absolute()
    default_write = (getattr(args, 'write', False) and root == VAULT / ".vault-meta/research-inbox"
                     and args.config == DEFAULT_CONFIG)
    progress = None
    try:
        if args.command in ('register-project', 'discover-projects'):
            if root != VAULT / '.vault-meta/research-inbox' or args.config != DEFAULT_CONFIG:
                raise WatchError('登记与查漏仅支持库内配置')
            if args.command == 'discover-projects':
                result = discover_projects(VAULT)
            else:
                spec = json.loads(read_limited(args.spec.absolute(), 131072))
                result = register_project(spec, write=args.write)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return int(bool(result.get('errors')) or result.get('status') == 'refresh_failed')
        if args.command == "watch":
            if default_write and args.due:
                progress = refresh_progress()
            result = watch(load_config(args.config), root, write=args.write, due=args.due)
        else:
            result = enqueue(root, project=args.project, source=args.source, evidence=args.evidence,
                             status=args.status, write=args.write)
            if default_write and result["result"] == "queued":
                # enqueue has released the shared lock. A failed refresh leaves the receipt valid.
                update = refresh_progress(result['record']['project'])
                result['status'] = ('refresh_failed' if 'error' in update else update.get('status', 'refreshed'))
                if 'error' in update:
                    result['refresh_error'] = update['error']
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result["result"] == "error" or (progress and "error" in progress) else 0
    except (WatchError, OSError, ValueError, KeyError, TypeError, RuntimeError, RecursionError) as exc:
        print(json.dumps({"result": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
