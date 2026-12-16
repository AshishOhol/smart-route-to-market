"""Beat map data for one person's day plan (CONTRACT 3.16). Read-only, no Streamlit imports.

One call returns today's beats (demo date) with each outlet's coordinates and visit status. Status comes from the
plan line, the way engine/visits.py writes it: Visited -> visited; Missed with an 'Invalid visit ...' reason -> invalid;
other Missed -> missed; Open or Awaiting approval -> pending. Nothing is invented: a missing coordinate stays None
and is counted in without_location.
"""
from engine import clock, kpi
from engine._util import fetch, fetch_one
from engine.errors import BadInput, InvalidState, NotFound

INVALID_PREFIX = "Invalid visit"                    # engine/visits.py _miss_reason writes 'Invalid visit - <reason>'
STATUS_KEYS = ("visited", "missed", "invalid", "pending")
PENDING_LINES = ("Open", "Awaiting approval")
FIELD_ROLES = ("DSR", "TSE")

PLAN_SQL = (
    "SELECT p.persona_code AS owner_code, h.persona_name AS owner_name, h.role AS owner_role, p.beat_code, p.outlet_code, "
    "p.plan_seq, p.source, p.carry_from_beat, p.visit_status, p.miss_reason, o.outlet_name, o.outlet_class, o.latitude, "
    "o.longitude, o.permanently_closed, b.beat_name, b.locality, b.area, b.centre_lat, b.centre_lon "
    "FROM CORE.JOURNEY_PLAN p "
    "JOIN CORE.HIERARCHY_MASTER h ON h.persona_code = p.persona_code "
    "JOIN APP.V_SCOPE sv ON sv.persona_code = p.persona_code AND sv.viewer_code = ? "
    "JOIN APP.V_SCOPE st ON st.persona_code = p.persona_code AND st.viewer_code = ? "
    "LEFT JOIN CORE.OUTLET_MASTER o ON o.outlet_code = p.outlet_code "
    "LEFT JOIN CORE.BEAT_MASTER b ON b.beat_code = p.beat_code "
    "WHERE p.plan_date = ? AND p.visit_status <> 'Removed' AND p.role IN ('DSR', 'TSE')")


def zero_counts() -> dict:
    """All counters at 0, in the fixed key order."""
    return {"visited": 0, "missed": 0, "invalid": 0, "pending": 0, "outlets": 0, "without_location": 0}


def status_of(visit_status, miss_reason) -> str:
    """visited | missed | invalid | pending for one plan line; InvalidState for a value the engine never writes."""
    if visit_status == "Visited":
        return "visited"
    if visit_status == "Missed":
        return "invalid" if str(miss_reason or "").startswith(INVALID_PREFIX) else "missed"
    if visit_status in PENDING_LINES:
        return "pending"
    raise InvalidState(f"Unknown visit_status {visit_status!r} on a plan line")


def _flag(value) -> bool:
    """permanently_closed as a real bool (the CSV text 'True' / 'False' or a bool)."""
    return value if isinstance(value, bool) else str(value).strip().lower() == "true"


def _outlet(row: dict) -> dict:
    """One outlet entry; coordinates stay None when the outlet has none."""
    return {"outlet_code": row["outlet_code"], "outlet_name": row["outlet_name"], "outlet_class": row["outlet_class"],
            "latitude": row["latitude"], "longitude": row["longitude"],
            "status": status_of(row["visit_status"], row["miss_reason"]), "miss_reason": row["miss_reason"] or None,
            "source": row["source"], "carry_from_beat": row["carry_from_beat"] or None, "plan_seq": row["plan_seq"],
            "permanently_closed": _flag(row["permanently_closed"])}


def _count(counts: dict, outlet: dict) -> None:
    """Add one outlet to a counts dict."""
    counts[outlet["status"]] += 1
    counts["outlets"] += 1
    if outlet["latitude"] is None or outlet["longitude"] is None:
        counts["without_location"] += 1


def _group(rows: list, manager: bool) -> list:
    """Rows -> beats, one per (owner, beat). A manager sees each beat once: a TSE's joint lines on a beat that a DSR
    in the result also plans are left out (the DSR's list is the beat)."""
    dsr_beats = {r["beat_code"] for r in rows if r["owner_role"] == "DSR"}
    beats = {}
    for r in rows:
        if manager and r["owner_role"] == "TSE" and r["beat_code"] in dsr_beats:
            continue
        key = (r["owner_code"], r["beat_code"])
        if key not in beats:
            beats[key] = {"beat_code": r["beat_code"], "beat_name": r["beat_name"], "locality": r["locality"],
                          "area": r["area"], "centre_lat": r["centre_lat"], "centre_lon": r["centre_lon"],
                          "owner_code": r["owner_code"], "owner_name": r["owner_name"], "owner_role": r["owner_role"],
                          "counts": zero_counts(), "outlets": []}
        outlet = _outlet(r)
        beats[key]["outlets"].append(outlet)
        _count(beats[key]["counts"], outlet)
    for beat in beats.values():
        beat["outlets"].sort(key=lambda o: (o["plan_seq"] is None, o["plan_seq"] or 0, o["outlet_code"]))
    return [beats[k] for k in sorted(beats)]


def beat_map(viewer_code: str, person_code=None) -> dict:
    """Today's beats of person_code (default the viewer) with outlet coordinates and status.

    A DSR or TSE gets their own beat; a manager gets the beats of every DSR and TSE below them.
    BadInput (viewer_code missing), NotFound (unknown person), NotAllowed (person not the viewer or below, by V_SCOPE).
    """
    if not isinstance(viewer_code, str) or not viewer_code.strip():
        raise BadInput("viewer_code is required")
    persona = kpi._person(viewer_code, person_code)
    me = fetch_one("SELECT persona_name, role FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [persona])
    if me is None:
        raise NotFound(f"Unknown person {persona}")
    manager = me["role"] not in FIELD_ROLES
    sql = PLAN_SQL + ("" if manager else " AND st.is_self = TRUE")
    rows = fetch(sql, [viewer_code, persona, clock.today()])
    beats = _group(rows, manager)
    total = zero_counts()
    for beat in beats:
        for key in total:
            total[key] += beat["counts"][key]
    return {"role": me["role"], "persona_code": persona, "persona_name": me["persona_name"],
            "as_of": clock.today(), "counts": total, "beats": beats}
