#!/usr/bin/env python3
"""Partite del giorno da API-Football (elenco), classifica e forma da football-data.org
(piano gratuito). Salva tutto in data.json."""
import json, os, re, sys, time, difflib, unicodedata
import urllib.error, urllib.parse, urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

KEY = os.environ.get("APIFOOTBALL_KEY")
FD_KEY = os.environ.get("FOOTBALLDATA_KEY")
if not KEY:
    sys.exit("Manca la variabile APIFOOTBALL_KEY")
if not FD_KEY:
    sys.exit("Manca la variabile FOOTBALLDATA_KEY")

BASE = "https://v3.football.api-sports.io"
FD_BASE = "https://api.football-data.org/v4"
TZ = ZoneInfo("Europe/Rome")
LEAGUES = {135: "Serie A", 39: "Premier League", 140: "La Liga", 78: "Bundesliga",
           61: "Ligue 1", 136: "Serie B", 2: "Champions League",
           3: "Europa League", 848: "Conference League"}
# id API-Football -> codice football-data.org (solo quelli del piano gratuito)
FD_CODES = {135: "SA", 39: "PL", 140: "PD", 78: "BL1", 61: "FL1", 2: "CL"}
ND = "n.d. (non disponibile col piano gratuito)"

today = datetime.now(TZ).strftime("%Y-%m-%d")


def load(name, default):
    try:
        with open(name, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(name, obj):
    with open(name, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def api_today():
    url = BASE + "/fixtures?" + urllib.parse.urlencode({"date": today, "timezone": "Europe/Rome"})
    req = urllib.request.Request(url, headers={"x-apisports-key": KEY})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    if data.get("errors"):
        print("Errore API-Football", data["errors"])
    return data.get("response", [])


def fd(path):
    """Chiamata a football-data.org (max 10 al minuto sul piano gratuito)."""
    req = urllib.request.Request(FD_BASE + path, headers={"X-Auth-Token": FD_KEY})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        print("Errore football-data", path, e.code)
        data = {}
    time.sleep(6.5)
    return data


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    stop = {"fc", "ac", "as", "cf", "sc", "afc", "ssc", "us", "ud", "rc", "ca", "sv", "calcio"}
    return " ".join(w for w in s.split() if w not in stop)


def find_team(name, teams):
    """teams: id -> insieme di nomi normalizzati. Restituisce l'id che somiglia di più."""
    n = norm(name)
    for tid, names in teams.items():
        if n in names:
            return tid
    for tid, names in teams.items():
        for x in names:
            if len(x) >= 4 and len(n) >= 4 and (x in n or n in x):
                return tid
    best, best_id = 0, None
    for tid, names in teams.items():
        for x in names:
            r = difflib.SequenceMatcher(None, n, x).ratio()
            if r > best:
                best, best_id = r, tid
    return best_id if best >= 0.8 else None


def load_league(code):
    """Classifica e forma recente di un campionato."""
    table, teams, form = {}, {}, {}
    st = fd(f"/competitions/{code}/standings")
    for s in st.get("standings", []):
        if s.get("type") != "TOTAL":
            continue
        for row in s.get("table", []):
            t = row["team"]
            table[t["id"]] = row
            teams[t["id"]] = {norm(t.get("name")), norm(t.get("shortName")), norm(t.get("tla"))} - {""}
    ms = fd(f"/competitions/{code}/matches?status=FINISHED").get("matches", [])
    ms.sort(key=lambda m: m["utcDate"])
    for m in ms:
        gh, ga = m["score"]["fullTime"]["home"], m["score"]["fullTime"]["away"]
        if gh is None or ga is None:
            continue
        for tid, gf, gs in ((m["homeTeam"]["id"], gh, ga), (m["awayTeam"]["id"], ga, gh)):
            form.setdefault(tid, []).append((gf, gs))
    return table, teams, form


def team_text(name, tid, table, form):
    if tid is None or tid not in table:
        return f"{name}: n.d."
    r = table[tid]
    txt = f"{name}: {r['position']}º posto, {r['points']} punti in {r['playedGames']} gare"
    last = form.get(tid, [])[-5:]
    if last:
        letters = " ".join("V" if a > b else "N" if a == b else "P" for a, b in last)
        fatti = sum(a for a, _ in last) / len(last)
        subiti = sum(b for _, b in last) / len(last)
        txt += f"\n   ultime {len(last)}: {letters} · gol fatti {fatti:.1f}, subiti {subiti:.1f} a gara"
    return txt


def main():
    fixtures = [f for f in api_today() if f["league"]["id"] in LEAGUES]
    print(f"{len(fixtures)} partite oggi")
    by_league = {}
    for f in fixtures:
        by_league.setdefault(f["league"]["id"], []).append(f)

    out = []
    for lid in sorted(by_league):
        table, teams, form = {}, {}, {}
        code = FD_CODES.get(lid)
        if code:
            try:
                table, teams, form = load_league(code)
            except Exception as e:
                print("Errore campionato", code, e)
        for f in by_league[lid]:
            h, a = f["teams"]["home"], f["teams"]["away"]
            hid = find_team(h["name"], teams) if teams else None
            aid = find_team(a["name"], teams) if teams else None
            out.append({
                "comp": f"{LEAGUES[lid]} · {f['league'].get('round', '')}".strip(" ·"),
                "time": datetime.fromisoformat(f["fixture"]["date"]).astimezone(TZ).strftime("%H:%M"),
                "home": h["name"], "away": a["name"],
                "why": "",
                "rank": team_text(h["name"], hid, table, form) + "\n" + team_text(a["name"], aid, table, form),
                "abs": ND, "xg": ND, "corners": ND, "cards": ND, "ref": ND,
            })
    out.sort(key=lambda m: m["time"])
    days = load("data.json", {})
    days[today] = out
    save("data.json", days)
    print(f"Salvate {len(out)} partite")


if __name__ == "__main__":
    main()
