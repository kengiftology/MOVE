"""MOVE PoCアプリのローカルサーバー(スマホ対応版)。

- http://localhost:8080      : PC用(自動で開く)
- https://<LAN IP>:8443      : スマホ用(自己署名証明書。初回のみ警告を承認)
  ※httpsなのは、スマホのブラウザが位置情報(現在地ボタン)をhttpsでしか許可しないため

エンドポイント:
- /            : 画面
- /geocode?q=  : 住所・施設名検索(国土地理院APIを中継)
- /compare     : 標準/時短/裏道の3ルート比較
- /qr.svg      : スマホ用URLのQRコード
- /manifest.json, /icon-*.png : ホーム画面追加(PWA)用

usage: python server.py
前提: GraphHopperサーバーが localhost:8989 で稼働していること
"""
import datetime
import json
import math
import os
import pathlib
import socket
import ssl
import threading
import urllib.parse
import urllib.request
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = pathlib.Path(__file__).parent
POC = HERE.parent
GH = os.environ.get("MOVE_GH_URL", "http://localhost:8989")  # クラウドではコンテナ名を指定
HTTP_PORT = 8080
HTTPS_PORT = 8443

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


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def ensure_cert(ip: str) -> tuple[pathlib.Path, pathlib.Path]:
    """自己署名証明書を用意(スマホの位置情報にhttpsが必要なため)。"""
    cert_p, key_p = HERE / "cert.pem", HERE / "key.pem"
    if cert_p.exists() and key_p.exists():
        return cert_p, key_p
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    import ipaddress

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "MOVE PoC")])
    san = x509.SubjectAlternativeName([
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
        x509.IPAddress(ipaddress.ip_address(ip)),
    ])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=825))
            .add_extension(san, critical=False)
            .sign(key, hashes.SHA256()))
    key_p.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption()))
    cert_p.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return cert_p, key_p


def ensure_icons() -> None:
    from PIL import Image, ImageDraw
    for size in (192, 512):
        p = HERE / f"icon-{size}.png"
        if p.exists():
            continue
        img = Image.new("RGB", (size, size), "#1a73e8")
        d = ImageDraw.Draw(img)
        u = size / 16
        d.rounded_rectangle([u * 2, u * 6, u * 10, u * 11], radius=u, fill="white")
        d.rounded_rectangle([u * 10, u * 7.5, u * 14, u * 11], radius=u * 0.6, fill="white")
        d.ellipse([u * 3.5, u * 10, u * 6, u * 12.5], fill="#1a73e8", outline="white", width=int(u * 0.6))
        d.ellipse([u * 10.5, u * 10, u * 13, u * 12.5], fill="#1a73e8", outline="white", width=int(u * 0.6))
        img.save(p)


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
        "locale": "ja",
        "calc_points": True,
        "custom_model": cm,
        "details": ["road_class", "toll"],
    }
    req = urllib.request.Request(
        f"{GH}/route", data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read())["paths"][0]
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")
        if "PointNotFound" in msg or "Cannot find point" in msg:
            raise RuntimeError("地点が関東エリア外か、道路から離れすぎています") from e
        raise RuntimeError(f"ルート計算エラー: {msg[:200]}") from e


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
    # Googleマップへナビを引き継ぐための経由地(ルート形状を近似する6点)
    n = len(pts)
    waypoints = [
        [round(pts[int(n * f)][1], 5), round(pts[int(n * f)][0], 5)]
        for f in (0.15, 0.3, 0.45, 0.6, 0.75, 0.9)
    ] if n > 20 else []
    return {
        "time_min": round(time_min, 1),
        "wait_min": round(wait_min, 1),
        "eff_min": round(time_min + wait_min, 1),
        "distance_km": round(path["distance"] / 1000, 1),
        "signals": len(sig_cells),
        "rights": rights,
        "toll_km": round(toll_km, 1),
        "big_km": round(big["trunk"] + big["primary"], 1),
        "waypoints": waypoints,
        "instructions": [
            {"text": i["text"], "dist": round(i["distance"]),
             "sign": i["sign"], "interval": i["interval"]}
            for i in path["instructions"]
        ],
        "coords": pts,
    }


def variants_for(rush, avoid_toll):
    base_pri = list(AVOID_TOLL) if avoid_toll else []
    speed = RUSH_SPEED if rush else None

    def cm(extra_pri=None, turns=None):
        m = {"priority": base_pri + (extra_pri or [])}
        if speed:
            m["speed"] = speed
        if turns:
            m["turn_penalty"] = turns
        return {k: v for k, v in m.items() if v}

    return [
        ("標準", "#888888", "car", cm()),
        ("時短", "#e8442a", "kei", cm(turns=RUSH_TURNS if rush else None)),
        ("裏道", "#1a73e8", "kei",
         cm(extra_pri=URA_PRIORITY, turns=RUSH_TURNS if rush else URA_TURNS)),
    ]


def route_one(name, alat, alon, blat, blon, rush, avoid_toll):
    """ナビ中のリルート用: 指定した案1本だけ再計算する。"""
    for vname, color, profile, model in variants_for(rush, avoid_toll):
        if vname == name:
            p = gh_route(profile, (alat, alon), (blat, blon), model)
            m = metrics(p, rush)
            m["name"], m["color"] = vname, color
            return m
    raise RuntimeError(f"unknown variant: {name}")


def compare(alat, alon, blat, blon, rush, avoid_toll):
    routes = []
    for name, color, profile, model in variants_for(rush, avoid_toll):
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


MANIFEST = {
    "name": "MOVE 時短ルート比較",
    "short_name": "MOVE",
    "start_url": "/",
    "display": "standalone",
    "background_color": "#ffffff",
    "theme_color": "#1a73e8",
    "icons": [
        {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
        {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"},
    ],
}


# 公開インターネット(Cloud Run)に置くときの簡易パスワード保護。
# MOVE_BASIC_USER/PASS が未設定(=家のLAN運用)なら認証なしで従来通り。
BASIC_USER = os.environ.get("MOVE_BASIC_USER")
BASIC_PASS = os.environ.get("MOVE_BASIC_PASS", "")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def check_auth(self) -> bool:
        if not BASIC_USER:
            return True
        import base64
        expected = "Basic " + base64.b64encode(
            f"{BASIC_USER}:{BASIC_PASS}".encode()).decode()
        if self.headers.get("Authorization") == expected:
            return True
        body = "認証が必要です".encode()
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="MOVE"')
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return False

    def send_bytes(self, data, ctype, code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, obj, code=200):
        self.send_bytes(json.dumps(obj, ensure_ascii=False).encode(),
                        "application/json; charset=utf-8", code)

    def do_GET(self):
        if not self.check_auth():
            return
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if parsed.path == "/":
                self.send_bytes((HERE / "index.html").read_bytes(),
                                "text/html; charset=utf-8")
            elif parsed.path == "/geocode":
                self.send_json(geocode(qs["q"][0]))
            elif parsed.path == "/compare":
                self.send_json(compare(
                    float(qs["alat"][0]), float(qs["alon"][0]),
                    float(qs["blat"][0]), float(qs["blon"][0]),
                    qs.get("rush", ["0"])[0] == "1",
                    qs.get("toll", ["1"])[0] == "1",
                ))
            elif parsed.path == "/navroute":
                self.send_json(route_one(
                    qs["variant"][0],
                    float(qs["alat"][0]), float(qs["alon"][0]),
                    float(qs["blat"][0]), float(qs["blon"][0]),
                    qs.get("rush", ["0"])[0] == "1",
                    qs.get("toll", ["1"])[0] == "1",
                ))
            elif parsed.path == "/qr.svg":
                import segno
                buf = __import__("io").BytesIO()
                segno.make(self.mobile_url()).save(buf, kind="svg", scale=6, border=2)
                self.send_bytes(buf.getvalue(), "image/svg+xml")
            elif parsed.path == "/mobileurl":
                self.send_json({"url": self.mobile_url()})
            elif parsed.path == "/manifest.json":
                self.send_json(MANIFEST)
            elif parsed.path in ("/icon-192.png", "/icon-512.png"):
                self.send_bytes((HERE / parsed.path[1:]).read_bytes(), "image/png")
            else:
                self.send_json({"error": "not found"}, 404)
        except Exception as e:
            self.send_json({"error": str(e)}, 500)

    def mobile_url(self) -> str:
        # クラウドでは自分のURLがそのままスマホ用URL(Hostヘッダから組み立て)
        if MOBILE_URL:
            return MOBILE_URL
        return "https://" + self.headers.get("Host", "")


MOBILE_URL = ""

if __name__ == "__main__":
    if os.environ.get("K_SERVICE"):
        # ---- Cloud Run: 正式HTTPSはGoogle側が終端するのでhttpのみ ----
        MOBILE_URL = os.environ.get("MOVE_PUBLIC_URL", "")
        ensure_icons()
        port = int(os.environ.get("PORT", HTTP_PORT))
        print(f"cloud mode: port {port}")
        ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
    else:
        # ---- PCローカル(LAN)運用: http 8080 + 自己署名https 8443 ----
        ip = lan_ip()
        MOBILE_URL = f"https://{ip}:{HTTPS_PORT}"
        ensure_icons()
        cert_p, key_p = ensure_cert(ip)

        http_srv = ThreadingHTTPServer(("0.0.0.0", HTTP_PORT), Handler)
        https_srv = ThreadingHTTPServer(("0.0.0.0", HTTPS_PORT), Handler)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert_p, key_p)
        https_srv.socket = ctx.wrap_socket(https_srv.socket, server_side=True)

        print(f"PC:     http://localhost:{HTTP_PORT}")
        print(f"mobile: {MOBILE_URL}  (同じWi-Fi内から。初回は証明書の警告を承認)")
        if os.name == "nt":  # PCローカル運用時のみブラウザを自動で開く
            os.startfile(f"http://localhost:{HTTP_PORT}")
        threading.Thread(target=https_srv.serve_forever, daemon=True).start()
        http_srv.serve_forever()
