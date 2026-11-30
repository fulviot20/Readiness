"""Validation of the recovery model (public log: aggregate statistics only, never daily values or note text).

Pairs each day's morning components with how that day's sessions felt (Intervals feel 1 strong ... 5 weak)
and session RPE, then searches the weights that best rank the days, shrunk halfway to the current ones.
"""
import itertools, json, os, statistics as st, sys
sys.path.insert(0, ".")
import engine, readiness

SINCE = "2026-11-04"
pw = os.environ["READINESS_PASSPHRASE"]
data = readiness.decrypt(json.load(open("site/data.enc")), pw)
days = [d for d in data["days"] if d["date"] >= SINCE]


def spearman(x, y):
    return readiness.spearman(x, y)


rows = []
for d in days:
    ws = [w for w in d.get("workouts", []) if w.get("type")]
    feels = [w["feel"] for w in ws if isinstance(w.get("feel"), (int, float))]
    rpes = [w["rpe"] for w in ws if isinstance(w.get("rpe"), (int, float))]
    if d.get("score") is None or not feels:
        continue
    rows.append({"score": d["score"], "legacy": d.get("legacy"), "feel": st.mean(feels),
                 "rpe": st.mean(rpes) if rpes else None,
                 "sub": {k: v.get("sub") for k, v in (d.get("comp") or {}).items()}})

print(f"days since {SINCE}: {len(days)}, with score: {sum(1 for d in days if d.get('score') is not None)}, "
      f"with a rated session: {len(rows)}")
if len(rows) < 8:
    print("not enough rated sessions for a validation")
    sys.exit(0)

good = [-r["feel"] for r in rows]                     # higher = felt better
print("score vs feel (spearman):", spearman([r["score"] for r in rows], good))
leg = [r for r in rows if r["legacy"] is not None]
if len(leg) >= 8:
    print("old model vs feel:", spearman([r["legacy"] for r in leg], [-r["feel"] for r in leg]))
rr = [r for r in rows if r["rpe"] is not None]
if len(rr) >= 8:
    print("score vs RPE (negative = harder sessions felt easier on high scores):",
          spearman([r["score"] for r in rr], [r["rpe"] for r in rr]))
print("feel by band:", {b: (len(v), round(st.mean(v), 2)) for b, v in
                         ((b, [r["feel"] for r in rows if readiness.band(r["score"])[0] == b])
                          for b in ("Super", "Normal", "Low", "Very low")) if v})
for k in engine.WEIGHTS:
    xs = [(r["sub"].get(k), -r["feel"]) for r in rows if r["sub"].get(k) is not None]
    if len(xs) >= 8:
        print(f"  {k:5} n={len(xs):2} spearman={spearman([a for a, _ in xs], [b for _, b in xs])}")

# weight search: 0.05 steps, hrv at least 0.2, every component at least 0.05
keys = list(engine.WEIGHTS)
full = [r for r in rows if all(r["sub"].get(k) is not None for k in keys)]
best = None
steps = [x / 20 for x in range(1, 17)]
for combo in itertools.product(steps, repeat=len(keys) - 1):
    last = round(1 - sum(combo), 2)
    if last < 0.05:
        continue
    w = dict(zip(keys, list(combo) + [last]))
    if w["hrv"] < 0.2:
        continue
    sc = [sum(w[k] * r["sub"][k] for k in keys) for r in full]
    rho = spearman(sc, [-r["feel"] for r in full])
    if rho is not None and (best is None or rho > best[0]):
        best = (rho, w)
cur = spearman([sum(engine.WEIGHTS[k] * r["sub"][k] for k in keys) for r in full], [-r["feel"] for r in full])
print(f"complete days: {len(full)}; current weights rho={cur}")
if best:
    shrunk = {k: round((best[1][k] + engine.WEIGHTS[k]) / 2, 3) for k in keys}
    tot = sum(shrunk.values())
    shrunk = {k: round(v / tot, 2) for k, v in shrunk.items()}
    rho_s = spearman([sum(shrunk[k] * r["sub"][k] for k in keys) for r in full], [-r["feel"] for r in full])
    print("best fit:", best[1], "rho", round(best[0], 2))
    print("proposed (halfway to current):", shrunk, "rho", rho_s)

notes = data.get("validation", {}).get("notes", [])
notes = [n for n in notes if n["date"] >= SINCE]
print("notes:", len(notes), {k: sum(1 for n in notes if n.get("kind") == k) for k in ("too_high", "too_low", "signal", "other")})
print("notes by band:", {b: sum(1 for n in notes if n.get("score") is not None and readiness.band(n["score"])[0] == b)
                         for b in ("Super", "Normal", "Low", "Very low")})

vl = [d for d in days if d.get("score") is not None and d["score"] < 50]
print("very-low days:", len(vl), "capped by early warning:", sum(1 for d in vl if d.get("alarm")),
      "of which breathing:", sum(1 for d in vl if "Breathing" in (d.get("why") or "")),
      "| base score of capped days >= 60:", sum(1 for d in vl if d.get("alarm") and (d.get("base") or 0) >= 60))
