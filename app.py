import hashlib
import importlib
import json
import streamlit as st
import agent
import review_log

importlib.reload(agent)
importlib.reload(review_log)

from agent import run_media_agent
from review_log import append_media_entry, load_media_log

st.set_page_config(
    page_title="XForum Media Section Moderation Agent",
    page_icon="🛡️",
    layout="wide"
)

api_key = st.secrets.get("AI_API_KEY", "demo-mode")
model_name = st.secrets.get("AI_MODEL", "")
github_token = st.secrets.get("GITHUB_TOKEN", "")
serpapi_key = st.secrets.get("SERPAPI_KEY", "")

current_view = st.query_params.get("view", "review")

nav_col1, nav_col2, _ = st.columns([1.5, 1.8, 5])
with nav_col1:
    if st.button("🛡️ Media Rule Review", use_container_width=True, type=("primary" if current_view != "log" else "secondary")):
        st.query_params["view"] = "review"
        st.rerun()
with nav_col2:
    if st.button("📒 Reviewed Media Log", use_container_width=True, type=("primary" if current_view == "log" else "secondary")):
        st.query_params["view"] = "log"
        st.rerun()

def render_violation_cards(violations: list):
    """Renders detailed infraction cards consistently in both live review and saved report views."""
    if not violations:
        st.success("✅ **No violations found in this scanned batch!**")
        return
    st.subheader(f"🚨 Flashed Issues ({len(violations)})")
    for idx, v in enumerate(violations, 1):
        badge = v.get("badge", "🔴 Rule Breakage (Delete / Warn)")
        page = v.get("page", "?")
        post_num = v.get("post_num", "?")
        author = v.get("author", "Unknown")
        post_url = v.get("post_url", "")
        rule = v.get("rule_violated", "Rule Violation")
        reason = v.get("reason", "")

        with st.container(border=True):
            header_link = f"[Jump to Post {post_num}]({post_url})" if post_url else f"Post {post_num}"
            st.markdown(f"**#{idx} — {badge}** | **Page {page}** | {header_link} | **User:** `{author}`")
            st.markdown(f"**Rule:** {rule}")
            st.markdown(f"**Reason:** {reason}")
            if v.get("image_url"):
                st.markdown(f"**Image URL:** `{v['image_url']}`")
            if v.get("original_text"):
                st.code(v["original_text"], language=None)


if current_view == "report":
    sr_param = st.query_params.get("sr", "")
    if st.button("⬅️ Back to Reviewed Media Log"):
        st.query_params.clear()
        st.query_params["view"] = "log"
        st.rerun()

    entries = load_media_log(github_token)
    match = None
    for item in entries:
        if str(item.get("sr_no", "")) == str(sr_param):
            match = item
            break

    if not match:
        st.error(f"Could not find saved report for Sr. No `{sr_param}`.")
        st.stop()

    st.title(f"📄 Saved Media Report #{match.get('sr_no', '')}")
    t_link = str(match.get("thread_link", "")).strip()
    t_title = match.get("title", "Untitled Thread")
    title_md = f"[{t_title}]({t_link})" if t_link else t_title
    st.markdown(
        f"**Thread:** {title_md} | **Section:** `{match.get('section', '')}` | "
        f"**Thread Starter:** `{match.get('ts_name', 'Unknown')}` | "
        f"**Pages Scanned:** {match.get('pages_scanned', '')} | "
        f"**Reviewed:** {match.get('review_date', '')}"
    )

    stats = match.get("stats") or {}
    saved_violations = match.get("violations") or []
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Posts Scanned", stats.get("posts_scanned", "—"))
    m2.metric("TS Images Inspected", f"{stats.get('images_inspected', '—')} / {stats.get('total_images', '—')}")
    m3.metric("Violations Flashed", len(saved_violations))
    m4.metric("Xclusive Checked", stats.get("xclusive_checked", 0))

    st.markdown("---")
    if "violations" not in match:
        st.info("This older log entry was saved before full report archiving was enabled. Summary: " + str(match.get("violation_summary", "")))
    else:
        render_violation_cards(saved_violations)
    st.stop()


if current_view == "log":
    st.title("📒 Reviewed Media Log")
    st.markdown("**Sequential record of all Media threads reviewed. Click any Thread Title to open it on XForum, or click `View Report` to see the complete infractions.**")

    if st.button("🔄 Refresh Log"):
        st.rerun()

    entries = load_media_log(github_token)
    if not entries:
        st.info("No Media threads have been reviewed yet. Upload a scanned thread JSON on the Media Rule Review tab to log your first review.")
    else:
        table_md = "| Sr. No | Thread Link | Section | TS Name | Pages Scanned | Summary / Actions | Full Report | Review Date |\n"
        table_md += "| :---: | :--- | :--- | :--- | :---: | :--- | :---: | :--- |\n"
        for item in entries:
            sr_no = item.get("sr_no", "")
            raw_title = str(item.get("title", "Untitled Thread")).replace("|", "/").replace("[", "(").replace("]", ")")
            link = str(item.get("thread_link", "")).strip()
            sec = str(item.get("section", "Pics-Adult")).replace("|", "/")
            ts_name = str(item.get("ts_name", "Unknown")).replace("|", "/")
            pages = str(item.get("pages_scanned", "1")).replace("|", "/")
            summary = str(item.get("violation_summary", "Clean")).replace("|", "/")
            rev_date = str(item.get("review_date", "")).replace("|", "/")
            cell = f"[{raw_title}]({link})" if link else raw_title
            v_count = len(item.get("violations", [])) if "violations" in item else None
            report_label = f"📄 View ({v_count})" if v_count is not None else "📄 Summary"
            report_cell = f"[{report_label}](?view=report&sr={sr_no})"
            table_md += f"| {sr_no} | {cell} | {sec} | {ts_name} | {pages} | {summary} | {report_cell} | {rev_date} |\n"
        st.markdown(table_md)

    st.markdown("---")
    st.caption("XForum Media Section Moderation Agent")
    st.stop()

# ---------------- MAIN MEDIA RULE REVIEW VIEW ----------------
st.title("🛡️ XForum Media Section Moderation Agent")
st.markdown("**Checks Picture Threads (`Pics-Adult`, `Pics-Xclusive`, `Pics-Glam`, `Pics-Collection`) for Rule Breakage, File-Host posts, Click-to-Pay posts, and Xclusive Internet Exclusivity.**")

if not api_key or api_key == "demo-mode":
    st.warning("⚠️ **Offline Fallback Mode Active:** Add your Google Gemini API key (`AI_API_KEY`) in Streamlit Secrets for AI Vision + Indian-language text moderation.")
else:
    st.success("🟢 **Context-Aware AI Vision & Text Connected.**")

uploaded_file = st.file_uploader(
    "📂 Upload the `.json` file exported by the XForum Media Thread Saver Chrome Extension:",
    type=["json"]
)

if uploaded_file is not None:
    try:
        thread_data = json.loads(uploaded_file.read().decode("utf-8", errors="replace"))
    except Exception as e:
        st.error(f"Could not read JSON file: {e}")
        st.stop()

    detected_sec = thread_data.get("section", "Pics-Adult")
    posts = thread_data.get("posts", [])
    total_imgs = sum(len(p.get("image_urls", [])) for p in posts)

    st.info(
        f"**Thread:** {thread_data.get('title', 'Unknown')} | "
        f"**Detected Section:** `{detected_sec}` | "
        f"**Pages Scanned:** {thread_data.get('start_page', 1)}–{thread_data.get('end_page', 1)} (of {thread_data.get('total_pages', 1)}) | "
        f"**Posts:** {len(posts)} | **Images Found:** {total_imgs}"
    )

    col1, col2, col3 = st.columns(3)
    with col1:
        section_options = ["Pics-Adult", "Pics-Xclusive", "Pics-Glam", "Pics-Collection"]
        default_idx = section_options.index(detected_sec) if detected_sec in section_options else 0
        selected_section = st.selectbox("Confirm Section Rules to Apply:", section_options, index=default_idx)
    with col2:
        max_images = st.number_input("Max Images to Inspect (AI Vision):", min_value=5, max_value=300, value=60, step=10)
    with col3:
        run_xclusive = False
        xclusive_sample = 10
        if selected_section == "Pics-Xclusive":
            if total_imgs < 30:
                st.caption(f"ℹ️ Thread has {total_imgs} images (Sticky policy requires 30+ images for Xclusive check).")
            elif not serpapi_key:
                st.caption("ℹ️ Add free `SERPAPI_KEY` in Secrets to enable Reverse Image Search.")
            else:
                run_xclusive = st.checkbox("🔍 Check Internet Exclusivity (30+ Pics)", value=True)
                xclusive_sample = st.number_input("Sample images for Reverse Search:", min_value=3, max_value=30, value=10)

    if "media_cache" not in st.session_state:
        st.session_state["media_cache"] = {}
    if "media_logged" not in st.session_state:
        st.session_state["media_logged"] = set()

    if st.button("🚀 Run Media Rule Review", type="primary"):
        cache_key = hashlib.sha256(
            f"{thread_data.get('thread_link')}|{selected_section}|{len(posts)}|{max_images}|{run_xclusive}|{xclusive_sample}".encode()
        ).hexdigest()

        if cache_key in st.session_state["media_cache"]:
            results = st.session_state["media_cache"][cache_key]
        else:
            progress = st.progress(0.0, text="Starting Media moderation...")

            def on_progress(pct, msg):
                progress.progress(min(1.0, max(0.0, pct)), text=msg)

            results = run_media_agent(
                thread_data=thread_data,
                section_override=selected_section,
                api_key=api_key,
                model_name=model_name,
                serpapi_key=serpapi_key,
                run_xclusive_check=run_xclusive,
                xclusive_sample_limit=int(xclusive_sample),
                max_images_to_scan=int(max_images),
                progress_callback=on_progress
            )
            st.session_state["media_cache"][cache_key] = results

        violations = results.get("violations", [])

        # Log to Reviewed Media Log once per scan
        if cache_key not in st.session_state["media_logged"]:
            if not violations:
                summary_str = "✅ Clean (No violations)"
            else:
                counts = {}
                for v in violations:
                    b = v.get("badge", "Violation")
                    counts[b] = counts.get(b, 0) + 1
                summary_str = ", ".join(f"{k}: {val}" for k, val in counts.items())

            append_media_entry(
                title=results["title"],
                thread_link=results["thread_link"],
                section=results["section"],
                ts_name=results["thread_starter"],
                pages_scanned=results["scanned_range"],
                violation_summary=summary_str,
                github_token=github_token,
                violations=violations,
                stats={
                    "posts_scanned": results["posts_scanned"],
                    "images_inspected": results["images_inspected"],
                    "total_images": results["total_images"],
                    "unfetched_images": results["unfetched_images"],
                    "xclusive_checked": results["xclusive_checked"]
                }
            )
            st.session_state["media_logged"].add(cache_key)

        st.markdown("---")
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Posts Scanned", results["posts_scanned"])
        m2.metric("TS Images Inspected", f"{results['images_inspected']} / {results['total_images']}")
        m3.metric("Violations Flashed", len(violations))
        m4.metric("Unfetched Images", results["unfetched_images"])

        render_violation_cards(violations)
