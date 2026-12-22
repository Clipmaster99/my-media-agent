"""
XForum Media Section Moderation Agent Engine:
- Evaluates posts (text + links) against Story Rules (A, B, C) + Media rules (File-host in Pics-Adult, Click-to-Pay).
- Evaluates images via Gemini Vision for Deep Fakes, Religious Background, Gay, Solo Dick / Cum Tribute, Underage, Gore/Scat, Personal Info/Ads, and Pics-Glam nudity.
- Checks Pics-Xclusive images against the internet via free SerpApi Google Lens Reverse Image Search (when enabled & 30+ images).
"""

import base64
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from prompts import MEDIA_IMAGE_PROMPT, MEDIA_TEXT_PROMPT

_MODEL_CACHE = {}

ACTION_BADGES = {
    "Rule Breakage (Delete / Warn)": "🔴 Rule Breakage (Delete / Warn)",
    "Move to Pics-Collection": "🟠 Move to Pics-Collection",
    "Move to Trash": "🟡 Move to Trash",
    "Not Exclusive (Posted Online Before)": "🔵 Not Exclusive (Posted Online Before)",
}

PAY_PER_CLICK_DOMAINS = (
    "ouo.io", "ouo.press", "shrinkme.io", "exe.io", "gplinks.", "linkvertise.",
    "adf.ly", "za.gl", "fc.lc", "droplink.", "tnlink.", "mdisk.", "earn4link",
    "up4cash", "shorte.st", "bc.vc", "clk.sh", "shrinkearn", "loadme.cc",
    "cuty.io", "work.ink", "modsfire.", "up4ever."
)

FILE_HOST_DOMAINS = (
    "rapidgator.net", "mega.nz", "pixeldrain.com", "gofile.io", "mediafire.com",
    "uploadgig.com", "katfile.com", "nitroflare.com", "filejoker.net", "k2s.cc",
    "keep2share.cc", "terabox.", "1fichier.com", "drop.download"
)


def _extract_json_from_text(text: str) -> dict:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r'^```(?:json)?\s*', '', cleaned)
        cleaned = re.sub(r'\s*```$', '', cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        m = re.search(r'\{[\s\S]*\}', cleaned)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    return {"violations": []}


def _discover_gemini_models(api_key: str) -> list:
    if api_key in _MODEL_CACHE:
        return _MODEL_CACHE[api_key]
    preferred = ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-2.5-flash"]
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        live_flash = []
        for m in data.get("models", []):
            name = m.get("name", "").replace("models/", "")
            methods = m.get("supportedGenerationMethods", [])
            if "generateContent" not in methods:
                continue
            low = name.lower()
            if "gemini" in low and "flash" in low and not any(bad in low for bad in ("tts", "image", "audio", "live", "thinking", "2.0", "1.5")):
                live_flash.append(name)
        if live_flash:
            ordered = [p for p in preferred if p in live_flash]
            for name in sorted(live_flash, reverse=True):
                if name not in ordered:
                    ordered.append(name)
            _MODEL_CACHE[api_key] = ordered
            return ordered
    except Exception:
        pass
    return preferred


def _call_gemini(parts: list, api_key: str, preferred_model: str = "") -> dict:
    models = [preferred_model] if preferred_model else []
    for m in _discover_gemini_models(api_key):
        if m not in models:
            models.append(m)

    payload = json.dumps({
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json"
        }
    }).encode("utf-8")

    last_err = None
    for m_name in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{m_name}:generateContent?key={api_key}"
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                return _extract_json_from_text(text)
            except urllib.error.HTTPError as e:
                last_err = e
                if e.code in (429, 503):
                    time.sleep(2 * (attempt + 1))
                    continue
                break
            except Exception as e:
                last_err = e
                break
    return {"violations": [], "error": str(last_err) if last_err else "API call failed"}


def _heuristic_post_checks(posts: list, section: str) -> list:
    """Fast local checks for obvious file-host video dumps and click-to-pay links."""
    findings = []
    is_collection = section == "Pics-Collection"

    for post in posts:
        pid = post.get("post_id", "")
        text = post.get("text", "") or ""
        low = text.lower()
        links = post.get("links", []) or []
        link_urls = [l.get("url", "").lower() for l in links]

        # 1. Click-to-pay check (not flagged in Pics-Collection)
        if not is_collection:
            matched_ppc = [u for u in link_urls if any(d in u for d in PAY_PER_CLICK_DOMAINS)]
            pay_phrase = re.search(r'\b(dm for paid|pay to unlock|paid group|upi|paytm|gpay|phonepe|click to pay)\b', low)
            if matched_ppc or pay_phrase:
                findings.append({
                    "post_id": pid,
                    "action": "Move to Trash",
                    "rule_violated": "Click-to-Pay / Pay-per-Click Post",
                    "original_text": matched_ppc[0] if matched_ppc else pay_phrase.group(0),
                    "english_translation": matched_ppc[0] if matched_ppc else pay_phrase.group(0),
                    "reason": f"Pay-per-click / paid unlock content is not allowed in {section}."
                })
                continue

        # 2. File-host video/collection post in Pics-Adult / Pics-Xclusive
        if section in ("Pics-Adult", "Pics-Xclusive"):
            has_video_meta = (
                bool(re.search(r'\b(mp4|mkv|avi|wmv|mov)\b', low))
                and bool(re.search(r'\b(mb|gb|resolution|duration|1080p|720p|4k|\d{3,4}x\d{3,4})\b', low))
            )
            matched_fh = [u for u in link_urls if any(d in u for d in FILE_HOST_DOMAINS)]
            if has_video_meta and (matched_fh or link_urls):
                findings.append({
                    "post_id": pid,
                    "action": "Move to Pics-Collection",
                    "rule_violated": "File-Host Video/Collection Post in Pics-Adult",
                    "original_text": text[:200],
                    "english_translation": text[:200],
                    "reason": "Post contains video file metadata (format/size/resolution/duration) with download links; move to Pics-Collection."
                })
    return findings


def _fetch_image_b64(url: str) -> tuple[str, str] | tuple[None, None]:
    """Downloads an image URL and returns (base64_str, mime_type). Skips data: URIs and tiny placeholders."""
    if not url or url.strip().lower().startswith("data:"):
        return None, None
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                "Referer": "https://xforum.live/"
            }
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            ctype = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip().lower()
            if not ctype.startswith("image/"):
                return None, None
            raw = resp.read(6 * 1024 * 1024)  # 6 MB cap per image
            # Skip tiny 1x1 tracking pixels / lazy-load placeholders / small icons (< 2.5 KB)
            if not raw or len(raw) < 2500:
                return None, None
            return base64.b64encode(raw).decode("ascii"), ctype
    except Exception:
        return None, None


def _reverse_image_search_serpapi(image_url: str, serpapi_key: str) -> list:
    """Uses SerpApi Google Lens (exact_matches only) to check if the exact image was posted elsewhere online."""
    if not serpapi_key or not image_url or image_url.strip().lower().startswith("data:"):
        return []
    try:
        params = urllib.parse.urlencode({
            "engine": "google_lens",
            "url": image_url,
            "type": "exact_matches",
            "api_key": serpapi_key
        })
        req = urllib.request.Request(f"https://serpapi.com/search.json?{params}", method="GET")
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        matches = []
        for item in data.get("exact_matches", [])[:8]:
            link = item.get("link", "")
            title = item.get("title", "")
            if link and "xforum.live" not in link.lower():
                matches.append({"title": title, "link": link})
        return matches
    except Exception:
        return []


def run_media_agent(
    thread_data: dict,
    section_override: str = "",
    api_key: str = "demo-mode",
    model_name: str = "",
    serpapi_key: str = "",
    run_xclusive_check: bool = False,
    xclusive_sample_limit: int = 10,
    max_images_to_scan: int = 60,
    progress_callback=None
) -> dict:
    """Runs full moderation on a collected Media Thread JSON payload."""
    section = section_override or thread_data.get("section") or "Pics-Adult"
    posts = thread_data.get("posts", []) or []
    post_map = {p.get("post_id", ""): p for p in posts}
    thread_starter = (thread_data.get("thread_starter") or "").strip()

    # Only include pictures posted by the Thread Starter (ignore viewer comment pictures)
    ts_image_items = []
    for p in posts:
        author = (p.get("author") or "").strip()
        if thread_starter and thread_starter.lower() != "unknown" and author.lower() != thread_starter.lower():
            continue
        for img_url in p.get("image_urls", []):
            if img_url and not img_url.strip().lower().startswith("data:"):
                ts_image_items.append({"post_id": p.get("post_id"), "url": img_url})

    total_images = len(ts_image_items)
    all_violations = []
    seen_keys = set()

    def _add_violation(v: dict):
        pid = v.get("post_id", "")
        p_info = post_map.get(pid, {})
        key = (pid, v.get("rule_violated", ""), v.get("image_url", ""), v.get("original_text", "")[:40])
        if key in seen_keys:
            return
        seen_keys.add(key)
        v["page"] = p_info.get("page", "?")
        v["post_num"] = p_info.get("post_num", "?")
        v["author"] = p_info.get("author", "Unknown")
        v["post_url"] = p_info.get("post_url", "")
        v["badge"] = ACTION_BADGES.get(v.get("action", ""), "🔴 Rule Breakage (Delete / Warn)")
        all_violations.append(v)

    # 1. Fast heuristic checks for Click-to-Pay & File-Host dumps
    if progress_callback:
        progress_callback(0.1, "Checking links and file-host patterns...")
    for v in _heuristic_post_checks(posts, section):
        _add_violation(v)

    # 2. AI Text & Link Review (batched 10 posts per call)
    text_posts = [p for p in posts if (p.get("text") or "").strip() or (p.get("links") or [])]
    if api_key and api_key != "demo-mode" and text_posts:
        batch_size = 10
        total_batches = (len(text_posts) + batch_size - 1) // batch_size
        for b_idx in range(total_batches):
            if progress_callback:
                pct = 0.15 + 0.30 * (b_idx / max(1, total_batches))
                progress_callback(pct, f"Reviewing post text & links (batch {b_idx + 1}/{total_batches})...")
            chunk = text_posts[b_idx * batch_size : (b_idx + 1) * batch_size]
            formatted_posts = []
            for p in chunk:
                link_str = ", ".join(l.get("url", "") for l in p.get("links", [])[:10])
                formatted_posts.append(
                    f"[POST post_id={p.get('post_id')} page={p.get('page')} author={p.get('author')}]\n"
                    f"TEXT: {p.get('text', '')[:1500]}\n"
                    f"LINKS: {link_str}"
                )
            prompt = MEDIA_TEXT_PROMPT.replace("{section}", section) + "\n\nPOSTS TO REVIEW:\n" + "\n---\n".join(formatted_posts)
            res = _call_gemini([{"text": prompt}], api_key=api_key, preferred_model=model_name)
            for v in res.get("violations", []):
                _add_violation(v)

    # 3. AI Image Vision Review (TS pictures only, up to max_images_to_scan images, 4 per API call)
    image_items = ts_image_items

    images_to_check = image_items[:max_images_to_scan]
    unfetched_images = []
    images_inspected_count = 0
    if api_key and api_key != "demo-mode" and images_to_check:
        img_batch_size = 4
        total_img_batches = (len(images_to_check) + img_batch_size - 1) // img_batch_size
        for b_idx in range(total_img_batches):
            if progress_callback:
                pct = 0.45 + 0.40 * (b_idx / max(1, total_img_batches))
                progress_callback(pct, f"Inspecting images with AI Vision (batch {b_idx + 1}/{total_img_batches})...")
            chunk = images_to_check[b_idx * img_batch_size : (b_idx + 1) * img_batch_size]
            parts = [{"text": MEDIA_IMAGE_PROMPT.replace("{section}", section)}]
            valid_chunk = []
            for idx, item in enumerate(chunk):
                b64, mime = _fetch_image_b64(item["url"])
                if b64:
                    parts.append({"text": f"[IMAGE index={idx} post_id={item['post_id']}]"})
                    parts.append({"inlineData": {"mimeType": mime, "data": b64}})
                    valid_chunk.append((idx, item))
                else:
                    unfetched_images.append(item["url"])
            if valid_chunk:
                images_inspected_count += len(valid_chunk)
                res = _call_gemini(parts, api_key=api_key, preferred_model=model_name)
                for v in res.get("violations", []):
                    v_idx = v.get("image_index")
                    matched_url = ""
                    for idx, item in valid_chunk:
                        if idx == v_idx:
                            matched_url = item["url"]
                            break
                    v["image_url"] = matched_url
                    _add_violation(v)

    # 4. Pics-Xclusive Reverse Image Search (only when requested + 30+ images + SerpApi key present)
    xclusive_checked = 0
    if section == "Pics-Xclusive" and run_xclusive_check and serpapi_key and total_images >= 30:
        sample = image_items[:xclusive_sample_limit]
        for s_idx, item in enumerate(sample):
            if progress_callback:
                pct = 0.85 + 0.14 * (s_idx / max(1, len(sample)))
                progress_callback(pct, f"Checking Xclusive exclusivity online ({s_idx + 1}/{len(sample)})...")
            xclusive_checked += 1
            matches = _reverse_image_search_serpapi(item["url"], serpapi_key)
            if matches:
                top_links = ", ".join(m["link"] for m in matches[:3])
                _add_violation({
                    "post_id": item["post_id"],
                    "action": "Not Exclusive (Posted Online Before)",
                    "rule_violated": "Not Exclusive (Found on Internet)",
                    "image_url": item["url"],
                    "original_text": top_links,
                    "english_translation": top_links,
                    "reason": f"Image found on external website(s): {top_links}"
                })

    if progress_callback:
        progress_callback(1.0, "Review complete!")

    return {
        "title": thread_data.get("title", "Unknown Thread"),
        "thread_link": thread_data.get("thread_link", ""),
        "section": section,
        "thread_starter": thread_data.get("thread_starter", "Unknown"),
        "total_pages": thread_data.get("total_pages", 1),
        "scanned_range": f"{thread_data.get('start_page', 1)}–{thread_data.get('end_page', 1)}",
        "posts_scanned": len(posts),
        "total_images": total_images,
        "images_inspected": images_inspected_count,
        "unfetched_images": len(unfetched_images),
        "xclusive_checked": xclusive_checked,
        "violations": all_violations
    }
