"""
CDR Forensic Analysis Dashboard
===============================

A Streamlit application for digital-forensic examination of Call Detail
Records (CDRs) combined with cell-tower location data.

Features
--------
* Dark / light theme toggle
* Flexible CSV import (column aliases auto-detected) + built-in sample data
* Data cleaning: timestamps, phone normalisation, numeric coercion, de-dup
* Call analytics: volume, type, status, duration, cost, hourly heat-map
* Contact relationship network (ego + full graph)
* Tower mapping, interactive map, per-device movement reconstruction
* KML export for Google Earth
* Forensic timeline reconstruction
* Automated findings: late-night calls, contact bursts, impossible-speed moves
* Printable HTML case report
* Evidence package export (CSV + KML + report + manifest + SHA-256 integrity hash)
"""

from __future__ import annotations

import hashlib
import io
import math
import re
import zipfile
from collections import Counter
from datetime import datetime
from html import escape as html_escape
from xml.sax.saxutils import escape as xml_escape

import networkx as nx
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from sample_data import generate_sample_data

# ---------------------------------------------------------------------------
# Page config (must be the first Streamlit call)
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="CDR Forensic Analysis",
    page_icon="📞",
    layout="wide",
    initial_sidebar_state="expanded",
)

CANONICAL_CDR = [
    "call_id", "timestamp", "date", "time", "device_number",
    "caller_number", "receiver_number", "call_type", "duration_seconds",
    "call_status", "tower_id", "caller_tower_id", "receiver_tower_id",
    "location", "cost_usd", "imsi", "imei",
]

# Column aliases: normalised header -> canonical name
ALIASES = {
    # identifiers
    "call_id": "call_id", "callid": "call_id", "record_id": "call_id", "id": "call_id",
    # time
    "timestamp": "timestamp", "datetime": "timestamp", "call_datetime": "timestamp",
    "date_time": "timestamp", "event_time": "timestamp",
    "date": "date", "call_date": "date",
    "time": "time", "call_time": "time",
    # parties
    "caller_number": "caller_number", "caller": "caller_number", "from": "caller_number",
    "from_number": "caller_number", "a_party": "caller_number", "calling_number": "caller_number",
    "source": "caller_number",
    "receiver_number": "receiver_number", "receiver": "receiver_number", "to": "receiver_number",
    "to_number": "receiver_number", "b_party": "receiver_number", "called_number": "receiver_number",
    "destination": "receiver_number",
    "device_number": "device_number", "device": "device_number", "target_number": "device_number",
    "subject_number": "device_number", "msisdn": "device_number", "subscriber": "device_number",
    # call metadata
    "call_type": "call_type", "type": "call_type", "direction": "call_type",
    "call_direction": "call_type",
    "duration_seconds": "duration_seconds", "duration": "duration_seconds",
    "call_duration": "duration_seconds", "duration_sec": "duration_seconds",
    "call_status": "call_status", "status": "call_status", "outcome": "call_status",
    # location / towers
    "tower_id": "tower_id", "cell_id": "tower_id", "cell_tower": "tower_id",
    "tower": "tower_id", "site_id": "tower_id", "cell_site": "tower_id",
    "caller_tower_id": "caller_tower_id", "caller_cell_id": "caller_tower_id",
    "a_party_tower": "caller_tower_id",
    "receiver_tower_id": "receiver_tower_id", "receiver_cell_id": "receiver_tower_id",
    "b_party_tower": "receiver_tower_id",
    "location": "location", "city": "location", "area": "location", "region": "location",
    # misc
    "cost_usd": "cost_usd", "cost": "cost_usd", "charge": "cost_usd", "amount": "cost_usd",
    "imsi": "imsi", "imei": "imei",
    # tower master file
    "latitude": "latitude", "lat": "latitude", "y": "latitude",
    "longitude": "longitude", "lon": "longitude", "lng": "longitude",
    "long": "longitude", "x": "longitude",
    "tower_name": "tower_name", "name": "tower_name", "site_name": "tower_name",
}

# Tower master files keep City / Region as their own fields; in a CDR file the
# same names are treated as a general "location" label.
TOWER_ALIASES = {
    "city": "city", "town": "city",
    "region": "region", "state": "region", "province": "region", "country": "region",
}

DAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


# ---------------------------------------------------------------------------
# Theme
# ---------------------------------------------------------------------------
def inject_theme(dark: bool) -> None:
    if dark:
        bg, panel, text, muted, border, accent = (
            "#0e1117", "#1b1f27", "#fafafa", "#9aa4b2", "#2b313b", "#4da3ff"
        )
    else:
        bg, panel, text, muted, border, accent = (
            "#ffffff", "#f4f6fb", "#111827", "#5b6472", "#e3e8ef", "#2563eb"
        )
    st.markdown(
        f"""
        <style>
        :root {{ color-scheme: {'dark' if dark else 'light'}; }}
        .stApp {{ background-color: {bg}; color: {text}; }}
        section[data-testid="stSidebar"] {{ background-color: {panel}; }}
        [data-testid="stHeader"] {{ background: transparent; }}
        .block-container {{ padding-top: 1.2rem; }}
        h1, h2, h3, h4, h5, h6 {{ color: {text} !important; }}
        p, label, .stMarkdown {{ color: {text}; }}
        div[data-testid="stMetric"] {{
            background: {panel}; border: 1px solid {border};
            padding: 14px 16px; border-radius: 12px;
        }}
        div[data-testid="stMetricLabel"] p {{ color: {muted} !important; font-size: 0.82rem; }}
        div[data-testid="stMetricValue"] {{ color: {text} !important; }}
        /* Inputs & selects */
        div[data-baseweb="select"] > div,
        div[data-baseweb="input"] > div,
        div[data-baseweb="base-input"],
        .stTextInput input, .stNumberInput input,
        .stDateInput input, .stTextArea textarea {{
            background-color: {panel} !important;
            color: {text} !important;
            border-color: {border} !important;
        }}
        div[data-baseweb="popover"] div[data-baseweb="menu"],
        div[data-baseweb="popover"] ul {{
            background-color: {panel} !important;
            color: {text} !important;
        }}
        div[data-baseweb="popover"] li {{ color: {text} !important; }}
        span[data-baseweb="tag"] {{ background-color: {accent} !important; color: #ffffff !important; }}
        /* Buttons */
        .stButton > button, .stDownloadButton > button {{
            background-color: {panel} !important; color: {text} !important;
            border: 1px solid {border} !important; border-radius: 8px;
        }}
        .stButton > button:hover, .stDownloadButton > button:hover {{
            border-color: {accent} !important; color: {accent} !important;
        }}
        /* Tabs */
        .stTabs [data-baseweb="tab-list"] {{ gap: 4px; }}
        .stTabs [data-baseweb="tab"] {{
            background: {panel}; border: 1px solid {border};
            border-radius: 8px 8px 0 0; padding: 6px 14px; color: {text} !important;
        }}
        .stTabs [aria-selected="true"] {{ color: {accent} !important; }}
        /* Misc */
        hr {{ border-color: {border}; }}
        [data-testid="stDataFrame"] {{ border: 1px solid {border}; border-radius: 8px; }}
        a {{ color: {accent}; }}
        .forensic-note {{
            background: {panel}; border-left: 4px solid {accent};
            padding: 10px 14px; border-radius: 6px; color: {muted};
            font-size: 0.85rem;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def plot_template(dark: bool) -> str:
    return "plotly_dark" if dark else "plotly_white"


def style_fig(fig, dark: bool, height: int | None = None, legend: bool = False):
    fig.update_layout(
        template=plot_template(dark),
        margin=dict(l=10, r=10, t=45, b=10),
        showlegend=legend,
    )
    if height:
        fig.update_layout(height=height)
    return fig


# ---------------------------------------------------------------------------
# Cleaning helpers
# ---------------------------------------------------------------------------
def norm_key(value) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def canonicalize(df: pd.DataFrame, tower: bool = False) -> pd.DataFrame:
    """Rename columns to canonical names using the alias table.

    ``tower=True`` keeps City / Region as separate tower fields instead of
    folding them into the generic CDR ``location`` column.
    """
    mapping, used = {}, set()
    for col in df.columns:
        key = norm_key(col)
        target = TOWER_ALIASES.get(key) if tower else None
        target = target or ALIASES.get(key)
        if target and target not in used:
            mapping[col] = target
            used.add(target)
    return df.rename(columns=mapping)


def clean_phone(value):
    if pd.isna(value):
        return None
    s = str(value).strip()
    if s == "" or s.lower() in {"nan", "none", "null"}:
        return None
    s = re.sub(r"[^\d+]", "", s)
    if s.count("+") > 1:
        s = s.replace("+", "")
    return s or None


def clean_cdr(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Normalise a canonicalised CDR dataframe and return cleaning stats."""
    stats = {"rows_in": len(df), "duplicates": 0, "invalid_timestamps": 0}
    out = df.copy()

    # Trim strings / turn blanks into NaN.
    for col in out.columns:
        if out[col].dtype == object:
            out[col] = (
                out[col].astype(str).str.strip()
                .replace({"nan": np.nan, "None": np.nan, "NaN": np.nan, "": np.nan})
            )

    # Timestamp
    if "timestamp" in out.columns:
        out["timestamp"] = pd.to_datetime(out["timestamp"], errors="coerce")
    elif "date" in out.columns:
        if "time" in out.columns:
            out["timestamp"] = pd.to_datetime(
                out["date"].astype(str).str.strip() + " " + out["time"].astype(str).str.strip(),
                errors="coerce",
            )
        else:
            out["timestamp"] = pd.to_datetime(out["date"], errors="coerce")
    else:
        out["timestamp"] = pd.NaT
    stats["invalid_timestamps"] = int(out["timestamp"].isna().sum())

    # Numeric fields
    for col in ("duration_seconds", "cost_usd"):
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0)

    # Phone numbers
    for col in ("caller_number", "receiver_number", "device_number"):
        if col in out.columns:
            out[col] = out[col].map(clean_phone)

    # De-duplicate
    before = len(out)
    if "call_id" in out.columns:
        out = out.drop_duplicates(subset=["call_id"])
    else:
        out = out.drop_duplicates()
    stats["duplicates"] = before - len(out)
    stats["rows_out"] = len(out)

    # Derived
    if "duration_seconds" in out.columns:
        out["duration_minutes"] = (out["duration_seconds"] / 60.0).round(2)

    return out.reset_index(drop=True), stats


def clean_towers(df: pd.DataFrame) -> pd.DataFrame:
    out = canonicalize(df, tower=True).copy()
    if "latitude" not in out.columns or "longitude" not in out.columns:
        return pd.DataFrame(columns=["tower_id", "tower_name", "latitude", "longitude", "city", "region"])
    out["latitude"] = pd.to_numeric(out["latitude"], errors="coerce")
    out["longitude"] = pd.to_numeric(out["longitude"], errors="coerce")
    if "tower_id" not in out.columns:
        out["tower_id"] = out.index.astype(str)
    out["tower_id"] = out["tower_id"].astype(str).str.strip()
    if "tower_name" not in out.columns:
        out["tower_name"] = out["tower_id"]
    for col in ("city", "region"):
        if col not in out.columns:
            out[col] = ""
    out = out.dropna(subset=["latitude", "longitude"])
    return out[["tower_id", "tower_name", "latitude", "longitude", "city", "region"]].reset_index(drop=True)


def merge_tower_coords(cdr: pd.DataFrame, towers: pd.DataFrame) -> pd.DataFrame:
    if towers is None or towers.empty or "tower_id" not in cdr.columns:
        return cdr
    t = towers.rename(
        columns={
            "tower_name": "tower_name",
            "latitude": "tower_lat",
            "longitude": "tower_lon",
            "city": "tower_city",
            "region": "tower_region",
        }
    )[["tower_id", "tower_name", "tower_lat", "tower_lon", "tower_city", "tower_region"]]
    return cdr.merge(t, on="tower_id", how="left")


# ---------------------------------------------------------------------------
# Geo / movement helpers
# ---------------------------------------------------------------------------
def haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def compute_movement(df: pd.DataFrame, device: str):
    """Return (events, stays) for a device, ordered by time."""
    empty = pd.DataFrame(
        columns=["timestamp", "tower_id", "tower_name", "lat", "lon", "label", "distance_km", "gap_min"]
    )
    if df is None or df.empty or "timestamp" not in df.columns:
        return df, empty

    if "device_number" in df.columns and df["device_number"].notna().any():
        sub = df[df["device_number"] == device].copy()
    else:
        mask = pd.Series(False, index=df.index)
        if "caller_number" in df.columns:
            mask |= df["caller_number"].eq(device)
        if "receiver_number" in df.columns:
            mask |= df["receiver_number"].eq(device)
        sub = df[mask].copy()

    sub = sub.dropna(subset=["timestamp"]).sort_values("timestamp")
    if sub.empty or "tower_lat" not in sub.columns:
        return sub, empty

    pts = sub.dropna(subset=["tower_lat", "tower_lon"])
    if pts.empty:
        return sub, empty

    path = pd.DataFrame(
        {
            "timestamp": pts["timestamp"].values,
            "tower_id": pts["tower_id"].astype(str).values if "tower_id" in pts else "",
            "tower_name": pts["tower_name"].values if "tower_name" in pts else "",
            "lat": pts["tower_lat"].values,
            "lon": pts["tower_lon"].values,
        }
    )

    # Collapse consecutive calls at the same tower into "stays".
    change = (path["tower_id"] != path["tower_id"].shift()) | path["tower_id"].isna()
    stays = path[change].reset_index(drop=True)

    dists, gaps = [], []
    for i in range(len(stays)):
        if i == 0:
            dists.append(0.0)
            gaps.append(np.nan)
        else:
            dists.append(
                haversine_km(
                    stays.loc[i - 1, "lat"], stays.loc[i - 1, "lon"],
                    stays.loc[i, "lat"], stays.loc[i, "lon"],
                )
            )
            gaps.append(
                (stays.loc[i, "timestamp"] - stays.loc[i - 1, "timestamp"]).total_seconds() / 60.0
            )
    stays["distance_km"] = [round(d, 3) for d in dists]
    stays["gap_min"] = [round(g, 1) if pd.notna(g) else np.nan for g in gaps]
    stays["label"] = stays.apply(
        lambda r: f"{r['tower_name']}<br>{r['timestamp']:%Y-%m-%d %H:%M}", axis=1
    )
    return sub, stays


def build_kml(towers: pd.DataFrame, stays: pd.DataFrame, device: str, case_id: str) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<kml xmlns="http://www.opengis.net/kml/2.2">',
        "<Document>",
        f"<name>{xml_escape(str(case_id))} - {xml_escape(str(device))}</name>",
    ]
    if towers is not None and not towers.empty:
        for _, r in towers.iterrows():
            name = r.get("tower_name", r.get("tower_id", ""))
            lines += [
                "<Placemark>",
                f"<name>{xml_escape(str(name))}</name>",
                f"<description>Tower {xml_escape(str(r.get('tower_id', '')))}</description>",
                "<Point><coordinates>{},{},0</coordinates></Point>".format(
                    r["longitude"], r["latitude"]
                ),
                "</Placemark>",
            ]
    if stays is not None and len(stays) >= 2:
        coords = " ".join(f"{r['lon']},{r['lat']},0" for _, r in stays.iterrows())
        lines += [
            "<Placemark>",
            f"<name>Movement path - {xml_escape(str(device))}</name>",
            "<LineString><tessellate>1</tessellate><coordinates>"
            + coords
            + "</coordinates></LineString>",
            "</Placemark>",
        ]
    lines += ["</Document>", "</kml>"]
    return "\n".join(lines)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_zip(files: dict[str, str | bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            if isinstance(data, str):
                data = data.encode("utf-8")
            zf.writestr(name, data)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Cached loaders
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def load_sample():
    return generate_sample_data()


@st.cache_data(show_spinner=False)
def read_csv_bytes(data: bytes) -> pd.DataFrame:
    return pd.read_csv(io.BytesIO(data))


# ---------------------------------------------------------------------------
# Small data helpers
# ---------------------------------------------------------------------------
def unique_number_count(df: pd.DataFrame) -> int:
    nums = set()
    for col in ("caller_number", "receiver_number"):
        if col in df.columns:
            nums |= set(df[col].dropna().astype(str))
    return len(nums)


def contact_table(df: pd.DataFrame, top: int = 20) -> pd.DataFrame:
    if "caller_number" not in df.columns or "receiver_number" not in df.columns:
        return pd.DataFrame()
    base = df.copy()
    base["duration_seconds"] = base.get("duration_seconds", 0)
    base["cost_usd"] = base.get("cost_usd", 0)
    a = base[["caller_number", "receiver_number", "duration_seconds", "cost_usd"]]
    long = pd.concat(
        [
            a.assign(contact=a["caller_number"]),
            a.assign(contact=a["receiver_number"]),
        ],
        ignore_index=True,
    )
    long = long.dropna(subset=["contact"])
    g = long.groupby("contact").agg(
        calls=("contact", "size"),
        total_min=("duration_seconds", lambda s: round(s.sum() / 60.0, 1)),
        cost=("cost_usd", "sum"),
    )
    g["cost"] = g["cost"].round(2)
    return g.sort_values("calls", ascending=False).head(top).reset_index()


def build_graph(df: pd.DataFrame, focus: str | None, max_nodes: int) -> nx.Graph:
    edges: Counter = Counter()
    if "caller_number" not in df.columns or "receiver_number" not in df.columns:
        return nx.Graph()
    for a, b in zip(df["caller_number"], df["receiver_number"]):
        if pd.isna(a) or pd.isna(b):
            continue
        a, b = str(a), str(b)
        if a == b:
            continue
        edges[tuple(sorted((a, b)))] += 1

    if focus:
        keep = {focus}
        for (a, b) in edges:
            if focus in (a, b):
                keep.add(a)
                keep.add(b)
        selected = {k: v for k, v in edges.items() if k[0] in keep and k[1] in keep}
    else:
        strength: Counter = Counter()
        for (a, b), w in edges.items():
            strength[a] += w
            strength[b] += w
        top = {n for n, _ in strength.most_common(max_nodes)}
        selected = {k: v for k, v in edges.items() if k[0] in top and k[1] in top}

    g = nx.Graph()
    for (a, b), w in selected.items():
        g.add_edge(a, b, weight=w)
    return g


# ---------------------------------------------------------------------------
# Automated findings (anomaly detection)
# ---------------------------------------------------------------------------
def late_night_calls(df: pd.DataFrame, start_hour: int = 0, end_hour: int = 6) -> pd.DataFrame:
    """Return calls placed between ``start_hour`` and ``end_hour - 1``."""
    if "timestamp" not in df.columns or df["timestamp"].notna().sum() == 0:
        return df.iloc[0:0]
    d = df.dropna(subset=["timestamp"])
    return d[d["timestamp"].dt.hour.between(start_hour, end_hour - 1)]


def burst_contacts(df: pd.DataFrame, window_min: int = 30, min_calls: int = 5) -> pd.DataFrame:
    """Find contact pairs with an unusual number of calls in a short window."""
    cols = ["Window start", "Contact pair", "Calls in window"]
    if not {"timestamp", "caller_number", "receiver_number"}.issubset(df.columns):
        return pd.DataFrame(columns=cols)
    d = df.dropna(subset=["timestamp", "caller_number", "receiver_number"]).copy()
    if d.empty:
        return pd.DataFrame(columns=cols)
    d["pair"] = [
        " ↔ ".join(sorted((str(a), str(b))))
        for a, b in zip(d["caller_number"], d["receiver_number"])
    ]
    d["bucket"] = d["timestamp"].dt.floor(f"{window_min}min")
    g = d.groupby(["bucket", "pair"]).size().reset_index(name="Calls in window")
    g = g[g["Calls in window"] >= min_calls].rename(columns={"bucket": "Window start", "pair": "Contact pair"})
    return g.sort_values(["Calls in window", "Window start"], ascending=[False, True]).reset_index(drop=True)


def tower_churn(df: pd.DataFrame) -> pd.DataFrame:
    """Per-device tower usage summary (how often the serving tower changes)."""
    cols = ["Device", "Tower changes", "Distinct towers", "First event", "Last event"]
    if not {"device_number", "tower_id", "timestamp"}.issubset(df.columns):
        return pd.DataFrame(columns=cols)
    d = df.dropna(subset=["timestamp", "device_number"]).sort_values("timestamp")
    rows = []
    for device, grp in d.groupby("device_number", sort=True):
        towers = grp["tower_id"].dropna()
        if towers.empty:
            continue
        changes = int((towers != towers.shift()).sum()) - 1
        rows.append(
            {
                "Device": device,
                "Tower changes": max(changes, 0),
                "Distinct towers": int(towers.nunique()),
                "First event": grp["timestamp"].min(),
                "Last event": grp["timestamp"].max(),
            }
        )
    return pd.DataFrame(rows, columns=cols).sort_values("Tower changes", ascending=False).reset_index(drop=True)


def movement_anomalies(df: pd.DataFrame, threshold_kmh: float = 900.0) -> pd.DataFrame:
    """Detect consecutive tower stays that imply an impossible travel speed."""
    cols = [
        "Device", "Timestamp", "From tower", "To tower",
        "Distance (km)", "Gap (min)", "Implied speed (km/h)",
    ]
    if "tower_lat" not in df.columns or "device_number" not in df.columns:
        return pd.DataFrame(columns=cols)
    rows = []
    for device in sorted(df["device_number"].dropna().astype(str).unique()):
        _, stays = compute_movement(df, device)
        if len(stays) < 2:
            continue
        for i in range(1, len(stays)):
            gap = stays.loc[i, "gap_min"]
            dist = float(stays.loc[i, "distance_km"])
            if pd.isna(gap) or pd.isna(dist):
                continue
            speed = math.inf if gap <= 0 and dist > 0 else dist / (gap / 60.0)
            if speed > threshold_kmh:
                rows.append(
                    {
                        "Device": device,
                        "Timestamp": stays.loc[i, "timestamp"],
                        "From tower": stays.loc[i - 1, "tower_name"],
                        "To tower": stays.loc[i, "tower_name"],
                        "Distance (km)": round(dist, 2),
                        "Gap (min)": gap,
                        "Implied speed (km/h)": round(speed, 0) if math.isfinite(speed) else math.inf,
                    }
                )
    return pd.DataFrame(rows, columns=cols).sort_values("Implied speed (km/h)", ascending=False).reset_index(drop=True)


def generate_findings(
    df: pd.DataFrame,
    stats: dict,
    night: pd.DataFrame,
    bursts: pd.DataFrame,
    churn: pd.DataFrame,
    speed: pd.DataFrame,
    threshold_kmh: float = 900.0,
) -> list[str]:
    """Turn the anomaly tables into a short, human-readable findings list."""
    total = max(len(df), 1)
    findings: list[str] = []
    if not night.empty:
        findings.append(
            f"{len(night):,} calls ({len(night) / total * 100:.1f}%) occurred between "
            "00:00 and 05:59 — review for unusual late-night activity."
        )
    if not bursts.empty:
        findings.append(
            f"{len(bursts):,} high-frequency contact burst(s) detected "
            "(5 or more calls between the same pair within 30 minutes)."
        )
    if not speed.empty:
        findings.append(
            f"{len(speed):,} tower transition(s) imply a travel speed above "
            f"{threshold_kmh:,.0f} km/h — possible handover artefact, data error, "
            "or inconsistent serving-tower assignment."
        )
    if not churn.empty:
        top = churn.iloc[0]
        findings.append(
            f"Device {top['Device']} is the most mobile subject: "
            f"{int(top['Distinct towers'])} towers, {int(top['Tower changes'])} tower changes."
        )
    if stats.get("duplicates"):
        findings.append(f"{stats['duplicates']:,} duplicate record(s) were removed during cleaning.")
    if stats.get("invalid_timestamps"):
        findings.append(
            f"{stats['invalid_timestamps']:,} record(s) have invalid timestamps and could not be "
            "placed on the timeline."
        )
    if not findings:
        findings.append("No automatic anomalies were detected in the filtered records.")
    return findings


# ---------------------------------------------------------------------------
# Standalone HTML case report
# ---------------------------------------------------------------------------
REPORT_CSS = """
  :root { color-scheme: light; }
  * { box-sizing: border-box; }
  body { margin: 0; padding: 32px; background: #f4f6fb; color: #111827;
         font-family: "Segoe UI", Arial, sans-serif; font-size: 14px; line-height: 1.5; }
  .sheet { max-width: 1000px; margin: 0 auto; background: #fff; border: 1px solid #e3e8ef;
           border-radius: 14px; padding: 36px 40px; }
  h1 { margin: 0 0 4px; font-size: 26px; color: #0f172a; }
  h2 { margin: 30px 0 10px; font-size: 17px; color: #0f172a;
       border-bottom: 2px solid #e3e8ef; padding-bottom: 6px; }
  .sub { color: #5b6472; margin: 0 0 22px; }
  .meta { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 24px;
          background: #f8fafc; border: 1px solid #e3e8ef; border-radius: 10px; padding: 14px 18px; }
  .meta div span { color: #5b6472; display: inline-block; min-width: 110px; }
  .kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
  .kpi { background: #f8fafc; border: 1px solid #e3e8ef; border-radius: 10px; padding: 12px 14px; }
  .kpi .v { font-size: 20px; font-weight: 700; color: #0f172a; }
  .kpi .l { font-size: 11px; text-transform: uppercase; letter-spacing: .06em; color: #5b6472; }
  ul.findings { padding-left: 20px; }
  ul.findings li { margin: 6px 0; }
  table.data { width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 12.5px; }
  table.data th { text-align: left; background: #f1f5f9; color: #334155;
                  padding: 7px 9px; border-bottom: 1px solid #e3e8ef; }
  table.data td { padding: 6px 9px; border-bottom: 1px solid #eef2f7; }
  table.data tr:nth-child(even) td { background: #fbfcfe; }
  .muted { color: #5b6472; font-style: italic; }
  .note { background: #f8fafc; border-left: 4px solid #2563eb; padding: 10px 14px;
          border-radius: 6px; color: #475569; font-size: 12.5px; }
  .signature { margin-top: 40px; padding-top: 18px; border-top: 1px solid #e3e8ef;
               display: grid; grid-template-columns: 1fr 1fr; gap: 40px; color: #5b6472; }
  .sigline { border-bottom: 1px solid #94a3b8; height: 34px; margin-bottom: 6px; }
  @media print { body { background: #fff; padding: 0; } .sheet { border: 0; border-radius: 0; } }
"""


def df_to_html(df: pd.DataFrame, limit: int = 25) -> str:
    if df is None or df.empty:
        return "<p class='muted'>None detected.</p>"
    return df.head(limit).to_html(index=False, border=0, classes="data", escape=True)


def build_html_report(
    case_id: str,
    investigator: str,
    case_notes: str,
    df: pd.DataFrame,
    stats: dict,
    findings: list[str],
    night: pd.DataFrame,
    bursts: pd.DataFrame,
    churn: pd.DataFrame,
    speed: pd.DataFrame,
    threshold_kmh: float = 900.0,
) -> str:
    total = len(df)
    connected = int((df.get("call_status", pd.Series(dtype=str)) == "Connected").sum())
    success = connected / total * 100 if total else 0
    total_min = df.get("duration_seconds", pd.Series(dtype=float)).sum() / 60.0
    total_cost = df.get("cost_usd", pd.Series(dtype=float)).sum()
    n_contacts = unique_number_count(df)
    n_towers = df.get("tower_id", pd.Series(dtype=str)).dropna().nunique()
    if "timestamp" in df.columns and df["timestamp"].notna().any():
        first = df["timestamp"].min().strftime("%Y-%m-%d %H:%M")
        last = df["timestamp"].max().strftime("%Y-%m-%d %H:%M")
    else:
        first = last = "n/a"
    generated = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    finding_items = "".join(f"<li>{html_escape(str(f))}</li>" for f in findings)

    kpis = [
        ("Total calls", f"{total:,}"),
        ("Unique numbers", f"{n_contacts:,}"),
        ("Connected", f"{success:.1f}%"),
        ("Total duration", f"{total_min:,.0f} min"),
        ("Total cost", f"${total_cost:,.2f}"),
        ("Towers seen", f"{n_towers:,}"),
        ("Late-night calls", f"{len(night):,}"),
        ("Movement anomalies", f"{len(speed):,}"),
    ]
    kpi_html = "".join(
        f"<div class='kpi'><div class='v'>{html_escape(v)}</div><div class='l'>{html_escape(l)}</div></div>"
        for l, v in kpis
    )

    night_cols = [c for c in ("timestamp", "device_number", "caller_number", "receiver_number", "call_type", "duration_seconds", "call_status") if c in df.columns]
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html_escape(case_id)} — CDR forensic report</title>
<style>{REPORT_CSS}</style></head>
<body><div class="sheet">
  <h1>📞 CDR Forensic Analysis Report</h1>
  <p class="sub">Case {html_escape(case_id)} · generated {html_escape(generated)}</p>

  <div class="meta">
    <div><span>Case ID</span>{html_escape(case_id)}</div>
    <div><span>Investigator</span>{html_escape(investigator or 'n/a')}</div>
    <div><span>First event</span>{html_escape(first)}</div>
    <div><span>Last event</span>{html_escape(last)}</div>
    <div><span>Records analysed</span>{total:,}</div>
    <div><span>Notes</span>{html_escape(case_notes or 'n/a')}</div>
  </div>

  <h2>Executive summary</h2>
  <div class="kpis">{kpi_html}</div>

  <h2>Automated findings</h2>
  <ul class="findings">{finding_items}</ul>

  <h2>Late-night activity (00:00–05:59)</h2>
  {df_to_html(night[night_cols] if night_cols else night)}

  <h2>High-frequency contact bursts</h2>
  {df_to_html(bursts)}

  <h2>Movement anomalies (implied speed &gt; {threshold_kmh:,.0f} km/h)</h2>
  {df_to_html(speed)}

  <h2>Device tower usage</h2>
  {df_to_html(churn)}

  <h2>Data quality</h2>
  <div class="meta">
    <div><span>Rows loaded</span>{int(stats.get('rows_in', 0)):,}</div>
    <div><span>Rows after cleaning</span>{int(stats.get('rows_out', 0)):,}</div>
    <div><span>Duplicates removed</span>{int(stats.get('duplicates', 0)):,}</div>
    <div><span>Invalid timestamps</span>{int(stats.get('invalid_timestamps', 0)):,}</div>
  </div>

  <div class="signature">
    <div><div class="sigline"></div>Investigator signature</div>
    <div><div class="sigline"></div>Date</div>
  </div>
  <p class="note">This report was produced by a local, offline analysis tool. Findings are
  investigative leads, not conclusions of fact. Validate against the original evidence before use.</p>
</div></body></html>"""


# ---------------------------------------------------------------------------
# Main application
# ---------------------------------------------------------------------------
def main():
    sample_cdr, sample_towers = load_sample()

    # ---- Sidebar: theme toggle ----
    with st.sidebar:
        st.title("📞 CDR Forensics")
        st.caption("Digital-forensic call & location analysis")
        dark = st.toggle("🌙 Dark mode", value=True, help="Switch between dark and light theme")
    inject_theme(dark)

    # ---- Sidebar: data source ----
    with st.sidebar:
        st.markdown("---")
        st.subheader("🗂️ Data source")
        source = st.radio(
            "Dataset", ["Built-in sample", "Upload files"], index=0, label_visibility="collapsed"
        )
        cdr_upload = tower_upload = None
        if source == "Upload files":
            cdr_upload = st.file_uploader("CDR CSV", type=["csv"])
            tower_upload = st.file_uploader("Tower CSV (optional)", type=["csv"])

    # ---- Load & clean ----
    if source == "Upload files" and cdr_upload is not None:
        raw = read_csv_bytes(cdr_upload.getvalue())
        cdr, stats = clean_cdr(canonicalize(raw))
        if tower_upload is not None:
            towers = clean_towers(read_csv_bytes(tower_upload.getvalue()))
        else:
            towers = pd.DataFrame(
                columns=["tower_id", "tower_name", "latitude", "longitude", "city", "region"]
            )
        data_label = f"Uploaded CDR: **{cdr_upload.name}**"
    else:
        cdr, stats = clean_cdr(canonicalize(sample_cdr))
        towers = clean_towers(sample_towers)
        data_label = "Built-in sample dataset (1,260 records, 12 towers, 3 devices)"

    cdr = merge_tower_coords(cdr, towers)

    # ---- Sidebar: case info ----
    with st.sidebar:
        st.markdown("---")
        with st.expander("🗃️ Case information", expanded=False):
            case_id = st.text_input("Case ID", value="CASE-2026-001")
            investigator = st.text_input("Investigator", value="")
            case_notes = st.text_area("Notes", value="")

    # ---- Sidebar: filters ----
    filtered = cdr.copy()
    with st.sidebar:
        st.markdown("---")
        st.subheader("🔍 Filters")

        if "timestamp" in filtered.columns and filtered["timestamp"].notna().any():
            dmin = filtered["timestamp"].min().date()
            dmax = filtered["timestamp"].max().date()
            if dmin == dmax:
                chosen = st.date_input("Date", value=dmin, min_value=dmin, max_value=dmax)
                if isinstance(chosen, (list, tuple)):
                    chosen = chosen[0]
                filtered = filtered[filtered["timestamp"].dt.date == chosen]
            else:
                dr = st.date_input("Date range", value=(dmin, dmax), min_value=dmin, max_value=dmax)
                if isinstance(dr, (list, tuple)) and len(dr) == 2:
                    filtered = filtered[
                        (filtered["timestamp"].dt.date >= dr[0])
                        & (filtered["timestamp"].dt.date <= dr[1])
                    ]

        number_query = st.text_input(
            "🔎 Number lookup",
            placeholder="e.g. +15550001001",
            help=(
                "Type any phone number (full or partial). The dashboard and report will be "
                "limited to records where the number is the subject device, caller or receiver. "
                "Leave blank to include all numbers."
            ),
        )
        lookup_digits = re.sub(r"\D", "", number_query)
        if lookup_digits:
            lookup_cols = [
                c for c in ("device_number", "caller_number", "receiver_number")
                if c in filtered.columns
            ]
            if lookup_cols:
                mask = pd.Series(False, index=filtered.index)
                for col in lookup_cols:
                    mask |= filtered[col].astype(str).str.contains(lookup_digits, regex=False, na=False)
                filtered = filtered[mask]
                st.caption(f"{len(filtered):,} record(s) involve **{number_query.strip()}**")

        for col, label in (
            ("device_number", "Subject device"),
            ("call_type", "Call type"),
            ("call_status", "Call status"),
            ("location", "Location"),
        ):
            if col in filtered.columns:
                options = sorted(filtered[col].dropna().astype(str).unique().tolist())
                if options:
                    chosen = st.multiselect(label, options, default=options)
                    filtered = filtered[filtered[col].astype(str).isin(chosen)]

    st.markdown(f"## 📞 CDR Forensic Analysis")
    st.caption(data_label)
    st.markdown(
        "<div class='forensic-note'>All processing happens locally in your browser session. "
        "No data is transmitted to any external server. Use the Export tab to produce an "
        "integrity-hashed evidence package.</div>",
        unsafe_allow_html=True,
    )

    if filtered.empty:
        if number_query.strip() and lookup_digits:
            st.warning(
                f"No records in this dataset involve **{number_query.strip()}**. "
                "Check the number (try fewer digits) or upload a CDR file that contains it "
                "under **🗂️ Data source → Upload files**."
            )
        else:
            st.warning("No records match the current filters. Adjust the filters in the sidebar.")
        return

    # ---- Automated analysis (computed once per rerun) ----
    SPEED_THRESHOLD_KMH = 900.0
    night = late_night_calls(filtered)
    bursts = burst_contacts(filtered)
    churn = tower_churn(filtered)
    speed = movement_anomalies(filtered, threshold_kmh=SPEED_THRESHOLD_KMH)
    findings = generate_findings(
        filtered, stats, night, bursts, churn, speed, threshold_kmh=SPEED_THRESHOLD_KMH
    )

    # =====================================================================
    # Tabs
    # =====================================================================
    (
        tab_over, tab_calls, tab_contacts, tab_loc, tab_time,
        tab_findings, tab_quality, tab_report, tab_export,
    ) = st.tabs(
        [
            "📊 Overview",
            "📞 Call analytics",
            "🕸️ Contacts",
            "📍 Location & movement",
            "🕒 Timeline",
            "🚨 Findings",
            "🧹 Data quality",
            "📝 Report",
            "💾 Export",
        ]
    )

    # ------------------------------------------------------------------
    # Overview
    # ------------------------------------------------------------------
    with tab_over:
        total = len(filtered)
        connected = int((filtered.get("call_status", pd.Series(dtype=str)) == "Connected").sum())
        success = (connected / total * 100) if total else 0
        total_min = filtered.get("duration_seconds", pd.Series(dtype=float)).sum() / 60.0
        avg_min = filtered.get("duration_seconds", pd.Series(dtype=float)).mean() / 60.0 if total else 0
        total_cost = filtered.get("cost_usd", pd.Series(dtype=float)).sum()
        n_towers = filtered.get("tower_id", pd.Series(dtype=str)).dropna().nunique()
        n_contacts = unique_number_count(filtered)

        c = st.columns(6)
        c[0].metric("Total calls", f"{total:,}")
        c[1].metric("Unique numbers", f"{n_contacts:,}")
        c[2].metric("Connected", f"{success:.1f}%")
        c[3].metric("Total duration", f"{total_min:,.0f} min")
        c[4].metric("Avg duration", f"{avg_min:.2f} min")
        c[5].metric("Total cost", f"${total_cost:,.2f}")

        c2 = st.columns(6)
        c2[0].metric("Towers seen", f"{n_towers:,}")
        if "timestamp" in filtered.columns and filtered["timestamp"].notna().any():
            span = (filtered["timestamp"].max() - filtered["timestamp"].min()).days + 1
            c2[1].metric("Span", f"{span} days")
            c2[2].metric("First event", filtered["timestamp"].min().strftime("%Y-%m-%d"))
            c2[3].metric("Last event", filtered["timestamp"].max().strftime("%Y-%m-%d"))
        if "call_type" in filtered.columns:
            missed = int((filtered["call_type"] == "Missed").sum())
            c2[4].metric("Missed calls", f"{missed:,}")

        st.markdown("---")
        col1, col2 = st.columns(2)

        with col1:
            if "call_type" in filtered.columns:
                counts = filtered["call_type"].value_counts()
                fig = px.pie(
                    values=counts.values, names=counts.index, hole=0.45,
                    color_discrete_sequence=px.colors.qualitative.Set2,
                    title="Call type distribution",
                )
                st.plotly_chart(style_fig(fig, dark, 380, legend=True), use_container_width=True)

        with col2:
            if "call_status" in filtered.columns:
                counts = filtered["call_status"].value_counts()
                fig = px.bar(
                    x=counts.index, y=counts.values, color=counts.values,
                    color_continuous_scale="Viridis", labels={"x": "Status", "y": "Calls"},
                    title="Call status distribution",
                )
                st.plotly_chart(style_fig(fig, dark, 380), use_container_width=True)

        if "timestamp" in filtered.columns and filtered["timestamp"].notna().any():
            daily = (
                filtered.dropna(subset=["timestamp"])
                .groupby(filtered["timestamp"].dt.date)
                .size()
                .reset_index(name="Calls")
            )
            daily.columns = ["Date", "Calls"]
            fig = px.area(daily, x="Date", y="Calls", title="Daily call volume", markers=True)
            st.plotly_chart(style_fig(fig, dark, 340), use_container_width=True)

        st.markdown("### Top contacts")
        ct = contact_table(filtered, top=15)
        if not ct.empty:
            fig = px.bar(
                ct.sort_values("calls"), x="calls", y="contact", orientation="h",
                labels={"calls": "Calls", "contact": "Number"}, title="Most frequent contacts",
            )
            st.plotly_chart(style_fig(fig, dark, 420), use_container_width=True)

    # ------------------------------------------------------------------
    # Call analytics
    # ------------------------------------------------------------------
    with tab_calls:
        col1, col2 = st.columns(2)

        with col1:
            if "timestamp" in filtered.columns and filtered["timestamp"].notna().any():
                tmp = filtered.dropna(subset=["timestamp"]).copy()
                tmp["dow"] = tmp["timestamp"].dt.day_name()
                tmp["hour"] = tmp["timestamp"].dt.hour
                pivot = (
                    tmp.groupby(["dow", "hour"]).size().unstack(fill_value=0)
                    .reindex(DAY_ORDER).fillna(0)
                )
                fig = px.imshow(
                    pivot, aspect="auto", color_continuous_scale="Viridis",
                    labels=dict(x="Hour of day", y="Day", color="Calls"),
                    title="Activity heat-map (day x hour)",
                )
                st.plotly_chart(style_fig(fig, dark, 400), use_container_width=True)

        with col2:
            if "duration_minutes" in filtered.columns:
                d = filtered[filtered.get("duration_seconds", 0) > 0]
                fig = px.histogram(
                    d, x="duration_minutes", nbins=40,
                    labels={"duration_minutes": "Duration (minutes)"},
                    title="Call duration distribution (connected calls)",
                    color_discrete_sequence=["#636EFA"],
                )
                st.plotly_chart(style_fig(fig, dark, 400), use_container_width=True)

        col3, col4 = st.columns(2)

        with col3:
            if "timestamp" in filtered.columns and filtered["timestamp"].notna().any():
                tmp = filtered.dropna(subset=["timestamp"]).copy()
                tmp["hour"] = tmp["timestamp"].dt.hour
                hourly = tmp.groupby("hour").size().reset_index(name="Calls")
                fig = px.bar(
                    hourly, x="hour", y="Calls", title="Calls by hour of day",
                    color="Calls", color_continuous_scale="Blues",
                )
                st.plotly_chart(style_fig(fig, dark, 360), use_container_width=True)

        with col4:
            if "call_type" in filtered.columns and "cost_usd" in filtered.columns:
                cost = filtered.groupby("call_type")["cost_usd"].sum().reset_index()
                fig = px.bar(
                    cost, x="call_type", y="cost_usd", color="call_type",
                    color_discrete_sequence=px.colors.qualitative.Pastel,
                    labels={"cost_usd": "Total cost (USD)", "call_type": "Call type"},
                    title="Cost by call type",
                )
                st.plotly_chart(style_fig(fig, dark, 360), use_container_width=True)

        if "location" in filtered.columns:
            loc = filtered["location"].value_counts().head(12)
            fig = px.bar(
                x=loc.values, y=loc.index, orientation="h",
                labels={"x": "Calls", "y": "Location"}, title="Calls by location",
                color=loc.values, color_continuous_scale="Teal",
            )
            st.plotly_chart(style_fig(fig, dark, 360), use_container_width=True)

        st.markdown("### Top contacts detail")
        ct = contact_table(filtered, top=25)
        if not ct.empty:
            st.dataframe(ct, use_container_width=True, hide_index=True)

    # ------------------------------------------------------------------
    # Contacts
    # ------------------------------------------------------------------
    with tab_contacts:
        st.markdown("### Contact relationship network")
        if "caller_number" not in filtered.columns or "receiver_number" not in filtered.columns:
            st.info("This dataset has no caller/receiver columns to build a contact network.")
        else:
            numbers = sorted(
                set(filtered["caller_number"].dropna().astype(str))
                | set(filtered["receiver_number"].dropna().astype(str))
            )
            c1, c2 = st.columns([2, 2])
            with c1:
                focus = st.selectbox("Focus on a number (ego network)", ["All numbers"] + numbers)
            with c2:
                max_nodes = st.slider("Max nodes in full graph", 5, 80, 40)

            g = build_graph(filtered, None if focus == "All numbers" else focus, max_nodes)
            if len(g) == 0:
                st.info("Not enough relationships to draw a network.")
            else:
                pos = nx.spring_layout(g, seed=42, k=0.9 / math.sqrt(len(g)), iterations=80, weight="weight")
                strength = dict(g.degree(weight="weight"))

                edge_x, edge_y = [], []
                for u, v in g.edges():
                    x0, y0 = pos[u]
                    x1, y1 = pos[v]
                    edge_x += [x0, x1, None]
                    edge_y += [y0, y1, None]

                node_x = [pos[n][0] for n in g.nodes()]
                node_y = [pos[n][1] for n in g.nodes()]
                node_text = [f"{n}<br>Calls: {strength[n]}" for n in g.nodes()]
                node_size = [12 + min(38, strength[n] * 1.5) for n in g.nodes()]

                fig = go.Figure()
                fig.add_trace(go.Scatter(
                    x=edge_x, y=edge_y, mode="lines",
                    line=dict(width=0.8, color="rgba(120,130,150,0.5)"),
                    hoverinfo="none",
                ))
                fig.add_trace(go.Scatter(
                    x=node_x, y=node_y, mode="markers+text",
                    marker=dict(size=node_size, color=list(strength.values()),
                                colorscale="Viridis", line=dict(width=1, color="#333")),
                    text=[n[-4:] for n in g.nodes()], textposition="top center",
                    hovertext=node_text, hoverinfo="text",
                ))
                fig.update_layout(
                    template=plot_template(dark), height=560,
                    title=f"Contact graph - {len(g)} nodes, {g.number_of_edges()} links",
                    xaxis=dict(visible=False), yaxis=dict(visible=False),
                    margin=dict(l=10, r=10, t=50, b=10),
                )
                st.plotly_chart(fig, use_container_width=True)

            st.markdown("### Top contacts")
            ct = contact_table(filtered, top=50)
            if not ct.empty:
                st.dataframe(ct, use_container_width=True, hide_index=True)

    # ------------------------------------------------------------------
    # Location & movement
    # ------------------------------------------------------------------
    with tab_loc:
        if "tower_lat" not in filtered.columns or filtered["tower_lat"].notna().sum() == 0:
            st.warning(
                "No tower coordinates available. Upload a tower master CSV with "
                "`Tower_ID, Latitude, Longitude` (and optionally `Tower_Name`) to enable "
                "maps, movement analysis and KML export."
            )
        else:
            if "device_number" in filtered.columns and filtered["device_number"].notna().any():
                devices = sorted(filtered["device_number"].dropna().astype(str).unique())
            else:
                devices = sorted(
                    set(filtered.get("caller_number", pd.Series(dtype=str)).dropna().astype(str))
                    | set(filtered.get("receiver_number", pd.Series(dtype=str)).dropna().astype(str))
                )

            if not devices:
                st.info("No device/number available for movement analysis.")
            else:
                device = st.selectbox("Subject device for movement path", devices)
                events, stays = compute_movement(filtered, device)

                st.markdown("### Interactive tower & movement map")
                t = filtered.dropna(subset=["tower_lat", "tower_lon"])
                agg = (
                    t.groupby(["tower_id", "tower_name", "tower_lat", "tower_lon"], dropna=False)
                    .size().reset_index(name="calls")
                )
                style = "carto-darkmatter" if dark else "carto-positron"
                fig = px.scatter_mapbox(
                    agg, lat="tower_lat", lon="tower_lon", size="calls", color="tower_name",
                    hover_name="tower_name",
                    hover_data={"tower_id": True, "calls": True, "tower_lat": False, "tower_lon": False},
                    zoom=9.5, height=620, size_max=45, mapbox_style=style,
                    color_discrete_sequence=px.colors.qualitative.Bold,
                    title="Cell towers used in the filtered records",
                )
                if len(stays) >= 1:
                    fig.add_trace(go.Scattermapbox(
                        lat=stays["lat"], lon=stays["lon"], mode="lines+markers",
                        line=dict(width=4, color="#ff4b4b"),
                        marker=dict(size=10, color="#ff4b4b"),
                        text=stays["label"], hoverinfo="text", name="Movement path",
                    ))
                fig.update_layout(
                    margin=dict(l=0, r=0, t=45, b=0),
                    legend=dict(orientation="h", yanchor="bottom", y=1.01),
                )
                st.plotly_chart(fig, use_container_width=True)

                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Movement stops", f"{len(stays):,}")
                total_km = float(stays["distance_km"].sum()) if len(stays) else 0.0
                m2.metric("Path distance", f"{total_km:,.1f} km")
                if len(stays) >= 2:
                    m3.metric("First tower", str(stays.iloc[0]["tower_name"]))
                    m4.metric("Last tower", str(stays.iloc[-1]["tower_name"]))

                st.markdown("### Movement reconstruction")
                if stays.empty:
                    st.info("No geolocated records for this device.")
                else:
                    show = stays[["timestamp", "tower_id", "tower_name", "distance_km", "gap_min"]].copy()
                    show.columns = ["Timestamp", "Tower ID", "Tower", "Distance from previous (km)", "Gap (min)"]
                    st.dataframe(show, use_container_width=True, hide_index=True)

                    kml = build_kml(towers, stays, device, case_id)
                    st.download_button(
                        "🌍 Download KML (Google Earth)",
                        data=kml.encode("utf-8"),
                        file_name=f"movement_{re.sub(r'[^0-9A-Za-z]+', '_', str(device))}.kml",
                        mime="application/vnd.google-earth.kml+xml",
                    )

                st.markdown("### Tower activity")
                tstats = (
                    t.groupby(["tower_id", "tower_name"])
                    .agg(calls=("tower_id", "size"), first=("timestamp", "min"), last=("timestamp", "max"))
                    .reset_index()
                    .sort_values("calls", ascending=False)
                )
                st.dataframe(tstats, use_container_width=True, hide_index=True)

    # ------------------------------------------------------------------
    # Timeline
    # ------------------------------------------------------------------
    with tab_time:
        st.markdown("### Forensic timeline reconstruction")
        if "timestamp" not in filtered.columns or filtered["timestamp"].notna().sum() == 0:
            st.info("No valid timestamps in this dataset.")
        else:
            tl = filtered.dropna(subset=["timestamp"]).sort_values("timestamp").copy()

            ycol = None
            for cand in ("tower_name", "location", "receiver_number"):
                if cand in tl.columns and tl[cand].notna().any():
                    ycol = cand
                    break
            if ycol:
                plot_df = tl.head(3000)
                fig = px.scatter(
                    plot_df, x="timestamp", y=ycol, color="call_type" if "call_type" in tl.columns else None,
                    hover_data=[c for c in ("call_id", "caller_number", "receiver_number", "duration_seconds", "call_status") if c in tl.columns],
                    title=f"Events over time (by {ycol.replace('_', ' ')})",
                )
                fig.update_traces(marker=dict(size=8))
                fig.update_layout(xaxis_title="Timestamp", yaxis_title=ycol.replace("_", " ").title())
                st.plotly_chart(style_fig(fig, dark, 480, legend=True), use_container_width=True)

            st.markdown("### Chronological event log")
            search = st.text_input("🔍 Search events", key="timeline_search")
            view = tl
            if search:
                mask = view.astype(str).apply(
                    lambda col: col.str.contains(search, case=False, na=False)
                ).any(axis=1)
                view = view[mask]
            rows = st.slider("Rows to display", 10, 500, 100, key="timeline_rows")
            display_cols = [
                c for c in (
                    "timestamp", "call_id", "device_number", "caller_number", "receiver_number",
                    "call_type", "duration_seconds", "call_status", "tower_id", "tower_name",
                    "location", "cost_usd",
                ) if c in view.columns
            ]
            st.dataframe(view[display_cols].head(rows), use_container_width=True, hide_index=True)
            st.download_button(
                "📥 Download full timeline (CSV)",
                data=tl[display_cols].to_csv(index=False).encode("utf-8"),
                file_name=f"timeline_{datetime.now():%Y%m%d_%H%M%S}.csv",
                mime="text/csv",
            )

    # ------------------------------------------------------------------
    # Findings
    # ------------------------------------------------------------------
    with tab_findings:
        st.markdown("### Automated findings")
        st.caption(
            "Heuristic leads computed from the filtered records. They are prompts for "
            "investigation, not conclusions of fact."
        )

        f1, f2, f3, f4 = st.columns(4)
        f1.metric("Late-night calls", f"{len(night):,}")
        f2.metric("Call bursts", f"{len(bursts):,}")
        f3.metric("Movement anomalies", f"{len(speed):,}")
        f4.metric(
            "Most mobile device",
            churn.iloc[0]["Device"] if not churn.empty else "n/a",
            help="Device with the most serving-tower changes",
        )

        st.markdown("#### Key observations")
        for item in findings:
            st.markdown(f"- {item}")

        st.markdown("---")

        with st.expander(f"🌙 Late-night activity (00:00–05:59) — {len(night):,} calls", expanded=not night.empty):
            night_cols = [
                c for c in (
                    "timestamp", "device_number", "caller_number", "receiver_number",
                    "call_type", "duration_seconds", "call_status", "tower_name",
                ) if c in night.columns
            ]
            if night.empty:
                st.success("No late-night calls in the filtered records.")
            else:
                st.dataframe(night[night_cols].sort_values("timestamp").head(500),
                             use_container_width=True, hide_index=True)

        with st.expander(f"🔁 High-frequency contact bursts — {len(bursts):,} windows", expanded=False):
            if bursts.empty:
                st.success("No contact pair made 5+ calls within a 30-minute window.")
            else:
                st.dataframe(bursts, use_container_width=True, hide_index=True)

        with st.expander(
            f"🚗 Movement anomalies (implied speed > {SPEED_THRESHOLD_KMH:,.0f} km/h) — {len(speed):,}",
            expanded=not speed.empty,
        ):
            if "tower_lat" not in filtered.columns or filtered["tower_lat"].notna().sum() == 0:
                st.info("Tower coordinates are required for movement anomaly detection.")
            elif speed.empty:
                st.success("No impossible-speed tower transitions detected.")
            else:
                st.dataframe(speed, use_container_width=True, hide_index=True)

        with st.expander(f"📡 Device tower usage — {len(churn):,} devices", expanded=False):
            if churn.empty:
                st.info("A device number, tower ID and timestamp are required for tower churn analysis.")
            else:
                st.dataframe(churn, use_container_width=True, hide_index=True)

        st.download_button(
            "📥 Download findings (CSV)",
            data=pd.DataFrame({"finding": findings}).to_csv(index=False).encode("utf-8"),
            file_name=f"findings_{re.sub(r'[^0-9A-Za-z]+', '_', case_id) or 'case'}_{datetime.now():%Y%m%d_%H%M%S}.csv",
            mime="text/csv",
        )

    # ------------------------------------------------------------------
    # Data quality
    # ------------------------------------------------------------------
    with tab_quality:
        st.markdown("### Data cleaning report")
        q1, q2, q3, q4 = st.columns(4)
        q1.metric("Rows loaded", f"{stats['rows_in']:,}")
        q2.metric("Rows after cleaning", f"{stats['rows_out']:,}")
        q3.metric("Duplicates removed", f"{stats['duplicates']:,}")
        q4.metric("Invalid timestamps", f"{stats['invalid_timestamps']:,}")

        if "tower_id" in cdr.columns:
            matched = int(cdr["tower_lat"].notna().sum()) if "tower_lat" in cdr.columns else 0
            total = int(cdr["tower_id"].notna().sum())
            st.metric("Tower IDs matched to coordinates", f"{matched:,} / {total:,}")

        st.markdown("#### Missing values (filtered data)")
        miss = (
            filtered.isna().sum().rename("missing").to_frame()
            .assign(percent=lambda d: (d["missing"] / len(filtered) * 100).round(1))
            .query("missing > 0").sort_values("missing", ascending=False)
        )
        if miss.empty:
            st.success("No missing values in the filtered data.")
        else:
            st.dataframe(miss, use_container_width=True)

        st.markdown("#### Recognised columns")
        st.write(", ".join(f"`{c}`" for c in filtered.columns))

        st.markdown("#### Raw data preview")
        st.dataframe(filtered.head(50), use_container_width=True)

    # ------------------------------------------------------------------
    # Report
    # ------------------------------------------------------------------
    with tab_report:
        st.markdown("### Case report")
        st.caption(
            "A standalone, printable HTML report containing case metadata, KPIs, automated "
            "findings and supporting tables. The report uses the current filters."
        )
        if number_query.strip() and lookup_digits:
            st.info(
                f"Report is focused on **{number_query.strip()}** "
                f"({len(filtered):,} matching records). Clear **🔎 Number lookup** in the "
                "sidebar to report on all numbers."
            )
        report_html = build_html_report(
            case_id, investigator, case_notes, filtered, stats, findings,
            night, bursts, churn, speed, threshold_kmh=SPEED_THRESHOLD_KMH,
        )
        components.html(report_html, height=640, scrolling=True)
        r1, r2 = st.columns(2)
        with r1:
            st.download_button(
                "📄 Download HTML report",
                data=report_html.encode("utf-8"),
                file_name=f"report_{re.sub(r'[^0-9A-Za-z]+', '_', case_id) or 'case'}_{datetime.now():%Y%m%d_%H%M%S}.html",
                mime="text/html",
            )
        with r2:
            st.download_button(
                "📥 Download findings (CSV)",
                data=pd.DataFrame({"finding": findings}).to_csv(index=False).encode("utf-8"),
                file_name=f"findings_{re.sub(r'[^0-9A-Za-z]+', '_', case_id) or 'case'}_{datetime.now():%Y%m%d_%H%M%S}.csv",
                mime="text/csv",
                key="report_findings_csv",
            )

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------
    with tab_export:
        st.markdown("### Evidence export")
        st.caption(
            "Exports reflect the current filters. The evidence package includes a manifest "
            "and SHA-256 hashes for integrity verification."
        )

        export_cols = [
            c for c in (
                "timestamp", "call_id", "device_number", "caller_number", "receiver_number",
                "call_type", "duration_seconds", "call_status", "tower_id", "tower_name",
                "location", "cost_usd", "imsi", "imei",
            ) if c in filtered.columns
        ]
        export_df = filtered[export_cols].sort_values("timestamp") if "timestamp" in export_cols else filtered[export_cols]
        csv_bytes = export_df.to_csv(index=False).encode("utf-8")
        summary_csv = filtered.describe(include="all").to_csv().encode("utf-8")

        col1, col2 = st.columns(2)
        with col1:
            st.download_button(
                "📥 Download filtered records (CSV)",
                data=csv_bytes,
                file_name=f"cdr_filtered_{datetime.now():%Y%m%d_%H%M%S}.csv",
                mime="text/csv",
            )
        with col2:
            st.download_button(
                "📊 Download summary statistics (CSV)",
                data=summary_csv,
                file_name=f"cdr_summary_{datetime.now():%Y%m%d_%H%M%S}.csv",
                mime="text/csv",
            )

        if "tower_lat" in filtered.columns:
            st.markdown("#### Movement & tower exports")
            devices = (
                sorted(filtered["device_number"].dropna().astype(str).unique())
                if "device_number" in filtered.columns
                else []
            )
            dev = st.selectbox("Device for KML / movement export", devices, key="export_device") if devices else None
            if dev:
                _, stays = compute_movement(filtered, dev)
                kml = build_kml(towers, stays, dev, case_id)
                mcol1, mcol2 = st.columns(2)
                with mcol1:
                    st.download_button(
                        "🌍 Download movement KML",
                        data=kml.encode("utf-8"),
                        file_name=f"movement_{re.sub(r'[^0-9A-Za-z]+', '_', str(dev))}.kml",
                        mime="application/vnd.google-earth.kml+xml",
                    )
                with mcol2:
                    mov_csv = stays.drop(columns=["label"], errors="ignore").to_csv(index=False).encode("utf-8")
                    st.download_button(
                        "📥 Download movement table (CSV)",
                        data=mov_csv,
                        file_name=f"movement_{re.sub(r'[^0-9A-Za-z]+', '_', str(dev))}.csv",
                        mime="text/csv",
                    )

        st.markdown("---")
        st.markdown("#### 📦 Evidence package (.zip)")
        st.caption("Contains filtered records, summary, towers, movement, KML, manifest and hashes.")
        if st.button("Build evidence package"):
            dev_for_kml = (
                sorted(filtered["device_number"].dropna().astype(str).unique())[0]
                if "device_number" in filtered.columns and filtered["device_number"].notna().any()
                else None
            )
            stays = compute_movement(filtered, dev_for_kml)[1] if dev_for_kml else pd.DataFrame()
            kml = build_kml(towers, stays, dev_for_kml or "n/a", case_id)
            findings_csv = pd.DataFrame({"finding": findings}).to_csv(index=False).encode("utf-8")
            package_report = build_html_report(
                case_id, investigator, case_notes, filtered, stats, findings,
                night, bursts, churn, speed, threshold_kmh=SPEED_THRESHOLD_KMH,
            ).encode("utf-8")

            manifest = (
                f"CDR Forensic Evidence Package\n"
                f"Generated: {datetime.now():%Y-%m-%d %H:%M:%S}\n"
                f"Case ID: {case_id}\n"
                f"Investigator: {investigator or 'n/a'}\n"
                f"Notes: {case_notes or 'n/a'}\n"
                f"Records: {len(filtered)}\n"
                f"Devices: {', '.join(sorted(filtered['device_number'].dropna().astype(str).unique())) if 'device_number' in filtered.columns else 'n/a'}\n"
                f"\nSHA-256 (cdr_filtered.csv): {sha256_bytes(csv_bytes)}\n"
                f"SHA-256 (summary.csv): {sha256_bytes(summary_csv)}\n"
                f"SHA-256 (evidence.kml): {sha256_bytes(kml.encode('utf-8'))}\n"
                f"SHA-256 (findings.csv): {sha256_bytes(findings_csv)}\n"
                f"SHA-256 (report.html): {sha256_bytes(package_report)}\n"
            )
            files = {
                "cdr_filtered.csv": csv_bytes,
                "summary.csv": summary_csv,
                "towers.csv": towers.to_csv(index=False).encode("utf-8"),
                "movement.csv": stays.drop(columns=["label"], errors="ignore").to_csv(index=False).encode("utf-8"),
                "evidence.kml": kml.encode("utf-8"),
                "findings.csv": findings_csv,
                "report.html": package_report,
                "MANIFEST.txt": manifest,
            }
            st.download_button(
                "⬇️ Download evidence package (.zip)",
                data=build_zip(files),
                file_name=f"evidence_{case_id}_{datetime.now():%Y%m%d_%H%M%S}.zip",
                mime="application/zip",
            )

    st.markdown("---")
    st.caption("CDR Forensic Analysis Dashboard · Local processing · Built with Streamlit")


if __name__ == "__main__":
    main()
