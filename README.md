# 📞 CDR Forensic Analysis Dashboard

A local, privacy-first **Call Detail Record (CDR) forensic analysis** tool built with
Streamlit. It combines call records with cell-tower location data to support digital
forensic investigations through structured analysis, timeline reconstruction and
location-based examination.

> ⚠️ **Authorisation:** Only analyse CDR data you are legally authorised to handle.
> All processing happens locally; no data leaves your machine.

---

## ✨ Features

| Area | What it does |
|------|--------------|
| **Theme** | Dark / light toggle (sidebar switch) |
| **Data import** | Built-in sample data or upload your own CDR + tower CSVs. Column aliases are auto-detected. |
| **Number lookup** | Type any full or partial phone number in the sidebar to focus every tab and the report on records where it is the subject, caller or receiver. |
| **Cleaning** | Timestamp parsing, phone-number normalisation, numeric coercion, de-duplication, missing-value report |
| **Overview** | Calls, unique numbers, connected rate, duration, cost, towers, date span, top contacts |
| **Call analytics** | Type/status breakdown, day × hour heat-map, duration histogram, hourly volume, cost by type, calls by location |
| **Contacts** | Interactive contact network (ego or full graph) + top-contact table |
| **Location & movement** | Tower map, per-device movement path, distance & time gaps, tower activity |
| **KML** | Export tower markers and movement path for Google Earth |
| **Timeline** | Chronological event reconstruction + searchable event log |
| **Findings** | Automated leads: late-night activity, high-frequency contact bursts, impossible-speed tower transitions, device tower churn |
| **Data quality** | Row counts, duplicates, invalid timestamps, tower-match rate, missing values |
| **Case report** | Standalone printable HTML report with case metadata, KPIs, findings and supporting tables |
| **Evidence export** | Filtered CSV, summary stats, movement CSV, KML, and a `.zip` evidence package with SHA-256 integrity hashes and manifest |

---

## 🚀 Quick start

```bash
pip install -r requirements.txt
streamlit run app.py
```

Open <http://localhost:8501>. On Windows you can also double-click `run.bat`.

> If you previously installed different versions, use a virtual environment to avoid
> conflicts. `pyarrow==15.0.2` is pinned because newer releases require NumPy 2, while
> this project pins NumPy 1.26.

---

## 📂 Project structure

```
cdr-forensics/
├── app.py                  # Main application
├── sample_data.py          # Sample CDR + tower generator
├── sample_cdr_data.csv     # 1,260-row sample CDR
├── sample_tower_data.csv   # 12-tower master file
├── requirements.txt        # Python dependencies
├── run.bat / run.sh        # One-click launchers (Windows / macOS-Linux)
├── .streamlit/config.toml  # Theme + server settings
├── .gitignore
└── README.md
```

---

## 📊 Data formats

### CDR CSV (recommended columns)

| Column | Meaning | Aliases recognised |
|--------|---------|--------------------|
| `Call_ID` | Unique record id | `callid`, `record_id`, `id` |
| `Timestamp` | Event datetime | `datetime`, `call_datetime`, `date` + `time` |
| `Device_Number` | Subject/target device | `device`, `target_number`, `msisdn`, `subscriber` |
| `Caller_Number` | A-party | `caller`, `from`, `from_number`, `a_party` |
| `Receiver_Number` | B-party | `receiver`, `to`, `to_number`, `b_party` |
| `Call_Type` | Incoming / Outgoing / Missed | `type`, `direction` |
| `Duration_Seconds` | Call length | `duration`, `call_duration` |
| `Call_Status` | Connected / Busy / Failed / No Answer | `status`, `outcome` |
| `Tower_ID` | Tower used by the subject device | `cell_id`, `cell_tower`, `site_id` |
| `Caller_Tower_ID` | Caller-side tower (optional) | `caller_cell_id` |
| `Receiver_Tower_ID` | Receiver-side tower (optional) | `receiver_cell_id` |
| `Location` | City / area (optional) | `city`, `area` |
| `Cost_USD` | Call cost (optional) | `cost`, `charge` |
| `IMSI` / `IMEI` | Subscriber / device ids (optional) | — |

Only a subset is required. Missing optional columns simply hide the related charts.

### Tower master CSV

| Column | Meaning |
|--------|---------|
| `Tower_ID` | Matches `Tower_ID` in the CDR |
| `Latitude` | Decimal degrees |
| `Longitude` | Decimal degrees |
| `Tower_Name` | Human-readable site name (optional) |
| `City` / `Region` | Optional |

Without a tower file (with latitude/longitude), the **Location & movement** tab
explains what is missing and stays disabled.

---

## 🧭 How movement is reconstructed

1. Records for the selected subject device are ordered by timestamp.
2. Each record's tower is mapped to coordinates.
3. Consecutive records at the same tower are collapsed into a "stay".
4. Distance (haversine, km) and time gap (minutes) between consecutive stays are computed.
5. The ordered stays form the movement path shown on the map and exported to KML.

> **Assumption:** the `Tower_ID` column represents the tower serving the subject device.
> If your export has separate caller/receiver towers, include them as
> `Caller_Tower_ID` / `Receiver_Tower_ID` and note which side is the subject.

---

## 🚨 Automated findings

The **Findings** tab derives investigative leads heuristically:

| Lead | Rule |
|------|------|
| Late-night activity | Calls between 00:00 and 05:59 |
| Contact bursts | 5+ calls between the same pair within a 30-minute window |
| Impossible-speed transitions | Consecutive tower stays implying > 900 km/h travel |
| Device tower churn | Serving-tower changes and distinct towers per device |

These are **leads, not conclusions** — handovers, missing records or inaccurate tower
coordinates can all produce false positives. The **Report** tab turns the same data into
a printable HTML case report.

---

## 🔐 Evidence integrity

The evidence package (`Export` tab) contains:

- `cdr_filtered.csv` – filtered records
- `summary.csv` – descriptive statistics
- `towers.csv` – tower master used
- `movement.csv` – reconstructed movement for the primary device
- `evidence.kml` – Google Earth export
- `findings.csv` – automated leads for this case
- `report.html` – printable case report
- `MANIFEST.txt` – case metadata + **SHA-256** hashes of each artefact

Verify a hash with:

```bash
certutil -hashfile cdr_filtered.csv SHA256     # Windows
sha256sum cdr_filtered.csv                      # Linux / macOS
```

---

## 🛠️ Technologies

Streamlit · Pandas · NumPy · Plotly · NetworkX

---

## 📄 License

MIT
