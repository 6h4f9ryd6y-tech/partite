#!/usr/bin/env python3
"""Scarica le partite del giorno da API-Football (piano gratuito, 100 richieste/giorno)
e salva classifica, indisponibili, xG, corner, ammonizioni e arbitro in data.json.
Le statistiche delle partite già giocate sono conservate in cache.json: ogni giorno
si scaricano solo quelle nuove."""
import json, os, sys, time, urllib.parse, urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

KEY = os.environ.get("APIFOOTBALL_KEY")
if not KEY:
    sys.exit("Manca la variabile APIFOOTBALL_KEY")

BASE = "https://v3.football.api-sports.io"
SEASON = 2026
LIMIT = 95  # margine di sicurezza sotto le 100 richieste giornaliere
TZ = ZoneInfo("Europe/Rome")
LEAGUES = {135: "Serie A", 39: "Premier League", 140: "La Liga", 78: "Bundesliga",
           61: "Ligue 1", 136: "Serie B", 2: "Champions League",
           3: "Europa League", 848: "Conference League"}
# Squadre da servire per prime se la quota non basta per tutto
PRIORITY = {"Juventus", "AC Milan", "Milan", "Inter", "Napoli", "AS Roma", "Roma",
            "Atalanta", "Lazio", "Fiorentina"}

used = 0


def api(path, **params):
    """Una chiamata all'API. Conta le richieste e si ferma al limite."""
    global used
    if used >= LIMIT:
        raise RuntimeError("limite richieste raggiunto")
    url = BASE + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"x-apisports-key": KEY})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    used += 1
    time.sleep(2.5)  # rispetta il limite al minuto
    if data.get("errors"):
        print("Errore API", path, params, data["errors"])
    return data.get("response", [])


def load(name, default):
    try:
        with open(name, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(name, obj):
    with open(name, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def avg(vals):
    vals = [v for v in vals if v is not None]
    return (sum(vals) / len(vals), len(vals)) if vals else (None, 0)


def fmt(pair):
    a, n = pair
    return "n.d." if a is None else f"{a:.2f} ({n} gare)"


cache = load("cache.json", {})   # id partita -> dati statistici
days = load("data.json", {})     # data -> elenco partite
today = datetime.now(TZ).strftime("%Y-%m-%d")


def update_cache(league_id):
    """Scarica le statistiche delle partite finite non ancora in cache."""
    finished = api("/fixtures", league=league_id, season=SEASON, status="FT-AET-PEN")
    missing = [str(x["fixture"]["id"]) for x in finished if str(x["fixture"]["id"]) not in cache]
    for i in range(0, len(missing), 20):
        batch = missing[i:i + 20]
        for fx in api("/fixtures", ids="-".join(batch)):
            stats = {}
            for s in fx.get("statistics") or []:
                d = {x["type"]: x["value"] for x in s["statistics"]}
                stats[str(s["team"]["id"])] = {
                    "corners": num(d.get("Corner Kicks")),
                    "yellow": num(d.get("Yellow Cards")),
                    "xg": num(d.get("expected_goals")),
                }
            cache[str(fx["fixture"]["id"])] = {
                "home": fx["teams"]["home"]["id"], "away": fx["teams"]["away"]["id"],
                "ref": (fx["fixture"].get("referee") or "").split(",")[0].strip(),
                "stats": stats,
            }
        save("cache.json", cache)  # salva a ogni blocco: niente va perso


def team_avg(team_id, venue, key):
    rows = []
    for c in cache.values():
        if c[venue] == team_id:
            rows.append((c["stats"].get(str(team_id)) or {}).get(key))
    return avg(rows)


def ref_avg_yellow(name):
    if not name:
        return None, 0
    rows = []
    for c in cache.values():
        if c["ref"] == name:
            ys = [v.get("yellow") for v in c["stats"].values()]
            if ys and all(y is not None for y in ys):
                rows.append(sum(ys))
    return avg(rows)


def rank_text(table, team_id):
    t = table.get(team_id)
    if not t:
        return "n.d."
    txt = f"{t['rank']}º posto, {t['points']} punti in {t['all']['played']} gare"
    if t.get("description"):
        txt += f" · {t['description']}"
    return txt


def main():
    fixtures = [f for f in api("/fixtures", date=today, timezone="Europe/Rome")
                if f["league"]["id"] in LEAGUES]
    print(f"{len(fixtures)} partite oggi")

    by_league = {}
    for f in fixtures:
        by_league.setdefault(f["league"]["id"], []).append(f)

    def has_priority(lid):
        return any(f["teams"][s]["name"] in PRIORITY for f in by_league[lid] for s in ("home", "away"))

    order = sorted(by_league, key=lambda l: (not has_priority(l), l))
    out = []
    for lid in order:
        try:
            update_cache(lid)
            table = {}
            for item in api("/standings", league=lid, season=SEASON):
                for tab in item["league"]["standings"]:
                    for t in tab:
                        table[t["team"]["id"]] = t
            inj = {}
            for p in api("/injuries", league=lid, season=SEASON, date=today):
                inj.setdefault(p["team"]["id"], []).append(
                    f"{p['player']['name']} ({p['player'].get('reason') or p.get('type') or 'n.d.'})")
        except RuntimeError as e:
            print("Stop:", e)
            table, inj = {}, {}
        for f in by_league[lid]:
            h, a = f["teams"]["home"], f["teams"]["away"]
            ref = (f["fixture"].get("referee") or "").split(",")[0].strip()
            ry = ref_avg_yellow(ref)
            out.append({
                "comp": f"{LEAGUES[lid]} · {f['league'].get('round', '')}".strip(" ·"),
                "time": datetime.fromisoformat(f["fixture"]["date"]).astimezone(TZ).strftime("%H:%M"),
                "home": h["name"], "away": a["name"],
                "why": "",
                "rank": f"{h['name']}: {rank_text(table, h['id'])}\n{a['name']}: {rank_text(table, a['id'])}",
                "abs": "\n".join(
                    f"{n}: {', '.join(inj.get(i, [])) or 'nessuno segnalato'}"
                    for n, i in ((h["name"], h["id"]), (a["name"], a["id"]))),
                "xg": f"{h['name']} in casa: {fmt(team_avg(h['id'], 'home', 'xg'))}\n"
                      f"{a['name']} in trasferta: {fmt(team_avg(a['id'], 'away', 'xg'))}",
                "corners": f"{h['name']} in casa: {fmt(team_avg(h['id'], 'home', 'corners'))}\n"
                           f"{a['name']} in trasferta: {fmt(team_avg(a['id'], 'away', 'corners'))}",
                "cards": f"{h['name']} in casa: {fmt(team_avg(h['id'], 'home', 'yellow'))}\n"
                         f"{a['name']} in trasferta: {fmt(team_avg(a['id'], 'away', 'yellow'))}",
                "ref": (f"{ref or 'non ancora designato'} · media gialli a partita: {fmt(ry)}"),
            })
    out.sort(key=lambda m: m["time"])
    days[today] = out
    save("data.json", days)
    print(f"Salvate {len(out)} partite. Richieste usate: {used}")


if __name__ == "__main__":
    main()
