"""Personal readiness score.

Reads wellness data, activities and planned workouts from Intervals.icu,
computes the daily score (0-100), applies the optional morning check-in
and writes the encrypted result to site/data.enc for the app.

Environment:
  INTERVALS_API_KEY       Intervals.icu API key (required)
  INTERVALS_ATHLETE_ID    athlete id (default "0" = owner of the key)
  READINESS_PASSPHRASE    passphrase used to encrypt the data (required)
  FIXTURE_DIR             (tests only) folder with wellness/activities/events json
"""
import base64
import datetime as dt
import functools
import glob
import hashlib
import json
import math
import os
import re
import statistics as st
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

import dayflow
import energy
import engine
import power
import fitness
import fuel
import garmin
import gcal
import mailbox
import months
import nutrition
import push
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

TZ = ZoneInfo("Europe/Rome")
HISTORY_DAYS = 240
KEEP_DAYS = 120
WEIGHTS = {"hrv": 0.40, "load": 0.25, "sleep": 0.20, "rhr": 0.15}
SLEEP_TARGET = 7.0
KDF_ITER = 200_000
STREAM_DAYS = 3
PROFILE_POINTS = 140
FITNESS_DAYS = 365          # history kept for the fitness markers (Athlete tab)


# ---------------------------------------------------------------- data
def fetch(path, params):
    key = os.environ["INTERVALS_API_KEY"]
    url = f"https://intervals.icu/api/v1/{path}?" + "&".join(f"{k}={v}" for k, v in params.items())
    req = urllib.request.Request(url)
    tok = base64.b64encode(f"API_KEY:{key}".encode()).decode()
    req.add_header("Authorization", f"Basic {tok}")
    req.add_header("User-Agent", "readiness-score/1.0 (+github.com/fulviot20/Readiness)")
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read()[:300].decode(errors="replace")
        hint = " (check INTERVALS_API_KEY and INTERVALS_ATHLETE_ID secrets)" if e.code in (401, 403) else ""
        raise SystemExit(f"Intervals returned {e.code}{hint}: {body}")


def load_data(today):
    fx = os.environ.get("FIXTURE_DIR")
    if fx:
        def rd(name):
            p = os.path.join(fx, name)
            return json.load(open(p)) if os.path.exists(p) else []
        streams = rd("streams.json") or {}
        return rd("wellness.json"), rd("activities.json"), rd("events.json"), streams
    aid = os.environ.get("INTERVALS_ATHLETE_ID") or "0"
    wellness = fetch(f"athlete/{aid}/wellness", {
        "oldest": (today - dt.timedelta(days=HISTORY_DAYS)).isoformat(), "newest": today.isoformat()})
    # from 1 January of last year: enough for the yearly volume view
    activities = fetch(f"athlete/{aid}/activities", {
        "oldest": dt.date(today.year - 1, 1, 1).isoformat(), "newest": today.isoformat()})
    try:
        events = fetch(f"athlete/{aid}/events", {
            "oldest": (today - dt.timedelta(days=KEEP_DAYS)).isoformat(),
            "newest": (today + dt.timedelta(days=7)).isoformat()})
    except SystemExit as e:
        print(f"planned workouts skipped: {e}")
        events = []
    # power/HR profile for recent rides, for the chart in the app
    streams = {}
    recent = (today - dt.timedelta(days=STREAM_DAYS)).isoformat()
    for a in activities:
        if (a.get("start_date_local") or "")[:10] >= recent and a.get("id"):
            try:
                streams[str(a["id"])] = fetch(f"activity/{a['id']}/streams.json", {"types": "watts,heartrate"})
            except SystemExit as e:
                print(f"streams skipped for {a['id']}: {e}")
    return wellness, activities, events, streams


def run_lthr():
    """Running LTHR from Intervals' sport settings, when it's set there (used until you enter your own)."""
    if os.environ.get("FIXTURE_DIR"):
        return None
    try:
        ath = fetch(f"athlete/{os.environ.get('INTERVALS_ATHLETE_ID') or '0'}", {})
    except SystemExit as e:
        print(f"athlete settings skipped: {str(e)[:80]}")
        return None
    for sp in ath.get("sportSettings") or []:
        if "Run" in (sp.get("types") or []) and sp.get("lthr"):
            return sp["lthr"]
    return None


def athlete(wellness, mail, fit, lthr_intervals):
    """Athlete tab: your profile and logged values (from the app) plus weights recorded on Intervals.

    Age and fitness age are worked out in the app from the birth date, so they move on by themselves."""
    rest, hrmax = fit.get("rest"), fit.get("hrmax")
    if lthr_intervals:
        lthr, src = lthr_intervals, "intervals"
    elif rest and hrmax:                    # about 88% of heart-rate reserve until you set your own
        lthr, src = round(rest + 0.88 * (hrmax - rest)), "estimate"
    else:
        lthr, src = None, None
    return {"profile": mail.get("profile"),
            "metrics": mail.get("metrics", {}),
            "weights": [{"date": w["id"], "kg": round(w["weight"], 1)} for w in sorted(wellness, key=lambda x: x["id"])
                        if w.get("weight")],
            "lthr_default": lthr, "lthr_src": src}


def _key(passphrase, salt):
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=KDF_ITER)
    return kdf.derive(passphrase.encode())


def data_salt(passphrase):
    """The published data always uses the same salt, so the app derives its key once and keeps it:
    it then opens without redoing 200,000 rounds at every launch. The IV is still random every time."""
    return hashlib.sha256(("readiness-data-salt:" + passphrase).encode()).digest()[:16]


def encrypt(obj, passphrase, salt=None):
    salt, iv = salt or os.urandom(16), os.urandom(12)
    ct = AESGCM(_key(passphrase, salt)).encrypt(iv, json.dumps(obj, separators=(",", ":")).encode(), None)
    b = lambda x: base64.b64encode(x).decode()
    return {"v": 1, "salt": b(salt), "iv": b(iv), "ct": b(ct)}


def decrypt(env, passphrase):
    d = lambda x: base64.b64decode(x)
    pt = AESGCM(_key(passphrase, d(env["salt"]))).decrypt(d(env["iv"]), d(env["ct"]), None)
    return json.loads(pt)


def load_answers(passphrase):
    out = {}
    for p in sorted(glob.glob("answers/*.json")):
        try:
            with open(p) as f:
                a = decrypt(json.load(f), passphrase)
            out[a["date"]] = a
        except Exception as e:
            print(f"check-in skipped {p}: {e}")
    return out


def load_notes(passphrase):
    """'Something's off' notes saved from the app, one encrypted file per day."""
    out = {}
    for p in sorted(glob.glob("notes/*.json")):
        try:
            with open(p) as f:
                n = decrypt(json.load(f), passphrase)
            out[n["date"]] = n
        except Exception as e:
            print(f"note skipped {p}: {e}")
    return out


# ---------------------------------------------------------------- planned workouts
DUR = re.compile(r"(?:(\d+)h)?(?:(\d+)m(?!s))?(?:(\d+)s)?")


def _minutes(tok):
    m = DUR.fullmatch(tok)
    if not m or not any(m.groups()):
        return None
    h, mi, s = (int(x) if x else 0 for x in m.groups())
    return h * 60 + mi + s / 60


def parse_workout(text):
    """Parse Intervals workout text into [{min, lo, hi}] (intensity in % of FTP/CP)."""
    if not text:
        return []
    steps, repeat, block = [], 1, []

    def flush():
        nonlocal repeat, block
        steps.extend(block * repeat)
        repeat, block = 1, []

    for line in text.splitlines():
        s = line.strip()
        rep = re.fullmatch(r"(\d+)\s*x", s, re.I)
        if rep:
            flush()
            repeat = int(rep.group(1))
            continue
        if not s:
            if repeat > 1 and block:
                flush()
            continue
        if not s.startswith("-"):
            if repeat > 1 and block:
                flush()
            continue
        parts = s[1:].split()
        if not parts:
            continue
        mins = _minutes(parts[0])
        pct = re.search(r"(\d+)\s*%?\s*-\s*(\d+)\s*%", s) or re.search(r"(\d+)\s*%", s)
        if mins is None or not pct:
            continue
        lo = int(pct.group(1))
        hi = int(pct.group(2)) if pct.lastindex and pct.lastindex > 1 else lo
        block.append({"min": round(mins, 2), "lo": lo, "hi": hi})
    flush()
    return steps


def profile(raw_streams, n=PROFILE_POINTS):
    """Downsample watts/heartrate streams to n buckets of averages."""
    if not raw_streams:
        return None
    by = {x.get("type"): x.get("data") or [] for x in raw_streams if isinstance(x, dict)}
    w, hr = by.get("watts") or [], by.get("heartrate") or []
    length = max(len(w), len(hr))
    if length < 60:
        return None
    def bucket(series):
        if not series:
            return None
        out = []
        for i in range(n):
            a, b = i * length // n, max(i * length // n + 1, (i + 1) * length // n)
            vals = [v for v in series[a:b] if isinstance(v, (int, float))]
            out.append(round(sum(vals) / len(vals)) if vals else None)
        return out
    return {"w": bucket(w), "hr": bucket(hr)}


def summary(a, streams):
    mins = round((a.get("moving_time") or 0) / 60)
    first = lambda *ks: next((a[k] for k in ks if a.get(k) not in (None, 0)), None)
    out = {
        "id": a.get("id"), "type": a.get("type"), "name": a.get("name"), "feel": a.get("feel"),
        "start": (a.get("start_date_local") or "")[11:16] or None,
        "rpe": a.get("icu_rpe"), "minutes": mins, "kcal": a.get("calories"),
        "elapsed": round(a["elapsed_time"] / 60) if a.get("elapsed_time") else None,
        "load": first("icu_training_load"),
        "avg_w": first("icu_average_watts", "average_watts"),
        "np": first("icu_weighted_avg_watts", "weighted_average_watts"),
        "if": first("icu_intensity"),
        "avg_hr": first("average_heartrate"), "max_hr": first("max_heartrate"),
        "kj": round(a["icu_joules"] / 1000) if a.get("icu_joules") else None,
        "km": round(a["distance"] / 1000, 1) if a.get("distance") else None,
        "cadence": first("average_cadence"),
        "elev": round(a["total_elevation_gain"]) if a.get("total_elevation_gain") else None,
        "ftp": first("icu_ftp"),
        "event": a.get("paired_event_id"),
        # carbs taken during the session, when they are recorded on Intervals (used for the "Ride fuel" diary line)
        "carbs_in": a.get("carbs_ingested") or None,
    }
    if out["if"] and out["if"] > 3:      # Intervals sometimes reports IF as a percentage
        out["if"] = round(out["if"] / 100, 2)
    prof = profile(streams.get(str(a.get("id"))))
    if prof:
        out["profile"] = prof
    return out


def plans_by_day(events):
    out = {}
    for e in events:
        d = (e.get("start_date_local") or "")[:10]
        cat = e.get("category") or "WORKOUT"
        if not d or not (cat == "WORKOUT" or cat.startswith("RACE")):
            continue
        steps = parse_workout(e.get("description") or "")
        out.setdefault(d, []).append({
            "id": e.get("id"), "name": e.get("name") or ("Race" if cat != "WORKOUT" else "Workout"), "type": e.get("type"),
            "race": cat != "WORKOUT" or None,
            "minutes": round(sum(x["min"] for x in steps)) or round((e.get("moving_time") or 0) / 60) or None,
            "load": e.get("icu_training_load"), "steps": steps, "detail": plan_detail(e)})
    return out


def plan_detail(e):
    """What Intervals computes for a planned workout, to show it in the app without opening Intervals:
    the description, power stats, work, strain score, time in zones and the power shape of the session."""
    doc = e.get("workout_doc") or {}
    num = lambda v, nd=0: None if not isinstance(v, (int, float)) else (round(v, nd) if nd else round(v))
    zones, ftp = [], None
    for z in doc.get("zoneTimes") or []:
        if not isinstance(z, dict):
            continue
        if not ftp and z.get("maxWatts") and z.get("max") and z["max"] < 200:
            ftp = z["maxWatts"] / z["max"] * 100
        zones.append({"id": z.get("id"), "secs": z.get("secs") or 0, "color": z.get("color"), "pct": z.get("percentRange"),
                      "lo": z.get("minWatts"), "hi": z.get("maxWatts")})
    # middle of each power zone in %FTP, for steps written as "Z2" (the top zone gets 160%)
    zmid, prev = {}, 0
    for z in doc.get("zoneTimes") or []:
        if isinstance(z, dict) and isinstance(z.get("zone"), int) and isinstance(z.get("max"), (int, float)) and z.get("id") != "SS":
            zmid[z["zone"]] = (prev + z["max"]) / 2 if z["max"] < 300 else 160
            prev = z["max"] if z["max"] < 300 else prev
    # the power shape: flat list of [seconds, start %FTP, end %FTP], repeats unrolled
    segs = []

    def walk(steps):
        for st_ in steps or []:
            if not isinstance(st_, dict) or len(segs) > 400:
                continue
            if st_.get("steps"):
                for _ in range(min(int(st_.get("reps") or 1), 60)):
                    walk(st_["steps"])
                continue
            pw, dur = st_.get("power") or {}, st_.get("duration") or 0
            if not dur:
                continue
            u = pw.get("units") or "%ftp"
            a, b = pw.get("start", pw.get("value")), pw.get("end", pw.get("value"))
            if u not in ("%ftp",) and ftp and isinstance(a, (int, float)) and u in ("w", "W", "watts"):
                a, b = a / ftp * 100, (b if isinstance(b, (int, float)) else a) / ftp * 100
            elif u == "power_zone" and isinstance(a, (int, float)) and zmid.get(round(a)):
                a = b = zmid[round(a)]
            elif u not in ("%ftp",):
                a = b = None
            segs.append([dur, num(a, 1) if a is not None else None, num(b, 1) if b is not None else None])
    walk(doc.get("steps"))
    ss = doc.get("strain_score") or {}
    out = {
        "desc": (e.get("description") or "").strip()[:3000] or None,
        "avg_w": num(doc.get("average_watts")), "np": num(doc.get("normalized_power")),
        "vi": num(doc.get("variability_index"), 2), "pi": num(doc.get("polarization_index"), 2),
        "if": num(e["icu_intensity"] / 100, 2) if isinstance(e.get("icu_intensity"), (int, float)) else None,
        "kj": round(e["joules"] / 1000) if e.get("joules") else None,
        "kj_ftp": round(e["joules_above_ftp"] / 1000) if e.get("joules_above_ftp") else None,
        "ss": num(ss.get("strain_score") or e.get("strain_score")),
        "ss_cp": num(ss.get("ss_cp") or e.get("ss_cp")), "ss_wp": num(ss.get("ss_w_prime") or e.get("ss_w_prime"), 1),
        "ss_pmax": num(ss.get("ss_p_max") or e.get("ss_p_max"), 1),
        "ftp": num(ftp), "zones": zones or None, "segs": segs or None,
        "secs": doc.get("duration") or e.get("moving_time") or None, "indoor": e.get("indoor") or None,
    }
    out = {k: v for k, v in out.items() if v is not None}
    return out or None


# ---------------------------------------------------------------- score
def clip(x, lo, hi):
    return max(lo, min(hi, x))


def mean_sd(vals, min_sd):
    if len(vals) < 2:
        return None, None
    return st.mean(vals), max(st.stdev(vals), min_sd)


def sub(z):
    return None if z is None else round(clip(70 + 15 * z, 0, 100))


def sleep_need(nights):
    """Personal sleep target and minimum, learned from the last 30 valid nights (adapts quickly to a new routine).

    target = your usual night (median), kept between 6.5 and 9 h;
    floor  = your short nights (20th percentile), never below 6 h.
    Until 14 nights are available, 7 h / 6 h are used.
    """
    if len(nights) < 14:
        return SLEEP_TARGET, 6.0, len(nights)
    srt = sorted(nights)
    target = clip(st.median(srt), 6.5, 9.0)
    floor = clip(srt[int(0.2 * (len(srt) - 1))], 6.0, target - 0.25)
    return target, floor, len(nights)


def sleep_z(h, target, floor):
    if h >= target:
        return clip((h - target) / 1.5, 0, 0.6)          # small bonus for extra sleep
    if h >= floor:
        return -0.8 * (target - h) / max(target - floor, 0.25)
    return clip(-0.8 - (floor - h) / 0.75, -2.5, -0.8)    # below your minimum: steeper


def components(rows, i):
    r = rows[i]
    out = {}

    prior = [math.log(x["hrv"]) for x in rows[max(0, i - 60):i] if x.get("hrv")]
    zh = None
    if r.get("hrv") and len(prior) >= 20:
        m, sd = mean_sd(prior, 0.03)
        last7 = [math.log(x["hrv"]) for x in rows[max(0, i - 6):i + 1] if x.get("hrv")]
        z7 = (st.mean(last7) - m) / sd
        z1 = (math.log(r["hrv"]) - m) / sd
        zh = 0.7 * z7 + 0.3 * z1
        out["hrv"] = {"z": zh, "z_night": z1, "value": r["hrv"],
                      "avg7": round(math.exp(st.mean(last7)), 1), "base": round(math.exp(m), 1),
                      "lo": round(math.exp(m - 0.5 * sd), 1), "hi": round(math.exp(m + 0.5 * sd), 1)}

    priorr = [x["rhr"] for x in rows[max(0, i - 30):i] if x.get("rhr")]
    zr = None
    if r.get("rhr") and len(priorr) >= 10:
        m, sd = mean_sd(priorr, 1.0)
        zr = -(r["rhr"] - m) / sd
        out["rhr"] = {"z": zr, "value": r["rhr"], "base": round(m, 1),
                      "lo": round(m - 0.5 * sd, 1), "hi": round(m + 0.5 * sd, 1)}

    ok = lambda s: s is not None and 4 <= s <= 11
    s = r.get("sleep")
    if ok(s):
        last3 = [x["sleep"] for x in rows[max(0, i - 2):i + 1] if ok(x.get("sleep"))]
        target, floor, n = sleep_need([x.get("sleep") for x in rows[max(0, i - 30):i] if ok(x.get("sleep"))])
        zs = 0.5 * sleep_z(s, target, floor) + 0.5 * sleep_z(st.mean(last3), target, floor)
        out["sleep"] = {"z": zs, "value": round(s, 2), "avg3": round(st.mean(last3), 2),
                        "lo": round(floor, 2), "hi": round(target, 2), "base": round(target, 2), "nights": n}

    if i > 0 and rows[i - 1].get("ctl"):
        p = rows[i - 1]
        f = (p["ctl"] - p["atl"]) / p["ctl"] * 100
        if f >= -10:
            zl = 1.0
        elif f >= -30:
            zl = (f + 30) / 20
        else:
            zl = -(abs(f) - 30) / 10
        if (zh is not None and zh < -0.5) or (zr is not None and zr < -0.5):
            zl = min(zl, 0.0)
        out["load"] = {"z": zl, "value": round(f), "ctl": round(p["ctl"]), "atl": round(p["atl"]),
                       "lo": -30, "hi": -10}
    return out


def raw_score(comp):
    w = {k: WEIGHTS[k] for k in comp if k in WEIGHTS}
    if "hrv" not in w or sum(w.values()) < 0.6:
        return None
    return sum(comp[k]["z"] * w[k] for k in w) / sum(w.values())


def sleep_score(rows, i):
    """Sleep score 0-100: last night vs your own need, a 3-night debt penalty, Garmin's score when present."""
    ok = lambda s: s is not None and 4 <= s <= 11
    r = rows[i]
    s = r.get("sleep")
    if not ok(s):
        return None
    target, floor, _ = sleep_need([x.get("sleep") for x in rows[max(0, i - 30):i] if ok(x.get("sleep"))])
    if s >= target:
        dur = 100.0
    elif s >= floor:
        dur = 100 - 25 * (target - s) / max(target - floor, 0.25)
    else:
        dur = max(0.0, 75 - 30 * (floor - s))
    last3 = [x["sleep"] for x in rows[max(0, i - 2):i + 1] if ok(x.get("sleep"))]
    debt = max(0.0, target * len(last3) - sum(last3))
    g = r.get("sleep_score")
    base = 0.6 * dur + 0.4 * g if isinstance(g, (int, float)) and 0 < g <= 100 else dur
    score = round(clip(base - min(20, 8 * debt), 0, 100))
    name = "Great" if score >= 85 else "Good" if score >= 70 else "Fair" if score >= 50 else "Poor"
    return {"score": score, "band": name, "hours": round(s, 2), "need": round(target, 2),
            "debt": round(debt, 2), "garmin": g if isinstance(g, (int, float)) else None}


def strain(load, ctl):
    """Day strain 0-100 from training load vs your usual daily load (fitness): 1x -> ~49, 2x -> ~74, 3x -> ~86."""
    if not load:
        return {"score": 0, "band": "Rest", "load": 0}
    ref = max(ctl or 0, 15)
    v = round(100 * (1 - math.exp(-load / (1.5 * ref))))
    name = "Max" if v >= 80 else "High" if v >= 60 else "Moderate" if v >= 30 else "Light"
    return {"score": v, "band": name, "load": round(load)}


def spearman(xs, ys):
    def ranks(v):
        o = sorted(range(len(v)), key=lambda k: v[k])
        r = [0.0] * len(v)
        i = 0
        while i < len(o):
            j = i
            while j + 1 < len(o) and v[o[j + 1]] == v[o[i]]:
                j += 1
            for k in range(i, j + 1):
                r[o[k]] = (i + j) / 2
            i = j + 1
        return r
    if len(xs) < 5:
        return None
    rx, ry = ranks(xs), ranks(ys)
    try:
        return round(st.correlation(rx, ry), 2)
    except st.StatisticsError:
        return None


VALIDATION_TARGET = 30       # rated sessions needed before the test period can give a verdict


def validation(days, since="2026-11-01"):
    """Is the score telling the truth? Several independent checks over the test period.

      feel        morning score vs how sessions felt (Intervals feel, 1 strong ... 5 weak): Spearman
      morning     score before the check-in vs your own "how does the body feel" answer: Spearman
                  (the base score is used, so the answer itself can't make the match look better)
      illness     days you reported being ill vs early-warning alarms in the 2 days before
      notes       "too high" vs "too low" notes: a lopsided count means the score is offset
      stability   average day-to-day change: a good score moves with the body, not at random
      spread      share of days in each band: most days should land in Normal
    """
    ds = [d for d in days if d["date"] >= since and d.get("score") is not None]
    pairs, by_band, notes = [], {}, []
    for d in ds:
        feels = [w["feel"] for w in d.get("workouts", []) if isinstance(w.get("feel"), (int, float))]
        if feels:
            f = st.mean(feels)
            pairs.append((d["score"], f))
            by_band.setdefault(d["band"], []).append(f)
        if d.get("note"):
            notes.append({"date": d["date"], "score": d["score"], **{k: v for k, v in d["note"].items() if k != "date"}})
    r_feel = spearman([p[0] for p in pairs], [-p[1] for p in pairs])
    morn = [(d.get("base", d["score"]), d["answers"]["feel"]) for d in ds
            if isinstance((d.get("answers") or {}).get("feel"), (int, float))]
    r_morn = spearman([m[0] for m in morn], [m[1] for m in morn])
    # illness: each reported sick day (first of a run) is caught if an alarm fired that day or the 2 before
    idx = {d["date"]: i for i, d in enumerate(days)}
    sick = [d["date"] for d in ds if (d.get("answers") or {}).get("sick")]
    onsets = [x for x in sick if (dt.date.fromisoformat(x) - dt.timedelta(days=1)).isoformat() not in sick]
    caught = sum(1 for x in onsets if any(days[j].get("alarm") for j in range(max(0, idx[x] - 2), idx[x] + 1)))
    alarms = [d["date"] for d in ds if d.get("alarm")]
    false = sum(1 for a in alarms if not any(
        (dt.date.fromisoformat(a) + dt.timedelta(days=k)).isoformat() in sick for k in range(0, 4)))
    kinds = {}
    for n in notes:
        kinds[n.get("kind")] = kinds.get(n.get("kind"), 0) + 1
    seq = [d["score"] for d in ds]
    jump = round(st.mean(abs(a - b) for a, b in zip(seq, seq[1:])), 1) if len(seq) >= 5 else None
    bands = {}
    for d in ds:
        bands[d["band"]] = bands.get(d["band"], 0) + 1

    checks = []
    def add(key, name, status, text):
        checks.append({"key": key, "name": name, "status": status, "text": text})
    if r_feel is None:
        add("feel", "Score vs session feel", "wait", f"{len(pairs)} rated sessions so far: the match needs at least 5.")
    else:
        add("feel", "Score vs session feel", "early" if len(pairs) < 10 else "ok" if r_feel >= .3 else "watch" if r_feel >= .1 else "bad",
            f"Match {r_feel:+.2f} over {len(pairs)} sessions: " + ("higher-score days do feel better." if r_feel >= .3 else
            "a weak link so far." if r_feel >= .1 else "no real link yet: if it stays like this the weights need retuning."))
    if r_morn is None:
        add("morning", "Score vs how you feel on waking", "wait", f"{len(morn)} check-ins so far: needs at least 5.")
    else:
        add("morning", "Score vs how you feel on waking", "early" if len(morn) < 10 else "ok" if r_morn >= .3 else "watch" if r_morn >= .1 else "bad",
            f"Match {r_morn:+.2f} over {len(morn)} mornings, using the score before your answer is added.")
    if onsets:
        add("illness", "Early warning before illness", "ok" if caught == len(onsets) else "watch" if caught else "bad",
            f"{caught} of {len(onsets)} times you reported being ill, an alarm had fired that day or in the 2 days before."
            + (f" {false} alarm{'s' if false != 1 else ''} without illness." if alarms else ""))
    else:
        add("illness", "Early warning before illness", "wait" if not alarms else "watch" if false > 2 else "ok",
            "No illness reported so far." + (f" {len(alarms)} alarm{'s' if len(alarms) != 1 else ''} fired: if you were fine, note it with “Score doesn't feel right?”." if alarms else ""))
    hi, lo = kinds.get("too_high", 0), kinds.get("too_low", 0)
    if hi + lo < 3:
        add("notes", "Your notes", "wait", f"{hi + lo} note{'s' if hi + lo != 1 else ''} on the score so far.")
    else:
        lop = max(hi, lo) / (hi + lo)
        add("notes", "Your notes", "bad" if lop >= .75 and hi + lo >= 5 else "watch" if lop >= .75 else "ok",
            f"{hi} “too high” and {lo} “too low”" + (": clearly one-sided, the score may be offset." if lop >= .75 else ": no consistent bias."))
    if jump is None:
        add("stability", "Stability", "wait", "Needs at least 5 days.")
    else:
        add("stability", "Stability", "ok" if jump <= 10 else "watch" if jump <= 15 else "bad",
            f"It moves {jump} points a day on average" + (": steady, it follows trends rather than noise." if jump <= 10 else
            ": a bit jumpy." if jump <= 15 else ": too jumpy, single nights weigh too much."))
    if len(ds) >= 10:
        share = lambda b: bands.get(b, 0) / len(ds)
        normal, verylow = share("Normal") + share("Super") * .5, share("Very low")
        add("spread", "Spread across bands", "bad" if verylow > .3 else "watch" if verylow > .15 or normal < .35 else "ok",
            ", ".join(f"{b} {round(share(b) * 100)}%" for b in ("Super", "Normal", "Low", "Very low") if bands.get(b)) + ".")
    done = len(pairs) >= VALIDATION_TARGET and len(ds) >= 28
    bad = [c for c in checks if c["status"] == "bad"]
    if not done:
        verdict = ("collecting", "Keep rating your sessions in Intervals (1 strong … 5 weak): each rating makes the check more reliable.")
    elif bad:
        verdict = ("retune", "Enough data: " + ", ".join(c["name"].lower() for c in bad) + " point to retuning the score.")
    else:
        verdict = ("valid", "Enough data, and the score holds up: it can be trusted as it is.")
    allp = [(d["score"], st.mean([w["feel"] for w in d.get("workouts", []) if isinstance(w.get("feel"), (int, float))]))
            for d in days if d.get("score") is not None and d["date"] < since
            and any(isinstance(w.get("feel"), (int, float)) for w in d.get("workouts", []))]
    history = {"n": len(allp), "r": spearman([p[0] for p in allp], [-p[1] for p in allp]),
               "from": next((d["date"] for d in days if d.get("score") is not None), None)}
    return {"since": since, "n": len(pairs), "days": len(ds), "target": VALIDATION_TARGET, "history": history, "r": r_feel, "r_morning": r_morn,
            "by_band": {k: {"n": len(v), "feel": round(st.mean(v), 2)} for k, v in by_band.items()},
            "notes": notes, "checks": checks, "verdict": {"state": verdict[0], "text": verdict[1]}}


BANDS = [(80, "Super", "Recovery is above your usual: a good day to go for it if you feel it."),
         (60, "Normal", "Recovery is in your usual range: train as planned and stay tuned to how it feels."),
         (50, "Low", "Recovery is below your usual: see how the legs respond."),
         (0, "Very low", "Recovery is well below your usual: keep an eye on how you feel today.")]


def band(score):
    for lim, name, advice in BANDS:
        if score >= lim:
            return name, advice


def alarm_flags(comp):
    """(breathing well above normal, low HRV + high sleeping HR together) for one night's components."""
    hz = comp.get("hrv", {}).get("z_night")
    rz = comp.get("rhr", {}).get("z")
    resp_hi = (comp.get("resp", {}).get("z_raw") or 0) > 2
    return resp_hi, (hz is not None and rz is not None and hz < -1 and rz < -1)


def short_night(comp):
    s = comp.get("sleep") or {}
    return s.get("value") is not None and s.get("lo") is not None and s["value"] < s["lo"]


def modifier(ans):
    """Optional check-in: at most ±15 points; illness caps the score at 49."""
    if not ans:
        return 0, False
    mod = 0.0
    if ans.get("feel"):
        mod += (ans["feel"] - 3) * 5      # how recovered the body feels
    if ans.get("sleep"):
        mod += (ans["sleep"] - 3) * 2.5   # how rested on waking
    sick = bool(ans.get("sick"))
    if sick:
        mod -= 10
    return clip(mod, -15, 15), sick


def explain(comp):
    names = {"hrv": "HRV", "rhr": "sleeping heart rate", "sleep": "sleep", "load": "training load",
             "resp": "breathing rate"}
    if not comp:
        return ""
    ranked = sorted(((comp[k]["z"], k) for k in comp), key=lambda t: t[0])
    lo, hi = ranked[0], ranked[-1]
    parts = []
    if lo[0] < -0.3:
        parts.append(f"{names[lo[1]].capitalize() if lo[1] != 'hrv' else 'HRV'} is holding you back")
    if hi[0] > 0.3 and hi[1] != lo[1]:
        parts.append(f"{names[hi[1]]} is on your side")
    if not parts:
        return "Every signal is within your normal range."
    s = ", ".join(parts)
    return s[0].upper() + s[1:] + "."


SPORTS = {"Ride": "Cycling", "VirtualRide": "Cycling", "GravelRide": "Cycling", "MountainBikeRide": "Cycling",
          "EBikeRide": "Cycling", "Velomobile": "Cycling",
          "Run": "Running", "VirtualRun": "Running", "TrailRun": "Running",
          "WeightTraining": "Strength", "Workout": "Strength", "Crossfit": "Strength", "Pilates": "Strength",
          "Yoga": "Yoga", "Hike": "Hiking", "Walk": "Walking", "Swim": "Swimming", "OpenWaterSwim": "Swimming",
          "NordicSki": "Skiing", "AlpineSki": "Skiing", "BackcountrySki": "Skiing", "Rowing": "Rowing",
          "VirtualRow": "Rowing", "RockClimbing": "Climbing", "Soccer": "Football"}


def sport_name(t):
    if t in SPORTS:
        return SPORTS[t]
    return re.sub(r"(?<!^)(?=[A-Z])", " ", t or "Other").strip() or "Other"


def volume(activities):
    """Minutes per sport per day, for weekly/monthly/yearly totals and the streak."""
    out = {}
    for a in activities:
        d = (a.get("start_date_local") or "")[:10]
        m = round((a.get("moving_time") or a.get("elapsed_time") or 0) / 60)
        if not d or m <= 0:
            continue
        sp = sport_name(a.get("type"))
        day = out.setdefault(d, {})
        day[sp] = day.get(sp, 0) + m
    return out


def distance(activities):
    """Kilometres per sport per day (only sports with a distance), for the distance history and the gear counters."""
    out = {}
    for a in activities:
        d, km = (a.get("start_date_local") or "")[:10], (a.get("distance") or 0) / 1000
        if not d or km < 0.05:
            continue
        sp = sport_name(a.get("type"))
        day = out.setdefault(d, {})
        day[sp] = round(day.get(sp, 0) + km, 2)
    return out


def distance_indoor(activities):
    """Indoor cycling km per day (trainer, Zwift): gear such as a road chain may leave them out."""
    out = {}
    for a in activities:
        d, km = (a.get("start_date_local") or "")[:10], (a.get("distance") or 0) / 1000
        if d and km >= 0.05 and sport_name(a.get("type")) == "Cycling" and (a.get("trainer") or "Virtual" in (a.get("type") or "")):
            out[d] = round(out.get(d, 0) + km, 2)
    return out


def calendar(activities):
    """Every session since 1 January of last year, compact, for the calendar in Training."""
    out = []
    for a in sorted(activities, key=lambda a: a.get("start_date_local") or ""):
        d = (a.get("start_date_local") or "")[:10]
        m = round((a.get("moving_time") or a.get("elapsed_time") or 0) / 60)
        if not d or m <= 0:
            continue
        first = lambda *ks: next((a[k] for k in ks if a.get(k) not in (None, 0)), None)
        row = {"d": d, "id": a.get("id"), "n": a.get("name"), "s": sport_name(a.get("type")), "m": m,
               "t": (a.get("start_date_local") or "")[11:16] or None,
               "km": round(a["distance"] / 1000, 1) if (a.get("distance") or 0) >= 50 else None,
               "load": round(a["icu_training_load"]) if a.get("icu_training_load") else None,
               "w": first("icu_average_watts", "average_watts"), "np": first("icu_weighted_avg_watts", "weighted_average_watts"),
               "hr": first("average_heartrate"), "el": round(a["total_elevation_gain"]) if a.get("total_elevation_gain") else None,
               "kj": round(a["icu_joules"] / 1000) if a.get("icu_joules") else None,
               "feel": a.get("feel"), "rpe": a.get("icu_rpe"), "in": bool(a.get("trainer")) or None}
        out.append({k: v for k, v in row.items() if v is not None})
    return out


def week_summary(done, plans, today, n=6):
    """Current week day by day (done vs planned) plus totals for the last n weeks."""
    monday = today - dt.timedelta(days=today.weekday())
    def day_stats(d):
        ws = [w for w in done.get(d, []) if w.get("type")]
        doneev = {w.get("event") for w in ws if w.get("event")}
        ps = plans.get(d, [])
        return {"date": d,
                "done_min": sum(w["minutes"] or 0 for w in ws), "done_load": round(sum(w.get("load") or 0 for w in ws)),
                "done_n": len(ws),
                "plan_min": sum(p.get("minutes") or 0 for p in ps), "plan_load": round(sum(p.get("load") or 0 for p in ps)),
                "plan_n": len(ps), "missed": d < today.isoformat() and bool(ps) and not ws}
    current = [day_stats((monday + dt.timedelta(days=i)).isoformat()) for i in range(7)]
    hist = []
    for k in range(n - 1, -1, -1):
        start = monday - dt.timedelta(weeks=k)
        ds = [(start + dt.timedelta(days=i)).isoformat() for i in range(7)]
        ws = [w for d in ds for w in done.get(d, []) if w.get("type")]
        hist.append({"start": start.isoformat(), "minutes": sum(w["minutes"] or 0 for w in ws),
                     "load": round(sum(w.get("load") or 0 for w in ws)), "n": len(ws)})
    return {"start": monday.isoformat(), "days": current, "history": hist}


def match_plans(plans, done):
    """Mark planned sessions as done: paired in Intervals, or same day and same sport, or same name."""
    out = {}
    for d, ps in plans.items():
        ws = [w for w in done.get(d, []) if w.get("type")]
        used = set()
        res = []
        for p in ps:
            hit = None
            for k, w in enumerate(ws):
                if k not in used and w.get("event") and w["event"] == p.get("id"):
                    hit = k
            if hit is None:
                for k, w in enumerate(ws):
                    if k in used:
                        continue
                    same_sport = p.get("type") and sport_name(p["type"]) == sport_name(w["type"])
                    same_name = (p.get("name") or "").strip().lower() == (w.get("name") or "").strip().lower()
                    if same_sport or same_name:
                        hit = k
                        break
            if hit is not None:
                used.add(hit)
            res.append({**p, "done": hit is not None, "done_id": ws[hit].get("id") if hit is not None else None})
        out[d] = res
    return out


def add_fuel(activities, done, plans, rest, hrmax):
    """Attach the fuelling model's inputs (energy and carbohydrate share, see fuel.py) to every finished session
    and to every planned one, so the app can say what a session burned and what to eat during and after it."""
    raw = {a.get("id"): a for a in activities}
    rides = sorted((a for a in activities if "Ride" in (a.get("type") or "") and a.get("icu_ftp")),
                   key=lambda a: a.get("start_date_local") or "")
    ftp = rides[-1]["icu_ftp"] if rides else None
    per_min = {}                                        # typical energy per minute of the other sports
    for a in sorted(activities, key=lambda a: a.get("start_date_local") or "")[-200:]:
        if a.get("type") and "Ride" not in a["type"] and a.get("calories") and (a.get("moving_time") or 0) >= 900:
            per_min.setdefault(sport_name(a["type"]), []).append(a["calories"] / (a["moving_time"] / 60))
    per_min = {k: st.median(v[-10:]) for k, v in per_min.items()}
    for ws in done.values():
        for w in ws:
            f = fuel.session(raw.get(w.get("id")) or {}, rest, hrmax, ftp)
            if f:
                w["fuel"] = f
    for ps in plans.values():
        for p in ps:
            f = fuel.planned(p, ftp, per_min.get(sport_name(p["type"])) if p.get("type") else None)
            if f:
                p["fuel"] = f


def week_review(days, fit, start, end):
    """Summary of one week against the week before it."""
    def stats(a, b):
        ds = [d for d in days if a.isoformat() <= d["date"] <= b.isoformat()]
        avg = lambda xs: round(st.mean(xs)) if xs else None
        ws = [w for d in ds for w in d.get("workouts", []) if w.get("type")]
        return {"recovery": avg([d["score"] for d in ds if d.get("score") is not None]),
                "sleep": avg([d["sleep_score"]["score"] for d in ds if (d.get("sleep_score") or {}).get("score") is not None]),
                "hours": round(st.mean([d["sleep_score"]["hours"] for d in ds if (d.get("sleep_score") or {}).get("hours")]), 2)
                if any((d.get("sleep_score") or {}).get("hours") for d in ds) else None,
                "strain": avg([d["strain"]["score"] for d in ds if (d.get("strain") or {}).get("score") is not None]),
                "minutes": sum(w.get("minutes") or 0 for w in ws), "sessions": len(ws),
                "load": round(sum(w.get("load") or 0 for w in ws)), "days": len(ds)}
    cur = stats(start, end)
    prev = stats(start - dt.timedelta(days=7), start - dt.timedelta(days=1))
    ser = {x["date"]: x for x in fit.get("series", [])}
    def change(k):
        a, b = ser.get((start - dt.timedelta(days=1)).isoformat(), {}).get(k), ser.get(end.isoformat(), {}).get(k)
        return round(b - a, 1) if a is not None and b is not None else None
    markers = {k: change(k) for k in ("vo2max", "ftp", "easy_pace")}
    bits = []
    if cur["recovery"] is not None:
        diff = cur["recovery"] - prev["recovery"] if prev["recovery"] is not None else None
        bits.append(f"Recovery averaged {cur['recovery']}" + (f" ({'+' if diff >= 0 else ''}{diff} vs last week)" if diff is not None else ""))
    if cur["hours"]:
        h, m = divmod(round(cur["hours"] * 60), 60)
        bits.append(f"sleep {h}h{m:02d} a night")
    if cur["sessions"]:
        h, m = divmod(cur["minutes"], 60)
        bits.append(f"{cur['sessions']} session{'s' if cur['sessions'] != 1 else ''}, {h}h{m:02d} of training")
    head = ", ".join(bits)
    return {"start": start.isoformat(), "end": end.isoformat(), "cur": cur, "prev": prev, "markers": markers,
            "headline": (head[0].upper() + head[1:] + ".") if head else ""}


def build(wellness, activities, events, answers, today, streams=None, notes=None, gdays=None):
    streams = streams or {}
    notes = notes or {}
    gdays = gdays or {}
    rows = []
    for w in sorted(wellness, key=lambda x: x["id"]):
        rows.append({"date": w["id"], "hrv": w.get("hrv"), "rhr": w.get("restingHR"),
                     "sleep": (w["sleepSecs"] / 3600) if w.get("sleepSecs") else None,
                     "ctl": w.get("ctl"), "atl": w.get("atl"),
                     "sleep_score": w.get("sleepScore")})
    for i, r in enumerate(rows):
        r["comp"] = components(rows, i)
        r["raw"] = raw_score(r["comp"])
    raws = [r["raw"] for r in rows[-180:] if r["raw"] is not None]
    mu, sigma = (st.mean(raws), max(st.stdev(raws), 0.05)) if len(raws) >= 30 else (0.0, 1.0)
    rowmap = {r["date"]: (i, r) for i, r in enumerate(rows)}

    def legacy(d):
        if d not in rowmap or rowmap[d][1]["raw"] is None:
            return None
        return round(clip(70 + 12 * (rowmap[d][1]["raw"] - mu) / sigma, 1, 100))

    # ---------------- new engine on Garmin data, over a continuous calendar
    first = min([r["date"] for r in rows] + sorted(gdays)[:1] + [today.isoformat()])
    n = (today - dt.date.fromisoformat(first)).days + 1
    dates = [(today - dt.timedelta(days=n - 1 - k)).isoformat() for k in range(n)]

    def form_prev(i):
        if i == 0 or dates[i - 1] not in rowmap:
            return None
        p = rowmap[dates[i - 1]][1]
        if not p.get("ctl") or p.get("atl") is None:
            return None
        return {"form": (p["ctl"] - p["atl"]) / p["ctl"] * 100, "ctl": p["ctl"], "atl": p["atl"]}

    done = {}
    keep_from = (today - dt.timedelta(days=KEEP_DAYS)).isoformat()
    for a in activities:
        d = (a.get("start_date_local") or "")[:10]
        if d and d >= keep_from:
            done.setdefault(d, []).append(summary(a, streams))
    plans = match_plans(plans_by_day(events), done)

    eng = {}
    for i, d in enumerate(dates):
        if not gdays:
            break
        sl = engine.sleep_score(dates, gdays, i)
        comp = engine.recovery_components(dates, gdays, i, sl, form_prev(i))
        eng[d] = {"sleep": sl, "comp": comp, "raw": engine.raw_recovery(comp),
                  "strain": engine.strain_score(dates, gdays, i, sum(w.get("load") or 0 for w in done.get(d, [])))}
    eraws = [e["raw"] for d, e in eng.items() if e["raw"] is not None and d >= dates[max(0, len(dates) - 180)]]
    emu, esig = (st.mean(eraws), max(st.stdev(eraws), 0.05)) if len(eraws) >= 30 else (0.0, 0.7)

    days = []
    for d in dates[-KEEP_DAYS:]:
        r = rowmap.get(d, (None, {}))[1]
        j = rowmap[d][0] if d in rowmap else None
        e = eng.get(d)
        prev_ctl = rows[j - 1].get("ctl") if j else (rows[-1].get("ctl") if rows else None)
        item = {"date": d, "workouts": done.get(d, []), "plan": plans.get(d, []), "answers": answers.get(d),
                "note": notes.get(d),
                "ctl": round(r["ctl"], 1) if r.get("ctl") is not None else None,
                "atl": round(r["atl"], 1) if r.get("atl") is not None else None}
        item["sleep_score"] = (e or {}).get("sleep") or (sleep_score(rows, j) if j is not None else None)
        item["strain"] = (e or {}).get("strain") or strain(sum(w.get("load") or 0 for w in done.get(d, [])), prev_ctl)
        if e and e["raw"] is not None:
            comp, base, model = e["comp"], clip(70 + 12 * (e["raw"] - emu) / esig, 1, 100), "garmin"
        elif j is not None and r.get("raw") is not None:
            comp, base, model = r["comp"], clip(70 + 12 * (r["raw"] - mu) / sigma, 1, 100), "intervals"
        else:
            days.append(item)
            continue
        flags = alarm_flags(comp)
        resp_hi, pair = flags
        short = short_night(comp)
        if resp_hi or pair:
            # One night out of range is not enough when it comes on its own or after a short night:
            # breathing alone needs a second night or a clear HRV/heart-rate signal beside it, and after a
            # short night (below your minimum) any alarm needs the night before to agree, since sleep loss
            # by itself lowers HRV and raises heart rate and breathing.
            pi = dates.index(d) - 1
            pd = dates[pi] if pi >= 0 else None
            pe = eng.get(pd) if pd else None
            pcomp = pe["comp"] if pe and pe["raw"] is not None else (rowmap[pd][1].get("comp") if pd in rowmap else None)
            prev_resp, prev_pair = alarm_flags(pcomp or {})
            hz, rz = comp.get("hrv", {}).get("z_night"), comp.get("rhr", {}).get("z")
            strong = pair and hz < -2 and rz < -2          # far beyond what one short night does
            if short:
                resp_hi, pair = resp_hi and prev_resp, pair and (strong or prev_pair or prev_resp)
            else:
                resp_hi = resp_hi and (prev_resp or (hz is not None and hz < -1) or (rz is not None and rz < -1))
        alarm = resp_hi or pair
        mod, sick = modifier(answers.get(d))
        # A single night out of range with a check-in saying you feel well and have no symptoms is often a late,
        # heavy meal or a late night, not illness: the alarm stays (and counts in validation) but doesn't cap
        # the score. A second night in a row keeps the cap.
        ans = answers.get(d) or {}
        pdate = (dt.date.fromisoformat(d) - dt.timedelta(days=1)).isoformat()
        prev_alarm = bool(days and days[-1]["date"] == pdate and days[-1].get("alarm"))
        lifted = alarm and not sick and not prev_alarm and (ans.get("feel") or 0) >= 4
        if alarm and not lifted:
            base = min(base, 49)
        final = clip(base + mod, 1, 100)
        if sick or (alarm and not lifted):
            final = min(final, 49)
        name, advice = band(final)
        warn = ("Breathing rate during sleep is well above your normal: often the first sign of a cold. " if resp_hi
                else "Low HRV and high sleeping heart rate together: a classic early warning. " if alarm
                else "Short night: HRV, heart rate and breathing reflect the missing sleep. " if short and any(flags)
                else "")
        if lifted:
            warn += "You feel well, so the score isn't capped for one night: if it repeats tomorrow it will be. "
        item.update({
            "score": round(final), "base": round(base), "mod": round(mod), "alarm": alarm,
            "band": name, "advice": advice, "model": model, "legacy": legacy(d),
            "why": warn + explain(comp),
            "comp": {k: {**{kk: vv for kk, vv in v.items() if kk not in ("z", "z_night", "z_raw")},
                         "sub": sub(v["z"])} for k, v in comp.items()},
        })
        days.append(item)

    upcoming = {d: p for d, p in plans.items() if d >= today.isoformat()}
    weeks = week_summary(done, plans, today)
    recent = dates[-30:]
    rests = [v for v in (engine.night_hr(gdays.get(d) or {}) for d in recent) if v] or \
            [r["rhr"] for r in rows[-30:] if r.get("rhr")]
    hrmax = max([(v.get("hr") or {}).get("max") or 0 for v in gdays.values()] +
                [a.get("max_heartrate") or 0 for a in activities] + [0])
    year = [(today - dt.timedelta(days=k)).isoformat() for k in range(FITNESS_DAYS - 1, -1, -1)]
    fit = fitness.series(activities, st.median(rests) if rests else None, hrmax if hrmax >= 150 else None, year)
    add_fuel(activities, done, plans, fit.get("rest"), fit.get("hrmax"))
    data_days = days
    monday = today - dt.timedelta(days=today.weekday())
    reviews = [week_review(data_days, fit, monday, today), week_review(data_days, fit, monday - dt.timedelta(days=7),
                                                                      monday - dt.timedelta(days=1))]
    return {"generated_at": dt.datetime.now(TZ).isoformat(timespec="minutes"),
            "week_review": reviews[0], "last_week_review": reviews[1],
            "today": today.isoformat(),
            "calibration": {"mu": emu if eng else mu, "sigma": esig if eng else sigma,
                            "n": len(eraws) if eng else len(raws)},
            "weights": engine.WEIGHTS if eng else WEIGHTS, "days": days, "upcoming": upcoming, "weeks": weeks,
            "volume": volume(activities), "km": distance(activities), "km_in": distance_indoor(activities),
            "calendar": calendar(activities), "validation": validation(days), "source": "garmin" if gdays else "intervals",
            "fitness": fit, "energy": energy.build(gdays, days, today)}


def widget_data(data):
    """What the Android widget shows: today's score, band, sleep and strain. A small file of its own, so the
    widget doesn't download the whole data set every quarter of an hour."""
    d = next((x for x in data["days"] if x["date"] == data["today"]), {})
    return {"date": data["today"], "score": d.get("score"), "band": d.get("band"),
            "sleep": (d.get("sleep_score") or {}).get("score"), "strain": (d.get("strain") or {}).get("score"),
            "alarm": bool(d.get("alarm")), "generated_at": data["generated_at"]}


def main():
    today = dt.datetime.now(TZ).date()
    pw = os.environ["READINESS_PASSPHRASE"]
    wellness, activities, events, streams = load_data(today)
    cache = engine.load_cache(pw, decrypt)
    gdays = {}
    try:
        n = mailbox.collect(cache, pw, decrypt)
        if n:
            print(f"mailbox: {n} new message(s)")
    except Exception as e:
        print("mailbox skipped:", type(e).__name__)
    if os.environ.get("GARMIN_API_KEY"):
        errors = []
        hrmax_hint = max([a.get("max_heartrate") or 0 for a in activities] + [0])
        try:
            cache = engine.refresh(cache, today, errors, hrmax_hint)
        except SystemExit as e:
            errors.append(str(e))
        for e in sorted(set(errors))[:10]:
            print("garmin:", e[:160])
        gdays = cache.get("days", {})
        cache["garmin_auth_error"] = any(" 401" in e or " 403" in e or "token" in e.lower() for e in errors)
        print(f"garmin: {len(gdays)} days cached, {sum(1 for v in gdays.values() if v.get('detail'))} with detail")
    # power summaries of the rides (best efforts, CP, durability, time by intensity), read once per ride
    if not os.environ.get("FIXTURE_DIR"):
        aid = os.environ.get("INTERVALS_ATHLETE_ID") or "0"
        try:
            n = power.refresh(cache, activities, today,
                              lambda i: fetch(f"activity/{i}/streams.json", {"types": "watts"}), streams)
            if n:
                print(f"power: {n} new ride(s) analysed")
        except Exception as e:
            print("power skipped:", type(e).__name__)
    mail = cache.get("mail", {})
    answers = {**load_answers(pw), **mail.get("answers", {})}
    notes = {**load_notes(pw), **mail.get("notes", {})}
    data = build(wellness, activities, events, answers, today, streams, notes, gdays)
    data["athlete"] = athlete(wellness, mail, data["fitness"], run_lthr())
    prof = mail.get("profile") or {}             # height and sex sharpen the distance estimate
    data["energy"] = energy.build(gdays, data["days"], today, prof.get("height"), prof.get("sex"))
    try:
        data["power"] = power.build(cache.get("power"), activities, today)
    except Exception as e:
        data["power"] = None
        print("power summary skipped:", type(e).__name__)
    # best efforts: this season, last season and all time from Intervals, plus the history from our own ride summaries
    if not os.environ.get("FIXTURE_DIR"):
        aid = os.environ.get("INTERVALS_ATHLETE_ID") or "0"
        for curves in ("s0,s1,all", "s0,s1"):
            try:
                raw = fetch(f"athlete/{aid}/power-curves.json", {"type": "Ride", "curves": curves})
                if power.parse_curves(raw):
                    cache["curves"] = raw
                    break
            except SystemExit as e:
                print(f"power curves ({curves}) skipped: {str(e)[:80]}")
    try:
        best = power.best(cache.get("curves"), cache.get("power"), activities, today, cache.setdefault("best_acts", {}),
                          None if os.environ.get("FIXTURE_DIR") else
                          lambda i: fetch(f"activity/{i}", {}))
        if best:
            data["power"] = dict(data["power"] or {}, best=best)
    except Exception as e:
        print("best efforts skipped:", type(e).__name__)
    try:
        data["monthly"] = months.build(wellness, activities, gdays, data["days"], data["fitness"], today)
    except Exception as e:
        data["monthly"] = None
        print("monthly skipped:", type(e).__name__)
    try:
        data["dayflow"] = dayflow.build(gdays, data["days"], today, cache.get("hrmax"))
    except Exception as e:
        data["dayflow"] = None
        print("dayflow skipped:", type(e).__name__)
    # today's intake targets, recomputed on every run, and the Google Calendar event that carries them
    try:
        wts = {w["date"]: w["kg"] for w in data["athlete"]["weights"]}
        wts.update((mail.get("metrics") or {}).get("weight") or {})
        data["nutrition"] = nutrition.build(data, list(wts.items()), dt.datetime.now(TZ))
        if data["nutrition"]:
            log = ((mail.get("kv") or {}).get("rd_fd:" + data["today"]) or {}).get("v")
            data["nutrition"]["eaten"] = nutrition.eaten(log)
    except Exception as e:
        data["nutrition"] = None
        print("nutrition skipped:", type(e).__name__, str(e)[:120])
    if data.get("nutrition") and os.environ.get("GOOGLE_SA_KEY") and os.environ.get("GCAL_ID"):
        try:
            title, desc = nutrition.event_text(data["nutrition"])
            print("calendar:", gcal.upsert(os.environ["GOOGLE_SA_KEY"], os.environ["GCAL_ID"], data["today"], title, desc, cache))
        except Exception as e:
            code = getattr(e, "code", "")
            print("calendar skipped:", type(e).__name__, code)
    oldest = (today - dt.timedelta(days=400)).isoformat()
    data["journal"] = {"days": {d: o for d, o in (mail.get("journal") or {}).items() if d >= oldest},
                       "tags": mail.get("jtags")}
    data["tests"] = os.environ.get("TESTS_STATE") or None   # "status conclusion sha" of the latest Tests run
    # settings shared between devices, and the last 60 days of the food log (the cache keeps more)
    food_from = "rd_fd:" + (today - dt.timedelta(days=60)).isoformat()
    data["sync"] = {k: v for k, v in (mail.get("kv") or {}).items() if not k.startswith("rd_fd:") or k >= food_from}
    # personal Garmin key created on 3 Nov 2026 for one year
    data["garmin_key"] = {"expires": "2027-11-03", "error": bool(cache.get("garmin_auth_error"))}
    try:
        push.run(data, cache, pw, encrypt, decrypt, dt.datetime.now(TZ))
    except Exception as e:
        print("push skipped:", type(e).__name__, str(e)[:120])
    engine.save_cache(cache, pw, encrypt)
    os.makedirs("site", exist_ok=True)
    env = encrypt(data, pw, data_salt(pw))
    with open("site/data.enc", "w") as f:
        json.dump(env, f)
    with open("site/stamp.json", "w") as f:      # tiny file the app checks to know whether the data changed
        json.dump({"iv": env["iv"]}, f)
    with open("site/widget.enc", "w") as f:
        json.dump(encrypt(widget_data(data), pw, data_salt(pw)), f)
    stable = {k: v for k, v in data.items() if k != "generated_at"}
    fp = hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest() + "\n"
    with open("data.hash", "w") as f:
        f.write(fp)
    with open("site/deployed.txt", "w") as f:    # the workflow reads it back from the live site to spot a failed deploy
        f.write(fp)
    # self-check, public log: only presence and plausibility flags, never values
    for d in data["days"][-4:]:
        ss, sk, c = d.get("sleep_score") or {}, d.get("strain") or {}, d.get("comp") or {}
        flags = {
            "score": d.get("score") is not None and 1 <= d["score"] <= 100,
            "model": d.get("model"),
            "signals": ",".join(sorted(c)),
            "sleep_ok": bool(ss) and 3 <= ss.get("hours", 0) <= 13,
            "stages": ss.get("deep") is not None,
            "hypnogram": bool(ss.get("hyp")),
            "strain_hr": sk.get("trimp") is not None,
            "plans_done": f"{sum(1 for p in d.get('plan', []) if p.get('done'))}/{len(d.get('plan', []))}",
            "workouts": len(d.get("workouts", [])),
        }
        fs = next((x for x in data.get("fitness", {}).get("series", []) if x["date"] == d["date"]), {})
        flags.update({k: fs.get(k) is not None for k in ("vo2max", "ftp", "easy_pace")})
        if d["date"] == data["today"]:
            flags["energy"] = bool((data.get("energy") or {}).get("today"))
        flags["dayflow"] = d["date"] in ((data.get("dayflow") or {}).get("days") or {})
        print("check", d["date"], flags)
    last = data["days"][-1] if data["days"] else {}
    # the repository is public: log only what is present, never the values
    print(f"{last.get('date')}: score {'ready' if last.get('score') is not None else 'pending'} "
          f"({last.get('model', '-')}), sleep {'ready' if last.get('sleep_score') else '-'}, "
          f"strain {'ready' if last.get('strain') else '-'}")


if __name__ == "__main__":
    main()
