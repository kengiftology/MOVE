"""MOVE PoCアプリのローカルサーバー。

- /            : 画面(index.html)
- /geocode?q=  : 住所・施設名検索(国土地理院APIを中継。CORS回避のためサーバー側で呼ぶ)
- /compare     : 標準/時短/裏道の3ルート比較(GraphHopperを呼び、信号数・実効時間を計算)

usage: python server.py  →  http://localhost:8080 が自動で開く
前提: GraphHopperサーバーが localhost:8989 で稼働していること
"""
import json
import math
import os
import pathlib
import urllib.parse
import urllib.request
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = pathlib.Path(__file__).parent
POC = HERE.parent
GH = "http://localhost:8989"
PORT = 8080

AVOID_TOLL = [{"if": "toll == ALL", "multiply_by": "0.05"}]
URA_PRIORITY = [{"if": "road_class == TRUNK || road_class == PRIMARY", "multiply_by": "0.5"}]
SIGNAL_COND = "prev_crossing == TRAFFIC_SIGNALS && crossing == TRAFFIC_SIGNALS"
RIGHT_COND = "change_angle >= 40 && change_angle <= 140"
RUSH_SPEED = [
    {"if": "road_class == TRUNK || road_class == PRIMARY", "multiply_by": "0.45"},
    {"if": "road_class == SECONDARY", "multiply_by": "0.6"},
    {"if": "road_class == TERTIARY || road_class == UNCLASSIFIED || road_class == RESIDENTIAL",
     "multiply_by": "0.85"},
]
RUSH_TURNS = [{"if": SIGNAL_COND, "add": "30"}, {"if": RIGHT_COND, "add": "15"}]
URA_TURNS = [{"if": SIGNAL_COND, "add": "30"}]

RIGHT_SIGNS = {2, 3}


def load_signals() -> dict:
    cells = {}
    with open(POC / "data" / "signals.csv", encoding="utf-8") as f:
        next(f)
        for line in f:
            _, la, lo = line.rstrip().split(",")
            la, lo = float(la), float(lo)
            cells[(round(la, 5), round(lo, 5))] = (la, lo)
    return cells


SIGNALS = load_signals()


def seg_km(pts, i, j):
    d = 0.0
    for n in range(i, min(j, len(pts) - 1)):
        lon1, lat1 = pts[n][:2]
        lon2, lat2 = pts[n + 1][:2]
        x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
        y = math.radians(lat2 - lat1)
        d += 6371.0 * math.hypot(x, y)
    return d


def gh_route(profile, a, b, cm):
    body = {
        "points": [[a[1], a[0]], [b[1], b[0]]],
        "profile": profile,
        "points_encoded": False,
        "instructions": True,
        "calc_points": True,
        "custom_model": cm,
        "details": ["road_class", "toll"],
    }
    req = urllib.request.Request(
        f"{GH}/route", data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())["paths"][0]


def metrics(path, rush):
    pts = path["points"]["coordinates"]
    signs = [i["sign"] for i in path["instructions"]]
    sig_cells = {
        (round(lat, 5), round(lon, 5))
        for lon, lat, *_ in pts
        if (round(lat, 5), round(lon, 5)) in SIGNALS
    }
    rights = sum(1 for s in signs if s in RIGHT_SIGNS)
    toll_km = sum(seg_km(pts, a, b) for a, b, v in path["details"]["toll"] if v == "all")
    big = defaultdict(float)
    for a, b, v in path["details"]["road_class"]:
        big[v] += seg_km(pts, a, b)
    sig_w, right_w = (45, 30) if rush else (15, 25)
    time_min = path["time"] / 60000
    wait_min = (len(sig_cells) * sig_w + rights * right_w) / 60
    return {
        "time_min": round(time_min, 1),
        "wait_min": round(wait_min, 1),
        "eff_min": round(time_min + wait_min, 1),
        "distance_km": round(path["distance"] / 1000, 1),
        "signals": len(sig_cells),
        "rights": rights,
        "toll_km": round(toll_km, 1),
        "big_km": round(big["trunk"] + big["primary"], 1),
        "coords": pts,
    }


def compare(alat, alon, blat, blon, rush, avoid_toll):
    base_pri = list(AVOID_TOLL) if avoid_toll else []
    speed = RUSH_SPEED if rush else None

    def cm(extra_pri=None, turns=None):
        m = {"priority": base_pri + (extra_pri or [])}
        if speed:
            m["speed"] = speed
        if turns:
            m["turn_penalty"] = turns
        return {k: v for k, v in m.items() if v}

    variants = [
        ("標準", "#888888", "car", cm()),
        ("時短", "#e8442a", "kei", cm(turns=RUSH_TURNS if rush else None)),
        ("裏道", "#1a73e8", "kei",
         cm(extra_pri=URA_PRIORITY, turns=RUSH_TURNS if rush else URA_TURNS)),
    ]
    routes = []
    for name, color, profile, model in variants:
        p = gh_route(profile, (alat, alon), (blat, blon), model)
        m = metrics(p, rush)
        m["name"], m["color"] = name, color
        routes.append(m)

    lats = [c[1] for r in routes for c in r["coords"]]
    lons = [c[0] for r in routes for c in r["coords"]]
    pad = 0.01
    lat0, lat1, lon0, lon1 = min(lats) - pad, max(lats) + pad, min(lons) - pad, max(lons) + pad
    sigs = [[la, lo] for (la, lo) in SIGNALS.values()
            if lat0 <= la <= lat1 and lon0 <= lo <= lon1]
    return {"routes": routes, "signals": sigs}


def geocode(q):
    url = ("https://msearch.gsi.go.jp/address-search/AddressSearch?q="
           + urllib.parse.quote(q))
    req = urllib.request.Request(url, headers={"User-Agent": "MOVE-PoC/0.1"})
    with urllib.request.urlopen(req, timeout=10) as r:
        hits = json.loads(r.read())
    out = []
    for h in hits[:6]:
        lon, lat = h["geometry"]["coordinates"]
        out.append({"title": h["properties"]["title"], "lat": lat, "lon": lon})
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if parsed.path == "/":
                data = (HERE / "index.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif parsed.path == "/geocode":
                self.send_json(geocode(qs["q"][0]))
            elif parsed.path == "/compare":
                self.send_json(compare(
                    float(qs["alat"][0]), float(qs["alon"][0]),
                    float(qs["blat"][0]), float(qs["blon"][0]),
                    qs.get("rush", ["0"])[0] == "1",
                    qs.get("toll", ["1"])[0] == "1",
                ))
            else:
                self.send_json({"error": "not found"}, 404)
        except Exception as e:
            self.send_json({"error": str(e)}, 500)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("localhost", PORT), Handler)
    print(f"MOVE PoC app: http://localhost:{PORT}")
    os.startfile(f"http://localhost:{PORT}")
    server.serve_forever()
