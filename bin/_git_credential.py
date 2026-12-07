"""Git credential helper genérico do Spectrum (protocolo 'get'; ignora store/erase).

Resolve o projeto pelo repositório atual (ou pela URL), lê a fonte declarada em
$SPECTRUM_HOME/projects/<projeto>.toml (padrão ~/.t3/spectrum) [git.remotes.<nome>.source] e devolve
username=/password= SOMENTE para o git (stdout). Sem correspondência ou sem segredo:
sai 0 sem saída (git tenta o próximo helper). Nunca registra o segredo.
Debug opcional (sem segredo): FACTORY_CRED_DEBUG=1 mostra a fonte escolhida no stderr.
"""
import os, subprocess, sys, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import _factory as F

TIMEOUT = int(os.environ.get("FACTORY_CRED_TIMEOUT", "10"))
DEBUG = os.environ.get("FACTORY_CRED_DEBUG") == "1"

def dbg(msg):
    if DEBUG: print(f"[factory-git-credential] {msg}", file=sys.stderr)

def read_request():
    req = {}
    for line in sys.stdin:
        line = line.rstrip("\n")
        if not line: break
        k, _, v = line.partition("=")
        req[k] = v
    return req

def repo_root():
    try:
        p = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
        if p.returncode == 0 and p.stdout.strip():
            common = os.path.realpath(p.stdout.strip())
            return os.path.dirname(common) if os.path.basename(common) == ".git" else common
    except Exception:
        pass
    return None

def norm(u):
    return urllib.parse.unquote(u).rstrip("/").lower()

def sources(cfg):
    for name, r in (cfg.get("git", {}).get("remotes") or {}).items():
        s = r.get("source")
        if s and s.get("type") and s.get("match_url"):
            yield name, s

def pick(req):
    url = f"{req.get('protocol','')}://{req.get('host','')}"
    full = norm(url + ("/" + req["path"] if req.get("path") else ""))
    host_only = not req.get("path")
    root = repo_root()
    projects = [F.load(p) for p in F.project_ids()]
    def match(s):
        m = norm(s["match_url"])
        if host_only:
            return m.startswith(norm(url) + "/") or m == norm(url)
        return full == m or full.startswith(m + "/")
    if root:
        for cfg in projects:
            if os.path.realpath(F.expand(cfg["repo_path"])) == root:
                hits = [(n, s) for n, s in sources(cfg) if match(s)]
                if len(hits) >= 1 and (not host_only or len({h[1]['match_url'] for h in hits}) == 1):
                    return cfg["id"], hits[0]
                return None
    if host_only:
        return None  # sem path e fora de repo conhecido: ambíguo
    hits = [(cfg["id"], (n, s)) for cfg in projects for n, s in sources(cfg) if match(s)]
    uniq = {h[1][1]["match_url"] + h[1][1].get("type", "") for h in hits}
    return hits[0] if hits and len(uniq) == 1 else None

def fetch(s):
    t = s["type"]
    env = dict(os.environ, CLOUDSDK_CORE_DISABLE_PROMPTS="1")
    if t == "keychain-generic":
        argv = ["/usr/bin/security", "find-generic-password", "-s", s["service"], "-a", s["account"], "-w"]
    elif t == "keychain-internet":
        argv = ["/usr/bin/security", "find-internet-password", "-s", s["server"], "-a", s["account"], "-w"]
        if s.get("path"): argv[2:2] = ["-p", s["path"]]
    elif t == "gcp-secret":
        argv = ["gcloud", f"--configuration={s['gcloud_config']}", f"--project={s['gcp_project']}",
                "secrets", "versions", "access", s.get("version", "latest"), f"--secret={s['secret']}"]
    else:
        return None
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL, env=env)
    except Exception:
        dbg(f"fonte {t} indisponível (erro/timeout)")
        return None
    if p.returncode != 0:
        dbg(f"fonte {t} sem segredo (rc={p.returncode})")
        return None
    v = p.stdout.rstrip("\r\n")
    if not v or "\n" in v or "\r" in v:
        return None
    jf = s.get("json_field")
    if jf:
        try:
            import json
            v = json.loads(v)[jf]
        except Exception:
            dbg(f"fonte {t}: campo json '{jf}' ausente")
            return None
        if not isinstance(v, str) or not v:
            return None
    return v

def main():
    if len(sys.argv) < 2 or sys.argv[1] != "get":
        return 0
    req = read_request()
    if req.get("protocol") != "https" or not req.get("host"):
        return 0
    try:
        chosen = pick(req)
    except Exception:
        return 0
    if not chosen:
        dbg("nenhum manifesto corresponde")
        return 0
    pid, (remote, s) = chosen
    dbg(f"projeto={pid} remote={remote} fonte={s['type']}")
    secret = fetch(s)
    if not secret:
        return 0
    sys.stdout.write(f"username={s.get('username') or 'pat'}\npassword={secret}\n")
    sys.stdout.flush()
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(0)
