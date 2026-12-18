"""
Persistent sequential Media Review Log stored in private GitHub repo Clipmaster99/my-agent-logs
(separate file media_review_log.json so the Stories log is untouched), with local JSON fallback.
"""

import base64
import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

LOG_REPO = "Clipmaster99/my-agent-logs"
LOG_PATH = "media_review_log.json"
LOCAL_FALLBACK = os.path.join(os.path.dirname(__file__), "media_review_log.json")
IST = timezone(timedelta(hours=5, minutes=30))


def _github_headers(token: str) -> dict:
    return {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "my-agent-media-moderation-log",
        "X-GitHub-Api-Version": "2022-11-28"
    }


def _fetch_github_log(token: str) -> tuple[list, str]:
    url = f"https://api.github.com/repos/{LOG_REPO}/contents/{LOG_PATH}"
    req = urllib.request.Request(url, headers=_github_headers(token), method="GET")
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    sha = data.get("sha", "")
    raw_b64 = data.get("content", "")
    decoded = base64.b64decode(raw_b64).decode("utf-8") if raw_b64 else "[]"
    entries = json.loads(decoded)
    return (entries if isinstance(entries, list) else []), sha


def load_media_log(github_token: str = "") -> list:
    if github_token:
        try:
            entries, _ = _fetch_github_log(github_token)
            return entries
        except Exception:
            pass
    if os.path.exists(LOCAL_FALLBACK):
        try:
            with open(LOCAL_FALLBACK, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception:
            pass
    return []


def append_media_entry(
    title: str,
    thread_link: str,
    section: str,
    ts_name: str,
    pages_scanned: str,
    violation_summary: str,
    github_token: str = ""
) -> bool:
    now_ist = datetime.now(IST).strftime("%d-%b-%Y %I:%M %p")

    if github_token:
        try:
            try:
                entries, sha = _fetch_github_log(github_token)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    entries, sha = [], ""
                else:
                    raise

            next_sr = (entries[-1].get("sr_no", len(entries)) + 1) if entries else 1
            entries.append({
                "sr_no": next_sr,
                "title": title,
                "thread_link": thread_link,
                "section": section,
                "ts_name": ts_name,
                "pages_scanned": pages_scanned,
                "violation_summary": violation_summary,
                "review_date": now_ist
            })

            encoded = base64.b64encode(
                json.dumps(entries, indent=2, ensure_ascii=False).encode("utf-8")
            ).decode("ascii")
            payload = {
                "message": f"Log media review #{next_sr}: {title[:60]}",
                "content": encoded
            }
            if sha:
                payload["sha"] = sha

            url = f"https://api.github.com/repos/{LOG_REPO}/contents/{LOG_PATH}"
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers=_github_headers(github_token),
                method="PUT"
            )
            with urllib.request.urlopen(req, timeout=15):
                return True
        except Exception:
            pass

    entries = load_media_log("")
    next_sr = (entries[-1].get("sr_no", len(entries)) + 1) if entries else 1
    entries.append({
        "sr_no": next_sr,
        "title": title,
        "thread_link": thread_link,
        "section": section,
        "ts_name": ts_name,
        "pages_scanned": pages_scanned,
        "violation_summary": violation_summary,
        "review_date": now_ist
    })
    try:
        with open(LOCAL_FALLBACK, "w", encoding="utf-8") as f:
            json.dump(entries, f, indent=2, ensure_ascii=False)
        return True
    except Exception:
        return False
