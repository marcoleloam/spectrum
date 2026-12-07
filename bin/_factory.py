"""Shared helpers for spectrum env / preflight / git-credential. No secrets are read or printed.

State lives in SPECTRUM_HOME (default ~/.t3/spectrum); FACTORY_ROOT is accepted as a legacy alias."""
import os, sys, tomllib, shlex

ROOT = os.path.expanduser(os.environ.get("SPECTRUM_HOME") or os.environ.get("FACTORY_ROOT") or "~/.t3/spectrum")
PROJECTS = os.path.join(ROOT, "projects")

def expand(p):
    return os.path.expanduser(os.path.expandvars(p)) if p else p

def project_ids():
    return sorted(f[:-5] for f in os.listdir(PROJECTS) if f.endswith(".toml"))

def load(pid):
    path = os.path.join(PROJECTS, pid + ".toml")
    if not os.path.isfile(path):
        sys.exit(f"factory: projeto desconhecido '{pid}'. Disponíveis: {', '.join(project_ids())}")
    with open(path, "rb") as fh:
        return tomllib.load(fh)

def env_for(cfg):
    """Return ordered dict of env vars for a project (empty string = unset)."""
    env = {
        "FACTORY_PROJECT": cfg["id"],
        "FACTORY_REPO": expand(cfg["repo_path"]),
        "CLOUDSDK_ACTIVE_CONFIG_NAME": (cfg.get("gcloud") or {}).get("config", ""),
        "AZURE_CONFIG_DIR": expand((cfg.get("azure") or {}).get("config_dir", "")),
        "DATABRICKS_CONFIG_PROFILE": (cfg.get("databricks") or {}).get("profile", ""),
        "OCI_CLI_PROFILE": (cfg.get("oci") or {}).get("profile", ""),
    }
    if (cfg.get("oci") or {}).get("auth") == "security_token":
        env["OCI_CLI_AUTH"] = "security_token"
    else:
        env["OCI_CLI_AUTH"] = ""
    return env

def shell_exports(cfg):
    out = []
    for k, v in env_for(cfg).items():
        out.append(f"export {k}={shlex.quote(v)}" if v else f"unset {k}")
    return "\n".join(out)

def summary(cfg):
    e = env_for(cfg)
    show = lambda v: v if v else "-"
    return (f"[factory] projeto={cfg['id']}  repo={e['FACTORY_REPO']}\n"
            f"[factory] gcloud={show(e['CLOUDSDK_ACTIVE_CONFIG_NAME'])}  azure={show(e['AZURE_CONFIG_DIR'])}  "
            f"databricks={show(e['DATABRICKS_CONFIG_PROFILE'])}  oci={show(e['OCI_CLI_PROFILE'])}")

if __name__ == "__main__":
    cmd, pid = sys.argv[1], sys.argv[2]
    cfg = load(pid)
    if cmd == "exports":
        print(shell_exports(cfg))
    elif cmd == "summary":
        print(summary(cfg))
    elif cmd == "repo":
        print(env_for(cfg)["FACTORY_REPO"])
