#!/usr/bin/env python3
"""Tableau de bord Claude OS : lance les skills de Claude Code et suit leur activité.

Aucune dépendance : bibliothèque standard Python 3.8+ uniquement.

  python3 server.py                  démarre le tableau de bord (127.0.0.1:7777 par défaut)
  python3 server.py --run <skill>    lance une skill sans interface (pour cron)

Variables d'environnement :
  CLAUDE_OS_VAULT   dossier du coffre (défaut : ~/claude-os/vault)
  CLAUDE_OS_HOST    adresse d'écoute (défaut : 127.0.0.1, accès par tunnel SSH)
  CLAUDE_OS_PORT    port (défaut : 7777)
  CLAUDE_OS_TOKEN   si défini, chaque requête API doit envoyer ce jeton
  CLAUDE_BIN        chemin de la commande claude (défaut : claude)
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"


def load_env_file():
    """Sous Windows, les tâches planifiées et le raccourci ne passent pas de variables :
    on lit data/env (écrit par l'installateur). Sous Linux, systemd et cron s'en chargent."""
    path = Path(os.environ.get("CLAUDE_OS_DATA", Path.home() / "claude-os" / "data")).expanduser() / "env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


if WINDOWS:
    load_env_file()
VAULT = Path(os.environ.get("CLAUDE_OS_VAULT", Path.home() / "claude-os" / "vault")).expanduser()
DATA = Path(os.environ.get("CLAUDE_OS_DATA", Path.home() / "claude-os" / "data")).expanduser()
HOST = os.environ.get("CLAUDE_OS_HOST", "127.0.0.1")
PORT = int(os.environ.get("CLAUDE_OS_PORT", "7777"))
TOKEN = os.environ.get("CLAUDE_OS_TOKEN", "")
CLAUDE = (os.environ.get("CLAUDE_BIN") or shutil.which("claude")
          or str(Path.home() / ".local" / "bin" / ("claude.exe" if WINDOWS else "claude")))
RUN_TIMEOUT = int(os.environ.get("CLAUDE_OS_TIMEOUT", "1200"))
# Outils autorisés pour les lancements sans surveillance : lecture, écriture, web, et seulement
# mkdir/mv/ls dans le terminal (pour ranger raw/). Toute autre commande est refusée.
ALLOWED_TOOLS = os.environ.get(
    "CLAUDE_OS_TOOLS",
    "Read,Write,Edit,Glob,Grep,WebSearch,WebFetch,Skill,TodoWrite,Bash(mkdir:*),Bash(mv:*),Bash(ls:*)",
)

RUNS_FILE = DATA / "runs.jsonl"
SKILLS_FILE = HERE / "skills.json"
LOCK = threading.Lock()
ACTIVE = {}  # id -> état du lancement en cours


def load_skills():
    with open(SKILLS_FILE, encoding="utf-8") as f:
        return json.load(f)


def read_runs(limit=None):
    if not RUNS_FILE.exists():
        return []
    runs = {}
    with open(RUNS_FILE, encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            runs[r["id"]] = {**runs.get(r["id"], {}), **r}
    items = sorted(runs.values(), key=lambda r: r.get("started", ""), reverse=True)
    return items[:limit] if limit else items


def append_run(record):
    DATA.mkdir(parents=True, exist_ok=True)
    with open(RUNS_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def slug(text):
    keep = "".join(c.lower() if c.isalnum() else "-" for c in text)
    return "-".join(p for p in keep.split("-") if p)[:40] or "prompt"


def list_projects():
    """Les dossiers de projets/ du coffre (sauf _modele et les dossiers cachés)."""
    base = VAULT / "projets"
    if not base.is_dir():
        return []
    return sorted(p.name for p in base.iterdir()
                  if p.is_dir() and not p.name.startswith(("_", ".")))


def execute(run_id, title, prompt, skill_id=None, project=None):
    """Lance `claude -p` dans le coffre et enregistre le résultat dans outputs/runs/."""
    started = datetime.now()
    out_dir = VAULT / "outputs" / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    name = slug(skill_id or title) + (f"-{slug(project)}" if project else "")
    out_file = out_dir / f"{started:%Y-%m-%d-%H%M}-{name}.md"
    if project:
        prompt = f"Projet : {project}\n\n{prompt}"
    append_run({"id": run_id, "title": title, "skill": skill_id, "project": project,
                "status": "running",
                "started": started.isoformat(timespec="seconds"),
                "output": str(out_file.relative_to(VAULT))})
    ACTIVE[run_id] = {"status": "running", "text": ""}
    cmd = [CLAUDE, "-p", prompt, "--output-format", "text",
           "--permission-mode", "acceptEdits",
           "--allowedTools", *[t.strip() for t in ALLOWED_TOOLS.split(",") if t.strip()]]
    try:
        extra = {"encoding": "utf-8", "errors": "replace",
                 "creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}
        proc = subprocess.run(cmd, cwd=VAULT, capture_output=True, text=True,
                              timeout=RUN_TIMEOUT, stdin=subprocess.DEVNULL, **extra)
        text = proc.stdout.strip() or proc.stderr.strip()
        status = "ok" if proc.returncode == 0 else "erreur"
    except subprocess.TimeoutExpired:
        text, status = f"Arrêté après {RUN_TIMEOUT} s sans réponse.", "erreur"
    except FileNotFoundError:
        text, status = f"Commande introuvable : {CLAUDE}. Claude Code est-il installé ?", "erreur"
    finished = datetime.now()
    out_file.write_text(
        f"---\nskill: {skill_id or 'prompt libre'}\nprojet: {project or 'tous'}\nlance: {started:%Y-%m-%d %H:%M}\n"
        f"statut: {status}\n---\n\n# {title}\n\n{text}\n", encoding="utf-8")
    append_run({"id": run_id, "status": status, "finished": finished.isoformat(timespec="seconds"),
                "seconds": round((finished - started).total_seconds())})
    ACTIVE[run_id] = {"status": status, "text": text}
    return status, text


def start_run(skill_id=None, prompt=None, project=None):
    skills = {s["id"]: s for s in load_skills()}
    project = (project or "").strip() or None
    if project and project not in list_projects():
        raise ValueError(f"Projet inconnu : {project}")
    if skill_id:
        if skill_id not in skills:
            raise ValueError(f"Skill inconnue : {skill_id}")
        title = skills[skill_id]["titre"]
        prompt = (prompt or "").strip() or skills[skill_id]["prompt"]
    else:
        prompt = (prompt or "").strip()
        if not prompt:
            raise ValueError("Le prompt est vide.")
        title = prompt.splitlines()[0][:80]
    if not LOCK.acquire(blocking=False):
        raise RuntimeError("Un lancement est déjà en cours. Attends qu'il se termine.")
    run_id = uuid.uuid4().hex[:10]

    def worker():
        try:
            execute(run_id, title, prompt, skill_id, project)
        finally:
            LOCK.release()

    threading.Thread(target=worker, daemon=True).start()
    return run_id


def usage_stats():
    """Additionne les jetons des sessions Claude Code (fichiers ~/.claude/projects/**/*.jsonl)."""
    root = Path.home() / ".claude" / "projects"
    now = datetime.now().astimezone()
    win5, win7 = now - timedelta(hours=5), now - timedelta(days=7)
    stats = {"h5": {"tokens": 0, "sessions": set()}, "d7": {"tokens": 0, "sessions": set()}}
    if root.exists():
        for path in root.rglob("*.jsonl"):
            try:
                if datetime.fromtimestamp(path.stat().st_mtime).astimezone() < win7:
                    continue
                with open(path, encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if '"usage"' not in line:
                            continue
                        try:
                            e = json.loads(line)
                            ts = datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00"))
                            u = e["message"]["usage"]
                        except (ValueError, KeyError, TypeError):
                            continue
                        n = (u.get("input_tokens", 0) + u.get("output_tokens", 0)
                             + u.get("cache_creation_input_tokens", 0))
                        sid = e.get("sessionId", path.stem)
                        for key, start in (("h5", win5), ("d7", win7)):
                            if ts >= start:
                                stats[key]["tokens"] += n
                                stats[key]["sessions"].add(sid)
            except OSError:
                continue
    caps = {}
    cfg = DATA / "config.json"
    if cfg.exists():
        try:
            caps = json.loads(cfg.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {k: {"tokens": v["tokens"], "sessions": len(v["sessions"]),
                "cap": caps.get(f"cap_{k}")} for k, v in stats.items()}


def vault_pulse(limit=8):
    if not VAULT.exists():
        return []
    files = []
    for p in VAULT.rglob("*.md"):
        if any(part.startswith(".") for part in p.relative_to(VAULT).parts):
            continue
        files.append((p.stat().st_mtime, p))
    files.sort(reverse=True)
    return [{"path": str(p.relative_to(VAULT)), "modified": datetime.fromtimestamp(m).isoformat(timespec="minutes")}
            for m, p in files[:limit]]


def runs_per_day(runs):
    today = datetime.now().date()
    days = [(today - timedelta(days=i)) for i in range(6, -1, -1)]
    counts = {d.isoformat(): 0 for d in days}
    for r in runs:
        d = r.get("started", "")[:10]
        if d in counts:
            counts[d] += 1
    return [{"day": d, "count": c} for d, c in counts.items()]


class Handler(BaseHTTPRequestHandler):
    server_version = "ClaudeOS/1.0"

    def log_message(self, fmt, *args):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        return not TOKEN or self.headers.get("X-Claude-OS-Token") == TOKEN

    def do_GET(self):
        self.path = urlsplit(self.path).path
        if self.path in ("/", "/index.html"):
            return self.send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        if not self.authorized():
            return self.send(401, {"error": "Jeton manquant ou faux."})
        if self.path == "/api/state":
            runs = read_runs()
            return self.send(200, {
                "vault": str(VAULT), "skills": load_skills(), "projects": list_projects(),
                "runs": runs[:12],
                "perDay": runs_per_day(runs), "totalRuns": len(runs),
                "usage": usage_stats(), "pulse": vault_pulse(),
                "busy": LOCK.locked(), "claude": bool(shutil.which(CLAUDE) or Path(CLAUDE).exists()),
            })
        if self.path.startswith("/api/run/"):
            run_id = self.path.rsplit("/", 1)[-1]
            if run_id in ACTIVE:
                return self.send(200, ACTIVE[run_id])
            return self.send(404, {"error": "Lancement introuvable."})
        return self.send(404, {"error": "Introuvable."})

    def do_POST(self):
        if not self.authorized():
            return self.send(401, {"error": "Jeton manquant ou faux."})
        if urlsplit(self.path).path != "/api/run":
            return self.send(404, {"error": "Introuvable."})
        try:
            length = min(int(self.headers.get("Content-Length", 0)), 100_000)
            body = json.loads(self.rfile.read(length) or b"{}")
            run_id = start_run(body.get("skill"), body.get("prompt"), body.get("project"))
        except (ValueError, RuntimeError) as exc:
            return self.send(409 if isinstance(exc, RuntimeError) else 400, {"error": str(exc)})
        return self.send(202, {"id": run_id})


def main():
    # --run <skill> [projet] : utilisé par cron et les tâches planifiées Windows
    if len(sys.argv) in (3, 4) and sys.argv[1] == "--run":
        project = sys.argv[3] if len(sys.argv) == 4 else None
        if project and project not in list_projects():
            sys.exit(f"Projet inconnu : {project}")
        if not LOCK.acquire(blocking=False):
            sys.exit("occupé")
        status, text = execute(uuid.uuid4().hex[:10], load_skills_title(sys.argv[2]),
                               skill_prompt(sys.argv[2]), sys.argv[2], project)
        if sys.stdout:  # pythonw (tâches planifiées Windows) n'a pas de sortie
            print(text)
        sys.exit(0 if status == "ok" else 1)
    VAULT.mkdir(parents=True, exist_ok=True)
    if sys.stdout:
        print(f"Claude OS : http://{HOST}:{PORT}  (coffre : {VAULT})", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


def load_skills_title(skill_id):
    return next(s["titre"] for s in load_skills() if s["id"] == skill_id)


def skill_prompt(skill_id):
    return next(s["prompt"] for s in load_skills() if s["id"] == skill_id)


if __name__ == "__main__":
    main()
