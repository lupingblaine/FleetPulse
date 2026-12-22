"""A local LangGraph workflow with an explicit approval interrupt."""
from collections import Counter
from contextlib import closing
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from fleet import alerts, connect, health, history


class Case(TypedDict, total=False):
    trailer: str
    step: int
    report: str
    approved: bool
    order_id: int


def report(rows):
    current = rows[-1]
    codes = Counter(r["fault"] for r in rows if r["fault"])
    faults = ", ".join(f"{code} in {n} readings" for code, n in sorted(codes.items()))
    findings = ", ".join(label for _, label in alerts(current)) or "No active alerts"
    actions = []
    if current["temp"] >= 45 or current["fault"] == "T204":
        actions.append("Request a cooling system inspection and temperature sensor check.")
    if current["soc"] < 20:
        actions.append("Review charging history and verify the reported battery level.")
    if current["fault"]:
        actions.append(f"Have maintenance review active code {current['fault']}.")
    if not actions:
        actions.append("Continue monitoring." if not codes else "Review cleared faults for recurrence.")
    return (
        f"**{current['trailer']} · {health(current)}**  \n"
        f"{current['city']} · {current['ts'][:16].replace('T', ' ')} UTC  \n\n"
        f"**Findings**  \n{findings}.  \n\n"
        f"**Telemetry**  \nSOC {current['soc']:.1f}% "
        f"({current['soc'] - rows[0]['soc']:+.1f} percentage points across {len(rows)} samples). "
        f"Temperature {current['temp']:.1f} °C, peak {max(r['temp'] for r in rows):.1f} °C.  \n\n"
        f"**Fault history**  \n{faults or 'No codes recorded in this window'}.  \n\n"
        f"**Suggested work**  \n{' '.join(actions)}"
    )


def build_agent(path=None):
    def diagnose(state):
        with closing(connect(path)) as db:
            rows = history(db, state["trailer"])
        return {"step": rows[-1]["step"], "report": report(rows)}

    def review(state):
        return {"approved": interrupt(state["report"]) is True}

    def create_order(state):
        key = (state["trailer"], state["step"])
        with closing(connect(path)) as db, db:
            db.execute("""INSERT INTO orders(trailer, step, report) VALUES (?, ?, ?)
                          ON CONFLICT(trailer, step) DO NOTHING""", (*key, state["report"]))
            order = db.execute("SELECT id FROM orders WHERE trailer=? AND step=?", key).fetchone()
        return {"order_id": order["id"]}

    graph = StateGraph(Case)
    graph.add_node("diagnose", diagnose)
    graph.add_node("review", review)
    graph.add_node("create_order", create_order)
    graph.add_edge(START, "diagnose")
    graph.add_edge("diagnose", "review")
    graph.add_conditional_edges("review", lambda s: "create_order" if s["approved"] else END)
    graph.add_edge("create_order", END)
    return graph.compile(checkpointer=InMemorySaver())
