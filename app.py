from collections import Counter
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pandas as pd
import streamlit as st
from langgraph.types import Command

from diagnostics import build_agent
from fleet import LEVELS, advance, alerts, connect, fleet, health, history

st.set_page_config(page_title="FleetPulse • Diagnostics", layout="wide")
st.html(Path(__file__).with_name("style.css"))
st.html("""
<div class="bar">
 <div class="brand"><svg class="logo" width="36" height="36" viewBox="0 0 24 24">
 <path d="M1 13H6L10 4L14 20L18 10L20 13H23" stroke="white" stroke-width="2.3"
 stroke-linecap="round" stroke-linejoin="round" fill="none"/></svg>FleetPulse
 <span class="sub">eTrailer diagnostics</span></div>
 <span class="badge Healthy"><i class="dot"></i>Simulation</span>
</div>""")


def badge(level):
    return f'<span class="badge {level}"><i class="dot"></i>{level}</span>'


def metrics(items):
    tiles = ""
    for label, value, footer in items:
        tiles += f'<div class="tile"><div class="small">{label}</div><div class="num">{value}</div>{footer}</div>'
    st.html(f'<div class="metricrow">{tiles}</div>')


def table_row(r):
    level = health(r)
    soc = r["soc"]
    charge = "Critical" if soc < 10 else "Warning" if soc < 20 else "Healthy"
    return f"""
    <a class="grid row" target="_self" href="?trailer={r['trailer']}">
      <b>{r['trailer']}</b><div>{badge(level)}</div>
      <span><span class="battery {charge}"><i style="width:{soc}%"></i></span>{soc:.1f}%</span>
      <span>{r['temp']:.1f} °C</span><span>{r['city']}</span><span>›</span>
    </a>"""


def overview(db, rows):
    title, action = st.columns([4, 1], vertical_alignment="center")
    title.html(f"""<div class="title">Fleet overview</div>
       <div class="small">Latest sample &nbsp; · &nbsp; {rows[0]['ts'][:16].replace('T',' ')} UTC</div>""")
    if action.button("Advance 15 min", icon=":material/fast_forward:", width="stretch", type="primary"):
        advance(db)
        st.rerun()
    counts = Counter(map(health, rows))
    total = len(rows)
    mean = sum(r["soc"] for r in rows) / total
    metrics([
        ("Fleet health", f"{counts['Healthy']/total:.0%}",
         '<div class="track">' + "".join(
             f'<i class="{s}" style="width:{counts[s]*100/total}%"></i>' for s in reversed(LEVELS)
         ) + "</div>"),
        ("Average SOC", f"{mean:.1f}%", f'<div class="small">{total} trailers reporting</div>'),
        *[(badge(s), counts[s], '<div class="small">Affected trailers</div>') for s in LEVELS[:2]],
    ])
    left, right = st.columns([2.35, 1], gap="medium")
    with left:
        status, search = st.columns([1, 1.5])
        selected = status.selectbox("Health", ["All statuses", *LEVELS], label_visibility="collapsed")
        query = search.text_input("Search", placeholder="Search trailer or city", label_visibility="collapsed")
        shown = [r for r in rows if selected in ("All statuses", health(r))
                 and query.lower().strip() in (r["trailer"] + " " + r["city"]).lower()]
        body = "".join(map(table_row, shown)) or '<div class="line">No matching trailers</div>'
        st.html(f"""<div class="panel"><div class="line"><span class="heading">Trailers</span>
          <span class="small">{len(shown)} of {total}</span></div><div class="scroll">
          <div class="grid labels"><span>Trailer</span><span>Status</span><span>Battery SOC</span>
          <span>Temp.</span><span>Location</span></div>{body}</div></div>""")
    with right:
        issues = sorted([(level, label, r) for r in rows for level, label in alerts(r)],
                        key=lambda x: LEVELS.index(x[0]))
        feed = ""
        for level, label, r in issues:
            value = {"Low charge": f"{r['soc']}%", "High temperature": f"{r['temp']} °C"}.get(label, "")
            feed += f"""<a class="issue" href="?trailer={r['trailer']}" target="_self">
                <div class="line"><b>{r['trailer']} &nbsp; ›</b>{badge(level)}</div>
                <div>{label} &nbsp; {value}</div><div class="small">{r['city']}</div></a>"""
        st.html(f"""<div class="panel"><div class="line"><span class="heading">Active alerts</span>
          <span class="small">{len(issues)} fleet-wide</span></div>{feed}</div>""")


def diagnostic_panel(trailer):
    if st.button("Generate diagnostic report", type="primary", icon=":material/clinical_notes:"):
        agent = build_agent()
        config = {"configurable": {"thread_id": uuid4().hex}}
        result = agent.invoke({"trailer": trailer}, config)
        st.session_state.case = (agent, config, result)
    if "case" not in st.session_state:
        return
    agent, config, result = st.session_state.case
    if result["trailer"] != trailer:
        return
    with st.container(border=True):
        st.markdown(result["report"])
        if "__interrupt__" in result:
            st.info("Review this snapshot before creating a local work order.")
            yes, no = st.columns(2)
            approve = yes.button("Approve & create", type="primary")
            reject = no.button("Decline")
            if approve or reject:
                result = agent.invoke(Command(resume=approve), config)
                st.session_state.case = (agent, config, result)
                st.rerun()
        elif "order_id" in result:
            st.success(f"Work order #{result['order_id']} on file for this sample.")
        else:
            st.info("Declined. No work order created.")


def detail(db, trailer):
    rows = history(db, trailer)
    r = rows[-1]
    st.html(f"""<a href="?" target="_self">← Fleet overview</a>
        <div class="title">{trailer} {badge(health(r))}</div>
        <div class="small">{r['city']} · {r['lat']}, {r['lon']} · {r['ts'][:16].replace('T',' ')} UTC</div>""")
    metrics([("Battery SOC", f"{r['soc']}%", ""), ("Temperature", f"{r['temp']} °C", ""),
             ("Active code", r["fault"] or "—", ""), ("Active alerts", len(alerts(r)), "")])
    charts, review = st.columns([1.45, 1])
    with charts:
        st.subheader("Telemetry history")
        frame = pd.DataFrame(rows)
        frame["UTC"] = pd.to_datetime(frame.ts)
        for key, title, color in [("soc", "Battery SOC (%)", "#008677"), ("temp", "Temperature (°C)", "#d77628")]:
            st.caption(title)
            st.line_chart(frame, x="UTC", y=key, color=color, height=175)
        st.subheader("Fault history")
        faults = frame[frame.fault != ""][["UTC", "fault"]].iloc[::-1]
        if faults.empty:
            st.caption("No faults in the last 48 samples.")
        else:
            st.dataframe(faults, hide_index=True)
    with review:
        st.subheader("Diagnostics")
        for level, label in alerts(r):
            (st.error if level == "Critical" else st.warning)(label)
        diagnostic_panel(trailer)


def main(db):
    rows = fleet(db)
    trailer = st.query_params.get("trailer")
    if trailer in {r["trailer"] for r in rows}:
        detail(db, trailer)
        orders = db.execute("SELECT * FROM orders WHERE trailer=? ORDER BY id DESC", (trailer,))
    else:
        overview(db, rows)
        orders = db.execute("SELECT * FROM orders ORDER BY id DESC")
    st.subheader("Work orders")
    orders = orders.fetchall()
    if not orders:
        st.caption("No approved work orders yet.")
    for order in orders:
        with st.expander(f"#{order['id']} · {order['trailer']} · {order['created']} UTC"):
            st.markdown(order["report"])


with closing(connect()) as database:
    main(database)
