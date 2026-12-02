#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WorkLog - local-only work journal server. Python stdlib only.

Data lives in ./data/YYYY-MM-DD.md as plain Markdown, so it stays portable
with the removable drive and can be backed up, diffed or put under git.
Reports go to ./reports/. Binds 127.0.0.1 only; no outbound network calls.
"""
from __future__ import annotations

import io
import json
import mimetypes
import os
import re
import zipfile
import secrets
import sys
import urllib.request
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
REPORTS = BASE / "reports"
FILES = DATA / "files"
NOTES = BASE / "notes"
TRASH = NOTES / ".trash"
VENDOR = BASE / "vendor"
PORT_FILE = BASE / "port.txt"
INDEX = BASE / "index.html"
CONFIG_FILE = DATA / "config.json"

DATA.mkdir(parents=True, exist_ok=True)
REPORTS.mkdir(parents=True, exist_ok=True)
FILES.mkdir(parents=True, exist_ok=True)
NOTES.mkdir(parents=True, exist_ok=True)
TRASH.mkdir(parents=True, exist_ok=True)
VENDOR.mkdir(parents=True, exist_ok=True)

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NOTE_ID_RE = re.compile(r"^[0-9a-f]{8}$")
BOOK_RE = re.compile(r"^[A-Za-z0-9_\-一-龥]{1,40}$")
TIME_RE = re.compile(r"^\d{1,2}:\d{2}$")
TAG_RE = re.compile(r"#([A-Za-z0-9_\-\u4e00-\u9fa5]+)")
# Only attachments under data/files/<date>/ are ever served.
FILE_RE = re.compile(r"^files/\d{4}-\d{2}-\d{2}/[^/\\]+$")
ATTACH_RE = re.compile(r"!?\[[^\]]*\]\((files/[^)\s]+)\)")
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".avif"}
VIDEO_EXT = {".mp4", ".webm", ".mov", ".m4v"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".ogg"}
MEDIA_EXT = IMAGE_EXT | VIDEO_EXT | AUDIO_EXT
# Never let an uploaded file execute in the localhost origin.
DANGEROUS_EXT = {".html", ".htm", ".svg", ".xml", ".xhtml", ".js", ".mjs",
                 ".swf", ".hta", ".vbs", ".scr"}
WEEK_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

DEFAULT_CONFIG = {
    "remind_enabled": True,
    "remind_at": "18:30",
    "theme": "auto",
    "stopwords": [
        "今天", "昨天", "明天", "上午", "下午", "晚上", "现在", "目前", "最后",
        "首先", "另外", "同时", "其中", "之后", "之前", "然后", "但是", "因为",
        "所以", "如果", "虽然", "我们", "你们", "他们", "自己", "一个", "一些",
        "什么", "怎么", "这个", "那个", "这里", "那里", "可以", "需要", "应该",
        "可能", "已经", "还有", "进行", "通过", "使用", "觉得", "一下", "有点",
        "比较", "非常", "其实", "大概", "一直", "一定", "没有", "不是", "就是",
        "时候", "方面", "东西", "地方", "以及", "关于", "看下", "看了", "说的",
        "做的", "写的", "的", "了", "是", "在", "和", "与", "及", "也", "就",
        "都", "而", "或", "把", "被", "给", "从", "到", "对", "为", "以", "之",
    ],
    "extra_words": [],
    "max_upload_mb": 500,
}


def weekday_cn(d: str) -> str:
    try:
        return WEEK_CN[date.fromisoformat(d).weekday()]
    except ValueError:
        return ""


def atomic_write(path: Path, text: str) -> None:
    """Write to a temp file then replace, so a sudden USB unplug cannot
    leave a half-written journal file behind."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def write_port(port: int) -> None:
    """Best-effort. On a removable drive a leftover port.txt can be held open
    by a preview pane or an AV scan; that must never kill the whole server."""
    text = str(port)
    tmp = PORT_FILE.with_name(PORT_FILE.name + ".tmp")
    try:
        atomic_write(PORT_FILE, text)
        return
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    try:
        PORT_FILE.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        PORT_FILE.write_text(text, encoding="ascii")
    except OSError:
        print(f"[warn] port.txt is locked; server still runs on {port}", file=sys.stderr)


def load_config() -> dict:
    if CONFIG_FILE.is_file():
        try:
            return {**DEFAULT_CONFIG, **json.loads(CONFIG_FILE.read_text(encoding="utf-8"))}
        except Exception:
            pass
    return dict(DEFAULT_CONFIG)


def valid_date(d: str) -> bool:
    if not DATE_RE.match(d or ""):
        return False
    try:
        date.fromisoformat(d)
        return True
    except ValueError:
        return False


def day_path(d: str) -> Path:
    return DATA / (d + ".md")


def parse_day(d: str, text: str) -> dict:
    body = "\n".join(l for l in text.splitlines() if not l.startswith("# "))
    # Every entry gets an explicit "## " marker. Untimed entries use
    # "## 今日总结" - without a marker they would be swallowed into the
    # preceding timed section when the file is parsed back.
    parts = re.split(r"(?m)^##\s+(\d{1,2}:\d{2}|今日总结|总结)\s*$", body)
    entries = []
    if len(parts) > 1:
        preface = parts[0].strip()
        if preface:
            entries.append({"time": "", "text": preface})
        for i in range(1, len(parts), 2):
            label = parts[i].strip()
            t = "" if label in ("今日总结", "总结") else label
            content = parts[i + 1].strip() if i + 1 < len(parts) else ""
            if content:
                entries.append({"time": t, "text": content})
    else:
        content = body.strip()
        if content:
            entries.append({"time": "", "text": content})
    # Position in the file is the stable per-day identity of an entry. It is
    # derived on read, so hand-written Markdown keeps working with no extra
    # markers, and multiple entries may share the same (or an empty) time.
    for i, e in enumerate(entries):
        e["idx"] = i
        e["tags"] = TAG_RE.findall(e["text"])
    return {"date": d, "weekday": weekday_cn(d), "entries": entries}


def read_day(d: str) -> dict:
    p = day_path(d)
    return parse_day(d, p.read_text(encoding="utf-8") if p.is_file() else "")


def list_days() -> list:
    out = []
    for p in sorted(DATA.glob("????-??-??.md"), reverse=True):
        if valid_date(p.stem):
            out.append(read_day(p.stem))
    return out


def render_day(d: str, entries: list) -> str:
    out = [f"# {d} {weekday_cn(d)}", ""]
    for e in entries:
        t = (e.get("time") or "").strip()
        body = (e.get("text") or "").strip()
        if not body:
            continue
        out += [f"## {t}" if t else "## 今日总结", ""]
        out += [body, ""]
    return "\n".join(out).rstrip() + "\n"


def save_entry(payload: dict) -> dict:
    d = payload.get("date", "")
    if not valid_date(d):
        raise ValueError("日期格式应为 YYYY-MM-DD")
    t = (payload.get("time") or "").strip()
    if t and not TIME_RE.match(t):
        raise ValueError("时间格式应为 HH:MM")
    text = (payload.get("text") or "").strip()
    if not text:
        raise ValueError("内容不能为空")
    if len(text) > 20000:
        raise ValueError("内容过长")
    entries = read_day(d)["entries"]
    # idx present => editing an existing entry; absent => always append.
    # Time is only a display label now, never a unique key: writing two
    # untimed entries must not silently overwrite the first one.
    idx = payload.get("idx")
    if isinstance(idx, int) and not isinstance(idx, bool) and 0 <= idx < len(entries):
        entries[idx]["time"] = t
        entries[idx]["text"] = text
    else:
        entries.append({"time": t, "text": text})
    entries.sort(key=lambda e: (e["time"] == "", e["time"]))
    atomic_write(day_path(d), render_day(d, entries))
    return read_day(d)


def delete_entry(payload: dict) -> dict:
    d = payload.get("date", "")
    if not valid_date(d):
        raise ValueError("日期格式应为 YYYY-MM-DD")
    entries = read_day(d)["entries"]
    idx = payload.get("idx")
    if isinstance(idx, int) and not isinstance(idx, bool) and 0 <= idx < len(entries):
        entries.pop(idx)
    else:
        # Legacy callers that only pass a time: remove just the first match.
        t = (payload.get("time") or "").strip()
        for i, e in enumerate(entries):
            if e["time"] == t:
                entries.pop(i)
                break
    p = day_path(d)
    if entries:
        atomic_write(p, render_day(d, entries))
    elif p.is_file():
        p.unlink()
    return read_day(d)


# A matter is a name you set once, matched by the keywords you give it, so the
# same topic written different ways still groups. Stored in config.json only.
MATTER_GENERIC = {"模型", "问题", "效果", "时间", "图片", "图像", "参数", "数据", "结果", "情况", "方式", "功能"}
MATTER_NOISE = set("的了是在和与及也就都而或把被给从到对为以之") | MATTER_GENERIC | {
    "今天", "昨天", "今日", "目前", "已经", "进行", "通过", "使用", "发现", "问题",
    "优化", "解决", "测试", "实测", "实际", "效果", "进行", "可以", "需要", "开始",
    "完成", "继续", "尝试", "加入", "合并", "支持", "正常", "成功", "失败",
}
KEY_MARKERS = ("结论", "实测", "发现", "风险", "未达", "不行", "解决了", "已解决")
NUM_RE = re.compile(r"\d+(?:\.\d+)?\s?(?:ms|s|%|MB|GB)")


def matter_phrases(text: str) -> list:
    """Chinese runs of 2-6 chars, sliding so '人体跟踪' is found inside a longer
    run, plus whole English tokens such as sam3."""
    found = re.findall(r"(?<![一-龥])[一-龥]{2,12}(?![一-龥])", text)
    found += re.findall(r"[A-Za-z][A-Za-z0-9._\-]{1,}", text)
    return found


def matters_config() -> list:
    raw = load_config().get("matters", [])
    return raw if isinstance(raw, list) else []


def entry_matters(text: str, matters: list) -> list:
    """Which matters an entry belongs to, matched on any of its keywords."""
    hit = []
    for m in matters:
        keys = m.get("keywords") or [m.get("name", "")]
        if any(k and k.lower() in text.lower() for k in keys):
            hit.append(m.get("name", ""))
    return [h for h in dict.fromkeys(hit) if h]


def discover_matters(days: list) -> list:
    """Phrases written at least twice, minus noise and anything that only
    ever appears as part of a longer phrase. Twice, not two days: a topic
    you worked on all day still counts."""
    counts = {}
    for day in days:
        for e in day["entries"]:
            for p in set(matter_phrases(e["text"])):
                if p in MATTER_NOISE:
                    continue
                counts[p] = counts.get(p, 0) + 1
    names = [p for p, n in counts.items() if n >= 2]
    # '人脸' is dropped when '人脸实际位置' is at least as common and contains
    # it. A phrase that only ever appears inside a longer one is not its own.
    names = [p for p in names
             if not any(p != o and p in o and counts[o] >= counts[p] for o in names)]
    names.sort(key=lambda p: (-counts[p], -len(p)))
    return names


def key_lines(text: str) -> list:
    """Sentences carrying a conclusion or a measurement. Display only; the
    stored journal text is never rewritten."""
    flat = " ".join(text.split())
    sentences = [s.strip() for s in re.split(r"[。；\n]", flat) if s.strip()]
    picked = [s for s in sentences if any(m in s for m in KEY_MARKERS) or NUM_RE.search(s)]
    return picked[:3]


# Fixed dates so the demo never collides with a real journal. Loading it only
# creates files that are not already there; it never overwrites anything.
DEMO_DAYS = {
    "2000-01-03": "1.把检索耗时从 800ms 降到 300ms，换了索引结构\n\n2.结论：300ms 可以上线，风险是内存涨了 40%",
    "2000-01-04": "1.检索优化继续，实测内存涨幅稳定在 40%，可接受\n\n2.开始做导出，支持打成一个压缩包",
    "2000-01-05": "1.导出做完，压缩包里包含日志和笔记\n\n2.检索优化已上线",
}
DEMO_MATTERS = [
    {"name": "检索优化", "keywords": ["检索"]},
    {"name": "导出", "keywords": ["导出", "压缩包"]},
]


def load_demo() -> dict:
    created = []
    for d, body in DEMO_DAYS.items():
        p = day_path(d)
        if p.exists():
            continue
        entries = [{"time": "", "text": t.strip()} for t in body.split("\n\n") if t.strip()]
        atomic_write(p, render_day(d, entries))
        created.append(d)
    cfg = load_config()
    have = {m.get("name") for m in cfg.get("matters", []) if isinstance(m, dict)}
    added = [m for m in DEMO_MATTERS if m["name"] not in have]
    if added:
        cfg["matters"] = list(cfg.get("matters", [])) + added
        atomic_write(CONFIG_FILE, json.dumps(cfg, ensure_ascii=False, indent=2))
    return {"ok": True, "created": created,
            "note": "示例用的是 2000-01 的日期，不会覆盖已有记录" if created else "示例数据已在"}


def build_export() -> bytes:
    """The whole journal as one zip: daily logs, notes, reports, attachments.
    This is the 'your data is just files' promise, made one click."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for folder, prefix in ((DATA, "data"), (NOTES, "notes"), (REPORTS, "reports")):
            if not folder.is_dir():
                continue
            for p in folder.rglob("*"):
                if p.is_file() and not p.name.endswith(".tmp"):
                    z.write(p, prefix + "/" + p.relative_to(folder).as_posix())
    return buf.getvalue()


def build_report(start: str, end: str, by_matter: bool = True, with_daily: bool = True) -> dict:
    if not (valid_date(start) and valid_date(end)) or start > end:
        raise ValueError("日期范围无效")
    days = sorted([x for x in list_days() if start <= x["date"] <= end],
                  key=lambda x: x["date"])
    lines = [f"# 工作周报 {start} ~ {end}", ""]
    total = 0
    tagcount = {}
    matters = matters_config()
    groups = {}
    ungrouped = []
    for day in days:
        for e in day["entries"]:
            total += 1
            hit = entry_matters(e["text"], matters)
            (groups.setdefault(hit[0], []) if hit else ungrouped).append((day, e))
            for tag in e["tags"]:
                tagcount[tag] = tagcount.get(tag, 0) + 1
    if by_matter and groups:
        lines += ["## 按事项", ""]
        for name, items in groups.items():
            lines += [f"### {name}", ""]
            keys = []
            for day, e in items:
                for k in key_lines(e["text"]):
                    if k not in keys:
                        keys.append(k)
            for k in keys[:4]:
                lines.append(f"- **{k}**")
            for day, e in items:
                line = " ".join(e["text"].split())
                line = re.sub(r"\]\((files/)", r"](../data/\1", line)
                lines.append(f"- {day['date']} {line}")
            lines.append("")
    if ungrouped:
        lines += ["## 其他", ""]
        for day, e in ungrouped:
            line = " ".join(e["text"].split())
            line = re.sub(r"\]\((files/)", r"](../data/\1", line)
            lines.append(f"- {day['date']} {line}")
        lines.append("")
    if with_daily:
        lines += ["## 按天", ""]
    for day in days:
        if not with_daily:
            break
        lines += [f"### {day['date']} {day['weekday']}", ""]
        for e in day["entries"]:
            t = e["time"] or "今日总结"
            line = " ".join(e["text"].split())
            # Reports live in reports/, attachments in data/files/.
            line = re.sub(r"\]\((files/)", r"](../data/\1", line)
            lines.append(f"- **{t}** " + line)
        lines.append("")
    if not days:
        lines += ["_这一周还没有记录。_", ""]
    lines += [f"共 {len(days)} 天 / {total} 条记录。", ""]
    if tagcount:
        lines += ["## 本周标签", ""]
        lines.append(" ".join(f"#{k} ({v})" for k, v in
                              sorted(tagcount.items(), key=lambda x: -x[1])))
        lines.append("")
    content = "\n".join(lines)
    filename = f"week-{start}.md"
    atomic_write(REPORTS / filename, content)
    return {"filename": filename, "content": content}


# ---- attachments --------------------------------------------------------
def file_kind(rel: str) -> str:
    ext = Path(rel).suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    return "file"


def safe_filename(name: str) -> str:
    """Keep the human-readable (possibly Chinese) name, but never a path."""
    name = unquote(name or "").replace("\\", "/").split("/")[-1]
    name = re.sub(r"[\x00-\x1f/\\]", "", name).strip(". ")
    return (name[:80] or "file")


def save_upload(handler, query: dict, length: int) -> dict:
    d = (query.get("date") or [""])[0]
    if not valid_date(d):
        raise ValueError("上传日期无效")
    name = safe_filename((query.get("name") or [""])[0])
    cfg = load_config()
    cap = int(cfg.get("max_upload_mb", 500))
    limit = cap * 1048576
    if length <= 0:
        raise ValueError("空文件")
    if length > limit:
        # Reject without draining a possibly huge body; close this connection.
        handler.close_connection = True
        raise ValueError(f"文件超过上限 {cap} MB（可在设置里调整）")
    folder = FILES / d
    folder.mkdir(parents=True, exist_ok=True)
    stored = datetime.now().strftime("%H%M%S") + "-" + secrets.token_hex(4) + "-" + name
    tmp = folder / (stored + ".tmp")
    target = folder / stored
    remaining = length
    try:
        with tmp.open("wb") as f:
            while remaining > 0:
                chunk = handler.rfile.read(min(1048576, remaining))
                if not chunk:
                    break
                f.write(chunk)
                remaining -= len(chunk)
        if remaining:
            raise ValueError("上传中断，文件不完整")
        # Atomic replace: a sudden USB unplug cannot leave a half file.
        os.replace(tmp, target)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    rel = f"files/{d}/{stored}"
    return {"ok": True, "path": rel, "name": name, "size": length,
            "kind": file_kind(rel)}


def resolve_file(rel: str) -> Path | None:
    if not FILE_RE.match(rel):
        return None
    p = (DATA / rel).resolve()
    try:
        p.relative_to(FILES.resolve())
    except ValueError:
        return None
    return p if p.is_file() else None


def serve_file(handler, rel: str) -> None:
    p = resolve_file(rel)
    if p is None:
        return handler._send(404, {"error": "文件不存在或路径非法"})
    size = p.stat().st_size
    ext = p.suffix.lower()
    dangerous = ext in DANGEROUS_EXT
    ctype = ("application/octet-stream" if dangerous else
             (mimetypes.guess_type(p.name)[0] or "application/octet-stream"))
    start, end, status = 0, max(0, size - 1), 200
    rng = handler.headers.get("Range")
    if rng and size > 0:
        m = re.match(r"bytes=(\d*)-(\d*)\s*$", rng.strip())
        if m:
            if m.group(1):
                start = int(m.group(1))
                if m.group(2):
                    end = min(int(m.group(2)), size - 1)
            elif m.group(2):
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                handler.send_response(416)
                handler.send_header("Content-Range", f"bytes */{size}")
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            status = 206
    length = (end - start + 1) if size else 0
    handler.send_response(status)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Accept-Ranges", "bytes")
    handler.send_header("Content-Length", str(length))
    if status == 206:
        handler.send_header("Content-Range", f"bytes {start}-{end}/{size}")
    disp = "attachment" if dangerous else "inline"
    handler.send_header("Content-Disposition",
                        f"{disp}; filename*=UTF-8''{quote(p.name)}")
    handler.send_header("Cache-Control", "private, max-age=3600")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.end_headers()
    if handler.command == "HEAD" or length == 0:
        return
    try:
        with p.open("rb") as f:
            f.seek(start)
            left = length
            while left > 0:
                chunk = f.read(min(262144, left))
                if not chunk:
                    break
                handler.wfile.write(chunk)
                left -= len(chunk)
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass  # browser cancelled a seek / the drive was unplugged


def attachment_stats() -> dict:
    used = set()
    for day in list_days():
        for e in day["entries"]:
            used.update(ATTACH_RE.findall(e["text"]))
    count, total, orphans, orphan_bytes = 0, 0, [], 0
    for p in FILES.rglob("*"):
        if not p.is_file() or p.name.endswith(".tmp"):
            continue
        rel = p.relative_to(DATA).as_posix()
        count += 1
        total += p.stat().st_size
        if rel not in used:
            orphans.append(rel)
            orphan_bytes += p.stat().st_size
    return {"count": count, "bytes": total, "orphans": orphans,
            "orphan_bytes": orphan_bytes}


def clean_orphans() -> dict:
    removed = 0
    for rel in attachment_stats()["orphans"]:
        p = resolve_file(rel)
        if p:
            try:
                p.unlink()
                removed += 1
            except OSError:
                pass
    for d in FILES.iterdir():
        if d.is_dir() and not any(d.iterdir()):
            try:
                d.rmdir()
            except OSError:
                pass
    return {"ok": True, "removed": removed, **attachment_stats()}


# ---- notebook --------------------------------------------------------------
# Notes live in notes/<book>/<id>.md, separate from the daily journal in
# data/. Nothing here ever reads or writes a YYYY-MM-DD.md file.
def note_id() -> str:
    return secrets.token_hex(4)


def valid_book(name: str) -> bool:
    return bool(BOOK_RE.match(name or "")) and name not in (".", "..") and not name.startswith(".")


def book_dir(name: str) -> Path:
    if not valid_book(name):
        raise ValueError("笔记本名称不合法（1-40 字，不含空格和符号）")
    return NOTES / name


def list_books() -> list:
    books = []
    if NOTES.is_dir():
        for p in sorted(NOTES.iterdir(), key=lambda x: x.name):
            if p.is_dir() and valid_book(p.name):
                books.append(p.name)
    if "收件箱" not in books:
        books.insert(0, "收件箱")
    return books


def split_note(text: str) -> tuple:
    """A note file is YAML-ish front matter plus a Markdown body. The body is
    exactly what the editor shows; the header only carries bookkeeping."""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            meta = {}
            for line in text[4:end].splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip()
            return meta, text[end + 5:]
    return {}, text


def read_note(book: str, nid: str) -> dict | None:
    p = book_dir(book) / (nid + ".md")
    if not p.is_file():
        return None
    meta, body = split_note(p.read_text(encoding="utf-8"))
    stat = p.stat()
    return {
        "id": nid, "book": book,
        "title": meta.get("title", ""),
        "created": meta.get("created", ""),
        "updated": meta.get("updated", ""),
        "body": body,
        "mtime": int(stat.st_mtime),
    }


def write_note(book: str, nid: str, title: str, body: str, created: str) -> None:
    folder = book_dir(book)
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    title = (title or "").replace("\n", " ").strip()[:200]
    header = "\n".join([
        "---",
        "title: " + title,
        "created: " + (created or now),
        "updated: " + now,
        "---",
        "",
    ])
    atomic_write(folder / (nid + ".md"), header + body)


def list_notes(book: str) -> list:
    folder = NOTES / book
    out = []
    if not folder.is_dir():
        return out
    for p in folder.glob("*.md"):
        if not NOTE_ID_RE.match(p.stem):
            continue
        n = read_note(book, p.stem)
        if n:
            out.append({k: n[k] for k in ("id", "book", "title", "created", "updated", "mtime")})
    out.sort(key=lambda x: x["mtime"], reverse=True)
    return out


def all_notes() -> list:
    out = []
    for book in list_books():
        out.extend(list_notes(book))
    out.sort(key=lambda x: x["mtime"], reverse=True)
    return out


def create_note(payload: dict) -> dict:
    book = (payload.get("book") or "收件箱").strip()
    nid = note_id()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    write_note(book, nid, payload.get("title", ""), payload.get("body", ""), now)
    return read_note(book, nid)


def update_note(payload: dict) -> dict:
    book = (payload.get("book") or "").strip()
    nid = payload.get("id", "")
    if not NOTE_ID_RE.match(nid or ""):
        raise ValueError("笔记不存在")
    current = read_note(book, nid)
    if current is None:
        raise ValueError("笔记不存在")
    write_note(book, nid, payload.get("title", current["title"]),
               payload.get("body", current["body"]), current["created"])
    return read_note(book, nid)


def move_note(payload: dict) -> dict:
    src = (payload.get("book") or "").strip()
    dst = (payload.get("to") or "").strip()
    nid = payload.get("id", "")
    if not NOTE_ID_RE.match(nid or ""):
        raise ValueError("笔记不存在")
    current = read_note(src, nid)
    if current is None:
        raise ValueError("笔记不存在")
    if src == dst:
        return current
    target = book_dir(dst)
    target.mkdir(parents=True, exist_ok=True)
    os.replace(NOTES / src / (nid + ".md"), target / (nid + ".md"))
    return read_note(dst, nid)


def trash_note(payload: dict) -> dict:
    book = (payload.get("book") or "").strip()
    nid = payload.get("id", "")
    if not NOTE_ID_RE.match(nid or ""):
        raise ValueError("笔记不存在")
    src = book_dir(book) / (nid + ".md")
    if not src.is_file():
        raise ValueError("笔记不存在")
    TRASH.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    os.replace(src, TRASH / f"{stamp}-{book}-{nid}.md")
    return {"ok": True}


def list_trash() -> list:
    out = []
    if not TRASH.is_dir():
        return out
    for p in sorted(TRASH.glob("*.md"), reverse=True):
        meta, _ = split_note(p.read_text(encoding="utf-8"))
        out.append({"file": p.name, "title": meta.get("title", ""),
                    "updated": meta.get("updated", "")})
    return out


def restore_note(payload: dict) -> dict:
    name = payload.get("file", "")
    if not re.match(r"^[\d\-]+-.+-[0-9a-f]{8}\.md$", name or "") or "/" in name or "\\" in name:
        raise ValueError("回收站条目不存在")
    src = TRASH / name
    if not src.is_file():
        raise ValueError("回收站条目不存在")
    book = name.rsplit("-", 1)[0].split("-", 2)[-1]
    if not valid_book(book):
        book = "收件箱"
    nid = name.rsplit("-", 1)[1][:-3]
    target = book_dir(book)
    target.mkdir(parents=True, exist_ok=True)
    dest = target / (nid + ".md")
    if dest.exists():
        nid = note_id()
        dest = target / (nid + ".md")
    os.replace(src, dest)
    return read_note(book, nid)


def create_book(payload: dict) -> dict:
    name = (payload.get("name") or "").strip()
    book_dir(name).mkdir(parents=True, exist_ok=True)
    return {"ok": True, "books": list_books()}


def rename_book(payload: dict) -> dict:
    src = (payload.get("name") or "").strip()
    dst = (payload.get("to") or "").strip()
    if src == "收件箱":
        raise ValueError("收件箱不能改名")
    source = book_dir(src)
    if not source.is_dir():
        raise ValueError("笔记本不存在")
    target = book_dir(dst)
    if target.exists():
        raise ValueError("已有同名笔记本")
    os.replace(source, target)
    return {"ok": True, "books": list_books()}


class Handler(BaseHTTPRequestHandler):
    server_version = "WorkLog"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            if INDEX.is_file():
                return self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
            return self._send(404, {"error": "index.html 缺失"})
        if path.startswith("/vendor/"):
            return self._vendor(unquote(path[len("/vendor/"):]))
        if path == "/api/health":
            return self._send(200, {"app": "worklog", "ok": True})
        if path == "/api/entries":
            return self._send(200, list_days())
        if path == "/api/config":
            return self._send(200, load_config())
        if path == "/api/files":
            return self._send(200, attachment_stats())
        if path == "/api/notes":
            book = parse_qs(urlparse(self.path).query).get("book", [""])[0]
            return self._send(200, list_notes(book) if book else all_notes())
        if path.startswith("/api/notes/"):
            rest = unquote(path[len("/api/notes/"):])
            if "/" not in rest:
                return self._send(404, {"error": "not found"})
            book, nid = rest.split("/", 1)
            note = read_note(book, nid) if NOTE_ID_RE.match(nid) else None
            if note is None:
                return self._send(404, {"error": "笔记不存在"})
            return self._send(200, note)
        if path == "/api/books":
            return self._send(200, list_books())
        if path == "/api/trash":
            return self._send(200, list_trash())
        if path.startswith("/api/file/"):
            return serve_file(self, unquote(path[len("/api/file/"):]))
        return self._send(404, {"error": "not found"})

    def do_HEAD(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/file/"):
            return serve_file(self, unquote(parsed.path[len("/api/file/"):]))
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            n = int(self.headers.get("Content-Length", "0") or 0)
            # Uploads are raw binary, not JSON, and must be streamed to disk.
            if path == "/api/upload":
                return self._send(200, save_upload(self, parse_qs(parsed.query), n))
            if path == "/api/files/clean":
                if n:
                    self.rfile.read(n)
                return self._send(200, clean_orphans())
            payload = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
            if path == "/api/save":
                return self._send(200, {"ok": True, "day": save_entry(payload)})
            if path == "/api/delete":
                return self._send(200, {"ok": True, "day": delete_entry(payload)})
            if path == "/api/report":
                return self._send(200, build_report(payload.get("from", ""),
                                                    payload.get("to", ""),
                                                    payload.get("by_matter", True),
                                                    payload.get("with_daily", True)))
            if path == "/api/demo":
                return self._send(200, load_demo())
            if path == "/api/export":
                return self._send(200, build_export(), "application/zip")
            if path == "/api/notes":
                return self._send(200, create_note(payload))
            if path == "/api/notes/update":
                return self._send(200, update_note(payload))
            if path == "/api/notes/move":
                return self._send(200, move_note(payload))
            if path == "/api/notes/trash":
                return self._send(200, trash_note(payload))
            if path == "/api/notes/restore":
                return self._send(200, restore_note(payload))
            if path == "/api/books":
                return self._send(200, create_book(payload))
            if path == "/api/books/rename":
                return self._send(200, rename_book(payload))
            if path == "/api/config":
                c = load_config()
                for k in ("remind_enabled", "remind_at", "theme", "stopwords",
                          "extra_words", "max_upload_mb", "matters"):
                    if k in payload:
                        c[k] = payload[k]
                try:
                    c["max_upload_mb"] = max(1, min(4096, int(c["max_upload_mb"])))
                except (TypeError, ValueError):
                    c["max_upload_mb"] = 500
                atomic_write(CONFIG_FILE, json.dumps(c, ensure_ascii=False, indent=2))
                return self._send(200, {"ok": True, "config": c})
            return self._send(404, {"error": "not found"})
        except Exception as e:
            return self._send(400, {"ok": False, "error": str(e)})

    def _vendor(self, name: str):
        """Only files shipped in ./vendor are served, never anything under data/."""
        if not re.match(r"^[A-Za-z0-9._\-]+$", name or ""):
            return self._send(404, {"error": "not found"})
        p = (VENDOR / name).resolve()
        try:
            p.relative_to(VENDOR.resolve())
        except ValueError:
            return self._send(404, {"error": "not found"})
        if not p.is_file():
            return self._send(404, {"error": "not found"})
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        self._send(200, p.read_bytes(), ctype)


def already_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.4) as r:
            return json.loads(r.read().decode("utf-8")).get("app") == "worklog"
    except Exception:
        return False


def main():
    for port in range(8765, 8785):
        if already_running(port):
            write_port(port)
            print(f"WorkLog already running at http://127.0.0.1:{port}/")
            return
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        except OSError:
            continue
        write_port(port)
        print(f"WorkLog ready: http://127.0.0.1:{port}/")
        print(f"Data: {DATA}")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.server_close()
        return
    print("No free port in 8765-8784", file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    main()
