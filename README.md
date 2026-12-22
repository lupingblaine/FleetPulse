# FleetPulse

A local Python demo for triaging battery and sensor alerts across 20 simulated eTrailers. All telemetry, codes, thresholds and suggested actions are fictional demo data. No API keys, model downloads or external maintenance services are required.

## Run locally

Use Python 3.12 or later. Tested with Python 3.14.5 on macOS. From the project directory run

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.address=127.0.0.1 --server.port=8527
```

Open [FleetPulse](http://127.0.0.1:8527). The first visit creates `fleet.sqlite3` and seeds 48 readings per trailer at 15-minute intervals. **Advance 15 min** appends one reading per trailer in a single transaction. The simulation clock advances only on request and can move ahead of wall time. Depot coordinates stay fixed. For a fresh demo, start the server with `FLEET_DB` set to a new SQLite file path.

## Try the workflow

1. Start with 75% fleet health. Two trailers are critical and three have warnings. Six alerts affect those five trailers. Search and status filters apply to the trailer table. The alert feed and summary always cover the full fleet.
2. Open **ET-007** from the table or alert feed. Compare its temperature rise with the cooling fan code and earlier sensor timeouts.
3. Choose **Generate diagnostic report**. Review the latest values, change in state of charge (SOC), peak temperature, fault counts and suggested work. A fault count represents readings containing that code, so a persistent fault can appear multiple times.
4. Choose **Decline** and verify the work-order list stays unchanged. Generate again and choose **Approve & create**. Expand the order to read the approved snapshot. Repeated approvals for the same trailer and sample return the existing order.
5. Return to the overview and advance the simulation. Previously approved reports remain unchanged.

## Architecture

```mermaid
flowchart LR
    S[Python simulator] --> R[(SQLite readings)]
    R --> D[Deterministic rules]
    D --> U[Streamlit overview and drill-down]
    U -->|Generate| A[LangGraph diagnose]
    R -->|Latest 48 samples| A
    D --> A
    A --> H{Human review}
    H -->|Decline| E[End without writing]
    H -->|Approve| W[Create order]
    W --> O[(SQLite orders)]
    O --> U
```

The diagram follows a sample from the simulator through triage to a reviewed order. `fleet.py` generates SOC, temperature, optional fault code, city and coordinates. It stores each reading under a trailer ID and simulation step. `app.py` uses the latest fleet snapshot for the overview and the last 48 readings for trailer charts. All timestamps are UTC.

The LangGraph agent in `diagnostics.py` builds a deterministic report locally using the same rules and the selected trailer's history. A LangGraph interrupt pauses the graph with the report in memory. The Streamlit review buttons resume that thread. Only a boolean approval routes to the SQLite write node. The unique trailer and step pair prevents duplicate orders. The order records the reviewed report and actual creation time. Pending reviews are session-local and may be lost on reload. Approved orders survive restarts. This single-user demo has no identity checks or external dispatch.

## Anomaly rules

| Signal | Warning | Critical |
| --- | --- | --- |
| Battery SOC | 10% to below 20% | Below 10% |
| Temperature | 45 °C to below 55 °C | 55 °C or above |
| Active fault | T204 cooling fan, C303 sensor timeout, unknown code | B101 battery isolation |

A trailer inherits its highest active severity. Every matching rule contributes a separate alert. Fleet health is the percentage of trailers with zero active alerts. Cleared codes contribute to history only.

## Tests

```sh
python -m unittest discover -s tests -v
```

Tests cover exact rule boundaries, unknown and simultaneous faults, seed and advance behavior, report history, approval and rejection, duplicate prevention and Streamlit interactions. They use temporary SQLite files.
