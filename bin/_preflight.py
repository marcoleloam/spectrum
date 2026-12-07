"""spectrum preflight <projeto|--all> (alias: factory-preflight): checagens determinísticas e não mutáveis de credenciais.
Não faz login, não abre navegador, não imprime segredos. Exit 1 se alguma checagem obrigatória falhar."""
import json, os, re, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import _factory as F

TIMEOUT = int(os.environ.get("FACTORY_PREFLIGHT_TIMEOUT", "25"))
BASE_ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_ASKPASS="/usr/bin/false",
                SSH_ASKPASS="/usr/bin/false", CLOUDSDK_CORE_DISABLE_PROMPTS="1", BROWSER="/usr/bin/false",
                AZURE_CORE_COLLECT_TELEMETRY="no", AZURE_CORE_ONLY_SHOW_ERRORS="true",
                OCI_CLI_SUPPRESS_FILE_PERMISSIONS_WARNING="True")
SECRETISH = re.compile(r"[A-Za-z0-9+/=_.-]{32,}")

def run(argv, env=None, cwd=None):
    try:
        p = subprocess.run(argv, env=env or BASE_ENV, cwd=cwd, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=TIMEOUT)
        return p.returncode, p.stdout, SECRETISH.sub("<…>", p.stderr)
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except FileNotFoundError as e:
        return 127, "", str(e)

def first_line(s, pat=None):
    lines = [l.strip() for l in s.splitlines() if l.strip()]
    if pat:
        hit = [l for l in lines if re.search(pat, l, re.I)]
        lines = hit or lines
    return (lines[0] if lines else "")[:110]

def chk_git(repo, name, r):
    rc, out, err = run(["git", "-C", repo, "ls-remote", "--heads", name, "HEAD"])
    if rc == 0: return "OK", ""
    if rc == 124: return "TIMEOUT", "sem resposta"
    if re.search(r"could not read (Username|Password)|terminal prompts disabled", err, re.I): return "MISSING", "sem credencial"
    if re.search(r"Authentication failed|401|403|expired|revoked", err, re.I): return "EXPIRED", first_line(err, "fatal|error")
    return "ERROR", first_line(err, "fatal|error")

def chk_gcloud(g):
    rc, out, err = run(["gcloud", f"--configuration={g['config']}", "auth", "print-access-token"])
    if rc == 0: return "OK", g.get("account", "")
    if re.search(r"configuration.*does not exist|not found", err, re.I): return "MISSING", "config inexistente"
    if re.search(r"reauth|refresh|expired|invalid_grant|login", err, re.I): return "EXPIRED", first_line(err, "error")
    return "ERROR", first_line(err)

def chk_azure(a):
    d = F.expand(a["config_dir"])
    if not os.path.isdir(d): return "MISSING", f"dir {d} não existe"
    env = dict(BASE_ENV, AZURE_CONFIG_DIR=d)
    rc, out, err = run(["az", "account", "show", "-o", "json"], env=env)
    if rc != 0:
        if re.search(r"az login", err, re.I): return "MISSING", "sem login"
        return "ERROR", first_line(err)
    try: acct = json.loads(out)
    except Exception: acct = {}
    tenant, user = acct.get("tenantId", ""), (acct.get("user") or {}).get("name", "")
    rc2, _, err2 = run(["az", "account", "get-access-token", "-o", "none"], env=env)
    if rc2 != 0: return "EXPIRED", f"{user} token inválido: {first_line(err2, 'error')}"
    if a.get("tenant") and tenant and tenant != a["tenant"]:
        return "WRONG_TENANT", f"{user} tenant={tenant} (esperado {a['tenant']})"
    if a.get("user") and user and user.lower() != a["user"].lower():
        return "WRONG_USER", f"{user} (esperado {a['user']})"
    return "OK", f"{user} tenant={tenant[:8]}…"

def chk_databricks(d):
    if not d.get("profile"): return "MISSING", d.get("note", "sem perfil")[:110]
    rc, out, err = run(["databricks", "current-user", "me", "--profile", d["profile"], "-o", "json"])
    if rc == 0:
        try: return "OK", json.loads(out).get("userName", "")
        except Exception: return "OK", ""
    if rc == 124: return "TIMEOUT", "sem resposta"
    if re.search(r"refresh|expired|invalid|auth login|unauthorized|401|403", err, re.I): return "EXPIRED", first_line(err, "error")
    if re.search(r"has no .* profile|not found|no such profile", err, re.I): return "MISSING", first_line(err)
    return "ERROR", first_line(err)

def chk_oci(o):
    argv = ["oci", "iam", "region", "list", "--profile", o["profile"]]
    if o.get("auth"): argv += ["--auth", o["auth"]]
    rc, out, err = run(argv)
    if rc == 0: return "OK", o.get("region", "")
    both = err + "\n" + SECRETISH.sub("<…>", out)
    if re.search(r"expired|re-authenticate", both, re.I): return "EXPIRED", "sessão expirada"
    if o.get("auth") == "security_token" and re.search(r"^\s*Abort", both, re.M): return "EXPIRED", "sessão expirada (CLI pediu re-autenticação)"
    if re.search(r"profile .* not found|could not find config", err, re.I): return "MISSING", first_line(err)
    return "ERROR", first_line(err) or "abortado"

def checks_for(cfg):
    repo = F.expand(cfg["repo_path"])
    for name, r in (cfg.get("git", {}).get("remotes") or {}).items():
        yield ("git", f"{name} ({r.get('org','')})", r.get("required", True), r.get("renew", ""), lambda r=r, n=name: chk_git(repo, n, r))
    sections = [("gcloud", chk_gcloud, lambda s: s["config"]), ("azure", chk_azure, lambda s: s["config_dir"]),
                ("databricks", chk_databricks, lambda s: s.get("profile") or "-"), ("oci", chk_oci, lambda s: s["profile"])]
    for key, fn, label in sections:
        s = cfg.get(key)
        if not s: continue
        items = [(key, s)] + [(f"{key}:{n}", x) for n, x in (s.get("extra") or {}).items()]
        for k, x in items:
            yield (k, label(x), x.get("required", True), x.get("renew", ""), lambda x=x, fn=fn: fn(x))

def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print("uso: spectrum preflight <projeto|--all>   (alias: factory-preflight)"); print("projetos:", ", ".join(F.project_ids())); return 2
    pids = F.project_ids() if args[0] == "--all" else args
    rows, fails = [], []
    for pid in pids:
        cfg = F.load(pid)
        for kind, target, req, renew, fn in checks_for(cfg):
            st, detail = fn()
            rows.append((pid, kind, target, "sim" if req else "não", st, detail))
            if st != "OK": fails.append((pid, kind, target, req, st, renew))
    w = [max(len(str(r[i])) for r in rows + [("projeto", "checagem", "alvo", "obrig.", "status", "detalhe")]) for i in range(6)]
    w[5] = min(w[5], 70)
    hdr = ("projeto", "checagem", "alvo", "obrig.", "status", "detalhe")
    fmt = lambda r: " | ".join(str(c)[:w[i]].ljust(w[i]) for i, c in enumerate(r))
    print(fmt(hdr)); print("-+-".join("-" * x for x in w))
    for r in rows: print(fmt(r))
    if fails:
        print("\nRenovação sugerida (rodar manualmente; nada foi executado):")
        seen = set()
        for pid, kind, target, req, st, renew in fails:
            if not renew or renew in seen: continue
            seen.add(renew)
            print(f"  [{'obrigatório' if req else 'opcional'}] {pid} {kind} {target}: {renew}")
    bad = [f for f in fails if f[3]]
    print(f"\nResumo: {len(rows)} checagens, {len(rows)-len(fails)} OK, {len(fails)} com problema ({len(bad)} obrigatórias).")
    return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main())
