"""Interface web et API JSON, en lecture seule et sur cette machine uniquement.

Il n'y a pas d'authentification : ne pas exposer ce serveur tel quel à un réseau.
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import Refus, catalogue, interrogation as q

ROUTES = {
    "bilan": lambda b, p: q.bilan(b),
    "chercher": lambda b, p: q.chercher(b, p["q"]),
    "fiche": lambda b, p: q.fiche(b, q.trouver(b, p["id"]), p.get("historique") == "1"),
    "systeme": lambda b, p: q.systeme(b, q.trouver(b, p["id"]), int(p.get("profondeur", 1))),
    "pourquoi": lambda b, p: q.pourquoi(b, p["id"]),
    "hypotheses": lambda b, p: q.hypotheses(b, p.get("verdict")),
    "sources": lambda b, p: [{"id": i, "nom": m["nom"], "statut": s, "origine": m["origine"], "licence": m["licence"]}
                             for i, m, _, s in catalogue.sources(b)],
    "ressources": lambda b, p: catalogue.ressources(b),
    "capacites": lambda b, p: catalogue.capacites(b),
}


def fabriquer(base, port):
    page = (Path(__file__).parent / "page.html").read_bytes()

    class Requete(BaseHTTPRequestHandler):
        def _repondre(self, code, corps, sorte="application/json"):
            self.send_response(code)
            for k, v in {"Content-Type": f"{sorte}; charset=utf-8", "Content-Length": str(len(corps)),
                         "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
                         "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                                                    "script-src 'unsafe-inline'; connect-src 'self'"}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(corps)

        def do_GET(self):
            # Un site tiers ne doit pas pouvoir lire la base en se faisant passer pour localhost.
            if (self.headers.get("Host") or "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
                return self._repondre(403, b'{"erreur":"hote refuse"}')
            u = urlsplit(self.path)
            if u.path == "/":
                return self._repondre(200, page, "text/html")
            route = ROUTES.get(u.path.removeprefix("/api/")) if u.path.startswith("/api/") else None
            if not route:
                return self._repondre(404, b'{"erreur":"inconnu"}')
            try:
                code, r = 200, route(base, {k: v[0] for k, v in parse_qs(u.query).items()})
            except (Refus, ValueError) as e:
                code, r = 400, {"erreur": str(e)}
            except KeyError as e:
                code, r = 400, {"erreur": f"paramètre manquant : {e}"}
            self._repondre(code, json.dumps(r, ensure_ascii=False).encode())

        def log_message(self, *a):
            pass
    return HTTPServer(("127.0.0.1", port), Requete)


def servir(base, port):
    print(f"Atlas : http://localhost:{port}  (Ctrl+C pour arrêter)", file=sys.stderr)
    try:
        fabriquer(base, port).serve_forever()
    except KeyboardInterrupt:
        pass
