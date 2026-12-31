import random
import time
import requests
import streamlit as st

st.set_page_config(
    page_title="CF Daily Drill",
    page_icon="🎯",
    layout="centered",
)

CF_BASE = "https://codeforces.com/api"
CORE_TAGS = [
    "implementation",
    "math",
    "greedy",
    "brute force",
    "constructive algorithms",
    "dp",
    "binary search",
    "graphs",
    "number theory",
    "two pointers",
]

# ---------- API HELPERS (Rate-limit safe) ----------
def cf_get(endpoint: str, params: dict | None = None):
    last_call = st.session_state.get("last_cf_call", 0.0)
    wait = max(0.0, 2.1 - (time.time() - last_call))
    if wait > 0:
        time.sleep(wait)
    st.session_state["last_cf_call"] = time.time()

    resp = requests.get(f"{CF_BASE}/{endpoint}", params=params, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    if data.get("status") != "OK":
        raise RuntimeError(data.get("comment", "Codeforces API error"))
    return data["result"]


@st.cache_data(ttl="1D", show_spinner="Caching Codeforces problemset...")
def load_problemset():
    result = requests.get(f"{CF_BASE}/problemset.problems", timeout=20).json()
    if result.get("status") != "OK":
        raise RuntimeError("Failed to fetch Codeforces problemset")
    problems = []
    for p in result["result"]["problems"]:
        if isinstance(p.get("rating"), int) and p.get("tags"):
            problems.append({
                "contestId": p["contestId"],
                "index": p["index"],
                "name": p["name"],
                "rating": p["rating"],
                "tags": p["tags"],
                "key": f"{p['contestId']}-{p['index']}",
                "url": f"https://codeforces.com/problemset/problem/{p['contestId']}/{p['index']}",
            })
    return problems


# ---------- ANALYSIS & DRILL ENGINE ----------
def analyze_user(user_info: dict, submissions: list, target_rating: int):
    current_rating = user_info.get("rating", 800)
    solved_set = set()
    problem_stats = {}

    # Oldest -> newest to capture first-attempt verdict accurately
    for sub in reversed(submissions):
        p = sub.get("problem", {})
        cid, idx = p.get("contestId"), p.get("index")
        if not cid or not idx:
            continue
        key = f"{cid}-{idx}"
        if key not in problem_stats:
            problem_stats[key] = {
                "tags": p.get("tags", []),
                "first_ok": None,
                "solved": False,
            }
        is_ok = sub.get("verdict") == "OK"
        if problem_stats[key]["first_ok"] is None:
            problem_stats[key]["first_ok"] = is_ok
        if is_ok:
            problem_stats[key]["solved"] = True
            solved_set.add(key)

    tag_map = {}
    for entry in problem_stats.values():
        for tag in entry["tags"]:
            t = tag_map.setdefault(tag, {"tag": tag, "attempted": 0, "solved": 0, "first_ok": 0})
            t["attempted"] += 1
            if entry["solved"]:
                t["solved"] += 1
            if entry["first_ok"]:
                t["first_ok"] += 1

    tag_stats = []
    for t in tag_map.values():
        att = t["attempted"]
        tag_stats.append({
            **t,
            "accuracy": round((t["solved"] / att) * 100) if att else 0,
            "first_try_rate": round((t["first_ok"] / att) * 100) if att else 0,
        })

    qualified = sorted(
        [t for t in tag_stats if t["attempted"] >= 3],
        key=lambda x: (x["first_try_rate"], x["accuracy"]),
    )

    weakest = qualified[0] if qualified else {
        "tag": "implementation",
        "attempted": 0,
        "solved": 0,
        "accuracy": 0,
        "first_try_rate": 0,
    }
    second_weakest = qualified[1] if len(qualified) > 1 else weakest

    blind_spot = min(
        CORE_TAGS,
        key=lambda tg: tag_map.get(tg, {}).get("attempted", 0),
    )

    return {
        "handle": user_info["handle"],
        "current_rating": current_rating,
        "target_rating": target_rating,
        "rating_gap": max(0, target_rating - current_rating),
        "solved_set": solved_set,
        "weakest": weakest,
        "second_weakest": second_weakest,
        "blind_spot": blind_spot,
    }


def round_100(val: int) -> int:
    return max(800, min(3500, int(round(val / 100.0) * 100)))


def build_drill(analysis: dict, all_problems: list, exclude_keys: set):
    base = round_100(analysis["current_rating"])
    used = set(analysis["solved_set"]) | set(exclude_keys)

    slots = [
        ("Warm-up", None, max(800, base - 100), base, "Quick confidence builder."),
        ("Core Target #1", analysis["weakest"]["tag"], base, base + 100, f"Weakest tag: {analysis['weakest']['tag']}"),
        ("Core Target #2", analysis["second_weakest"]["tag"], base, base + 100, f"2nd weak tag: {analysis['second_weakest']['tag']}"),
        ("Stretch", analysis["weakest"]["tag"], base + 100, base + 200, "+100 to +200 above current rating."),
        ("Blind Spot", analysis["blind_spot"], max(800, base - 100), base + 100, f"Low-volume core tag: {analysis['blind_spot']}"),
    ]

    drill = []
    for role, tag, lo, hi, reason in slots:
        pool = [
            p for p in all_problems
            if lo <= p["rating"] <= hi
            and (tag is None or tag in p["tags"])
            and p["key"] not in used
        ]
        if not pool and tag:
            pool = [
                p for p in all_problems
                if max(800, lo - 100) <= p["rating"] <= hi + 200
                and tag in p["tags"]
                and p["key"] not in used
            ]
        if not pool:
            pool = [p for p in all_problems if lo <= p["rating"] <= hi and p["key"] not in used]

        if pool:
            chosen = random.choice(pool)
            used.add(chosen["key"])
            drill.append({**chosen, "role": role, "reason": reason})
    return drill


# ---------- UI ----------
st.title("🎯 Codeforces Daily Drill")
st.caption("Enter your handle to find your #1 bottleneck and generate 5 targeted problems.")

with st.form("lookup_form"):
    col1, col2 = st.columns([2, 1])
    with col1:
        handle = st.text_input("Codeforces Handle", placeholder="e.g. tourist")
    with col2:
        target_rating = st.selectbox(
            "Target Rating",
            options=[800, 1000, 1200, 1400, 1600, 1900, 2100],
            index=2,
        )
    submitted = st.form_submit_button("Generate 5-Problem Drill", type="primary", use_container_width=True)

if submitted:
    if not handle.strip():
        st.error("Please enter a Codeforces handle.")
    else:
        try:
            with st.spinner("Fetching profile & submissions from Codeforces..."):
                problems = load_problemset()
                user_info = cf_get("user.info", {"handles": handle.strip()})[0]
                subs = cf_get("user.status", {"handle": handle.strip()})
                analysis = analyze_user(user_info, subs, target_rating)
                drill = build_drill(analysis, problems, set())

                st.session_state["analysis"] = analysis
                st.session_state["drill"] = drill
                st.session_state["seen_keys"] = {p["key"] for p in drill}
        except Exception as e:
            st.error(f"Could not load handle: {e}")

# ---------- RESULTS ----------
if "analysis" in st.session_state and "drill" in st.session_state:
    a = st.session_state["analysis"]
    drill = st.session_state["drill"]

    st.divider()
    st.subheader(f"Bottleneck Report — `{a['handle']}`")

    m1, m2, m3 = st.columns(3)
    m1.metric("#1 Weakest Tag", a["weakest"]["tag"], f"{a['weakest']['first_try_rate']}% 1st-try AC")
    m2.metric("Current Rating", a["current_rating"])
    m3.metric("Rating Gap", f"+{a['rating_gap']}" if a["rating_gap"] > 0 else "Goal reached!", f"Target: {a['target_rating']}")

    st.divider()
    header_col, btn_col1, btn_col2 = st.columns([2, 1, 1])
    header_col.subheader("Today's 5-Problem Drill")

    if btn_col1.button("🔄 Reroll", use_container_width=True):
        problems = load_problemset()
        new_drill = build_drill(a, problems, st.session_state.get("seen_keys", set()))
        st.session_state["drill"] = new_drill
        st.session_state["seen_keys"].update(p["key"] for p in new_drill)
        st.rerun()

    if btn_col2.button("✅ Check Status", use_container_width=True):
        try:
            with st.spinner("Checking submissions..."):
                subs = cf_get("user.status", {"handle": a["handle"]})
                for sub in subs:
                    if sub.get("verdict") == "OK":
                        p = sub.get("problem", {})
                        a["solved_set"].add(f"{p.get('contestId')}-{p.get('index')}")
        except Exception as e:
            st.error(f"Status check failed: {e}")

    for i, prob in enumerate(drill, start=1):
        solved = prob["key"] in a["solved_set"]
        status_icon = "✅" if solved else "⬜"
        with st.container(border=True):
            c_left, c_right = st.columns([4, 1])
            c_left.markdown(
                f"**{status_icon} {i}. [{prob['name']}]({prob['url']})**  \n"
                f"`{prob['role']}` · Rating **{prob['rating']}** · *{prob['reason']}*"
            )
            c_right.link_button("Solve ↗", prob["url"], use_container_width=True)

    # ---------- MONETIZATION / VALIDATION HOOK ----------
    st.divider()
    with st.container(border=True):
        st.markdown("### Want Progressive Hints & a 30-Day Roadmap?")
        st.write(
            "Stop getting stuck or spoiling full editorials. Join early access for the "
            "**800 → 1200 Breakthrough Pack** (progressive hints, counterexample patterns, and mistake tracker)."
        )
        # Replace this URL with your free Google Form / Tally link or Notion page
        st.link_button(
            "Get Early Access (50% Off)",
            "https://docs.google.com/forms/d/e/1FAIpQLSd244Pp_j2dLgBu1pEv8hd3TQK1icktzA3ec3_muutUBlcgvA/viewform?usp=publish-editor",
            type="primary",
            use_container_width=True,
        )

