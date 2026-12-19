#!/usr/bin/env python3
"""Tableau de bord Claude OS : lance les skills de Claude Code et suit leur activité.

Aucune dépendance : bibliothèque standard Python 3.8+ uniquement.

  python3 server.py                  démarre le tableau de bord (127.0.0.1:7777 par défaut)
  python3 server.py --run <skill> [projet]   lance une skill sans interface (cron, tâches)

Variables d'environnement :
  CLAUDE_OS_VAULT   dossier du coffre (défaut : ~/claude-os/vault)
  CLAUDE_OS_HOST    adresse d'écoute (défaut : 127.0.0.1, accès par tunnel SSH)
  CLAUDE_OS_PORT    port (défaut : 7777)
  CLAUDE_OS_TOKEN   si défini, chaque requête API doit envoyer ce jeton
  CLAUDE_BIN        chemin de la commande claude (défaut : claude)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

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
RUNS_DIR = DATA / "runs"          # détail de chaque lancement : étapes, fichiers, session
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


# Catégories d'outils affichées dans la vue en direct et les visualisations.
TOOL_KIND = {"Read": "lire", "Glob": "lire", "Grep": "lire", "LS": "lire",
             "Write": "ecrire", "Edit": "ecrire", "MultiEdit": "ecrire", "NotebookEdit": "ecrire",
             "WebSearch": "web", "WebFetch": "web"}
KINDS = ("lire", "ecrire", "web", "autre")


def vault_rel(path):
    """Chemin relatif au coffre (avec des /), ou le chemin tel quel s'il est ailleurs."""
    try:
        return Path(path).resolve().relative_to(VAULT.resolve()).as_posix()
    except (ValueError, OSError):
        return str(path)


def tool_label(name, inp):
    if not isinstance(inp, dict):
        return ""
    for key in ("file_path", "notebook_path", "path", "pattern", "query", "url", "command", "skill", "description"):
        value = inp.get(key)
        if isinstance(value, str) and value:
            return (vault_rel(value) if key in ("file_path", "notebook_path", "path") else value)[:200]
    return ""


class Run:
    """État d'un lancement, construit au fil du flux JSON de `claude -p --output-format stream-json`."""

    def __init__(self, run_id, title, skill_id, project, parent):
        self.started = time.time()
        self.data = {"id": run_id, "title": title, "skill": skill_id, "project": project, "parent": parent,
                     "status": "running", "text": "", "steps": [], "read": [], "written": [],
                     "session": None, "model": None, "tokens": 0, "turns": 0, "seconds": 0,
                     "tools": {k: 0 for k in KINDS}}
        self.by_tool_id = {}
        self.texts = []
        self.noise = []

    def step(self, kind, label, tool=None):
        st = {"t": round(time.time() - self.started, 1), "kind": kind, "label": label}
        if tool:
            st["tool"] = tool
        self.data["steps"].append(st)
        return st

    def feed(self, line):
        line = line.strip()
        if not line:
            return
        try:
            ev = json.loads(line)
        except ValueError:
            self.noise.append(line)
            return
        d = self.data
        kind = ev.get("type")
        if kind == "system" and ev.get("subtype") == "init":
            d["session"] = ev.get("session_id") or d["session"]
            d["model"] = ev.get("model")
        elif kind == "assistant":
            for c in (ev.get("message") or {}).get("content") or []:
                if c.get("type") == "text" and c.get("text", "").strip():
                    self.texts.append(c["text"])
                    self.step("texte", " ".join(c["text"].split())[:200])
                elif c.get("type") == "tool_use":
                    name, inp = c.get("name", "?"), c.get("input") or {}
                    k = TOOL_KIND.get(name, "autre")
                    label = tool_label(name, inp)
                    self.by_tool_id[c.get("id")] = self.step(k, label, name)
                    d["tools"][k] += 1
                    if name in ("Read",) and label and label not in d["read"]:
                        d["read"].append(label)
                    if k == "ecrire" and label and label not in d["written"]:
                        d["written"].append(label)
        elif kind == "user":
            content = (ev.get("message") or {}).get("content")
            for c in content if isinstance(content, list) else []:
                if c.get("type") == "tool_result" and c.get("is_error"):
                    st = self.by_tool_id.get(c.get("tool_use_id"))
                    if st is not None:
                        st["err"] = True
        elif kind == "result":
            d["session"] = ev.get("session_id") or d["session"]
            d["turns"] = ev.get("num_turns") or 0
            u = ev.get("usage") or {}
            d["tokens"] = (u.get("input_tokens", 0) + u.get("output_tokens", 0)
                           + u.get("cache_creation_input_tokens", 0))
            if isinstance(ev.get("result"), str):
                d["text"] = ev["result"]
            if ev.get("is_error") or ev.get("subtype") not in (None, "success"):
                d["status"] = "erreur"

    def snapshot(self):
        out = dict(self.data)
        out["seconds"] = round(time.time() - self.started) if out["status"] == "running" else out["seconds"]
        return out


def save_run_detail(data):
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    (RUNS_DIR / f"{data['id']}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def load_run_detail(run_id):
    if not re.fullmatch(r"[0-9a-f]{6,32}", run_id or ""):
        return None
    path = RUNS_DIR / f"{run_id}.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return None
    # Lancement d'avant la vue en direct : on reconstitue ce qu'on peut.
    rec = next((r for r in read_runs() if r["id"] == run_id), None)
    if not rec:
        return None
    text = ""
    out = VAULT / rec.get("output", "")
    if rec.get("output") and out.is_file():
        text = out.read_text(encoding="utf-8", errors="replace").split("---", 2)[-1].strip()
    return {**rec, "text": text, "steps": [], "read": [], "written": [], "tools": {k: 0 for k in KINDS}}


def execute(run_id, title, prompt, skill_id=None, project=None, resume=None, parent=None):
    """Lance `claude -p` dans le coffre, suit son activité pas à pas et garde le résultat
    dans outputs/runs/. `resume` = identifiant de session pour continuer une conversation."""
    started = datetime.now()
    out_dir = VAULT / "outputs" / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    name = slug(skill_id or title) + (f"-{slug(project)}" if project else "")
    out_file = out_dir / f"{started:%Y-%m-%d-%H%M%S}-{name}.md"
    if project and not resume:
        prompt = f"Projet : {project}\n\n{prompt}"
    run = Run(run_id, title, skill_id, project, parent)
    ACTIVE[run_id] = run
    append_run({"id": run_id, "title": title, "skill": skill_id, "project": project, "parent": parent,
                "status": "running", "started": started.isoformat(timespec="seconds"),
                "output": out_file.relative_to(VAULT).as_posix()})
    cmd = [CLAUDE, "-p", prompt, "--output-format", "stream-json", "--verbose",
           "--permission-mode", "acceptEdits",
           "--allowedTools", *[t.strip() for t in ALLOWED_TOOLS.split(",") if t.strip()]]
    if resume:
        cmd += ["--resume", resume]
    extra = {"encoding": "utf-8", "errors": "replace",
             "creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {"encoding": "utf-8", "errors": "replace"}
    timed_out = []
    try:
        proc = subprocess.Popen(cmd, cwd=VAULT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, text=True, bufsize=1, **extra)

        def stop():
            timed_out.append(True)
            proc.kill()

        timer = threading.Timer(RUN_TIMEOUT, stop)
        timer.start()
        try:
            for line in proc.stdout:
                run.feed(line)
            proc.wait()
        finally:
            timer.cancel()
        d = run.data
        if timed_out:
            d["status"], d["text"] = "erreur", f"Arrêté après {RUN_TIMEOUT} s sans fin de réponse."
        elif d["status"] == "running":
            d["status"] = "ok" if proc.returncode == 0 else "erreur"
        if not d["text"]:
            d["text"] = "\n\n".join(run.texts) or "\n".join(run.noise[-30:]) or "(réponse vide)"
    except FileNotFoundError:
        run.data["status"] = "erreur"
        run.data["text"] = f"Commande introuvable : {CLAUDE}. Claude Code est-il installé ?"
    d = run.data
    finished = datetime.now()
    d["seconds"] = round((finished - started).total_seconds())
    out_file.write_text(
        f"---\nskill: {skill_id or 'prompt libre'}\nprojet: {project or 'tous'}\n"
        f"lance: {started:%Y-%m-%d %H:%M}\nstatut: {d['status']}\n---\n\n# {title}\n\n{d['text']}\n",
        encoding="utf-8")
    save_run_detail(d)
    append_run({"id": run_id, "status": d["status"], "finished": finished.isoformat(timespec="seconds"),
                "seconds": d["seconds"], "session": d["session"], "tokens": d["tokens"],
                "steps": len(d["steps"]), "tools": d["tools"]})
    return d["status"], d["text"]


def start_run(skill_id=None, prompt=None, project=None, resume=None):
    skills = {s["id"]: s for s in load_skills()}
    project = (project or "").strip() or None
    session = parent = None
    if resume:  # continuer la conversation d'un lancement précédent
        prev = load_run_detail(resume)
        if not prev or not prev.get("session"):
            raise ValueError("Ce lancement ne peut pas être continué (session inconnue).")
        prompt = (prompt or "").strip()
        if not prompt:
            raise ValueError("Écris ta réponse avant d'envoyer.")
        session, parent, skill_id, project = prev["session"], resume, None, prev.get("project")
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
            execute(run_id, title, prompt, skill_id, project, session, parent)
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


def activity(runs, days=30):
    """Appels d'outils par catégorie et lancements par projet sur `days` jours."""
    since = (datetime.now() - timedelta(days=days)).isoformat()
    tools = {k: 0 for k in KINDS}
    projects = {}
    for r in runs:
        if r.get("started", "") < since:
            continue
        for k, n in (r.get("tools") or {}).items():
            if k in tools:
                tools[k] += n
        key = r.get("project") or "tous"
        projects[key] = projects.get(key, 0) + 1
    return {"days": days, "tools": tools,
            "projects": sorted(({"project": k, "count": v} for k, v in projects.items()),
                               key=lambda x: -x["count"])}


TEXT_EXT = {".md", ".txt"}


def vault_file(rel, must_exist=True):
    """Fichier texte du coffre désigné par un chemin relatif, ou None s'il est hors du coffre,
    caché, ou d'un type non autorisé."""
    if not rel or "\0" in rel:
        return None
    path = (VAULT / rel.replace("\\", "/")).resolve()
    try:
        parts = path.relative_to(VAULT.resolve()).parts
    except ValueError:
        return None
    if not parts or any(p.startswith(".") for p in parts) or path.suffix.lower() not in TEXT_EXT:
        return None
    if must_exist and not path.is_file():
        return None
    return path


def list_vault_files(limit=1500):
    files = []
    for p in VAULT.rglob("*"):
        if p.suffix.lower() not in TEXT_EXT or not p.is_file():
            continue
        rel = p.relative_to(VAULT)
        if any(part.startswith(".") for part in rel.parts):
            continue
        files.append({"path": rel.as_posix(), "modified": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="minutes")})
        if len(files) >= limit:
            break
    return sorted(files, key=lambda f: f["path"])


def new_project(name):
    name = (name or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,39}", name):
        raise ValueError("Nom de projet : 2 à 40 caractères, minuscules, chiffres et tirets.")
    folder = VAULT / "projets" / name
    if folder.exists():
        raise ValueError(f"Le projet {name} existe déjà.")
    model = VAULT / "projets" / "_modele" / "_projet.md"
    text = model.read_text(encoding="utf-8") if model.exists() else "# Projet\n"
    text = text.replace("nom: nom-du-projet", f"nom: {name}").replace("# Nom du projet", f"# {name}")
    text = text.replace("maj: AAAA-MM-JJ", f"maj: {datetime.now():%Y-%m-%d}")
    folder.mkdir(parents=True)
    (folder / "_projet.md").write_text(text, encoding="utf-8")
    return f"projets/{name}/_projet.md"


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
        url = urlsplit(self.path)
        self.path, query = url.path, parse_qs(url.query)
        if self.path in ("/", "/index.html"):
            return self.send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        if not self.authorized():
            return self.send(401, {"error": "Jeton manquant ou faux."})
        if self.path == "/api/state":
            runs = read_runs()
            return self.send(200, {
                "vault": str(VAULT), "skills": load_skills(), "projects": list_projects(),
                "runs": runs[:12],
                "perDay": runs_per_day(runs), "totalRuns": len(runs), "activity": activity(runs),
                "usage": usage_stats(), "pulse": vault_pulse(),
                "busy": LOCK.locked(), "claude": bool(shutil.which(CLAUDE) or Path(CLAUDE).exists()),
            })
        if self.path.startswith("/api/run/"):
            run_id = self.path.rsplit("/", 1)[-1]
            run = ACTIVE.get(run_id)
            detail = run.snapshot() if run else load_run_detail(run_id)
            if detail:
                return self.send(200, detail)
            return self.send(404, {"error": "Lancement introuvable."})
        if self.path == "/api/files":
            return self.send(200, {"files": list_vault_files()})
        if self.path == "/api/file":
            path = vault_file((query.get("path") or [""])[0])
            if not path:
                return self.send(404, {"error": "Fichier introuvable ou non autorisé."})
            if path.stat().st_size > 2_000_000:
                return self.send(413, {"error": "Fichier trop gros pour l'afficher ici."})
            return self.send(200, {"path": path.relative_to(VAULT.resolve()).as_posix(),
                                   "text": path.read_text(encoding="utf-8", errors="replace"),
                                   "mtime": path.stat().st_mtime})
        return self.send(404, {"error": "Introuvable."})

    def do_POST(self):
        if not self.authorized():
            return self.send(401, {"error": "Jeton manquant ou faux."})
        route = urlsplit(self.path).path
        try:
            length = min(int(self.headers.get("Content-Length", 0)), 2_000_000)
            body = json.loads(self.rfile.read(length) or b"{}")
            if route == "/api/run":
                run_id = start_run(body.get("skill"), body.get("prompt"), body.get("project"), body.get("resume"))
                return self.send(202, {"id": run_id})
            if route == "/api/file":
                path = vault_file(body.get("path"), must_exist=False)
                if not path:
                    raise ValueError("Chemin non autorisé : un fichier .md ou .txt du coffre.")
                text = body.get("text")
                if not isinstance(text, str):
                    raise ValueError("Texte manquant.")
                mtime = body.get("mtime")
                if mtime and path.exists() and abs(path.stat().st_mtime - float(mtime)) > 0.001:
                    raise RuntimeError("Le fichier a changé depuis que tu l'as ouvert (Claude l'a peut-être modifié). Recharge-le avant d'enregistrer.")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
                return self.send(200, {"ok": True, "mtime": path.stat().st_mtime})
            if route == "/api/project":
                return self.send(201, {"path": new_project(body.get("name"))})
        except (ValueError, RuntimeError) as exc:
            return self.send(409 if isinstance(exc, RuntimeError) else 400, {"error": str(exc)})
        return self.send(404, {"error": "Introuvable."})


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
