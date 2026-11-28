# -*- coding: utf-8 -*-
"""Egy kattintasos terep-futtato: frissit, lefuttatja a tools/terrain_jobs.json-ban levo (meg nem futott) feladatokat,
es az eredmenyt feltolti a GitHubra a "terrain-results" agra - nem kell fajlokat masolni vagy elkuldeni.

Lepesek:
  1. git pull (a legujabb eszkozok, adatok es feladatlista) - ha az eszkoz maga valtozott, ujraindul
  2. a feladatok (terrain_jobs.json) sorban lefutnak, ami mar lefutott (.auto_done.json), kimarad
  3. az eredmeny (tours_javaslat.json, terrain_javaslat.txt, naplo) a results/<feladat>/ mappaba kerul, es feltoltodik

Hasznalat:  py tools\\terrain_auto.py            (csak az uj feladatok)
            py tools\\terrain_auto.py --all      (minden feladat ujra)
            py tools\\terrain_auto.py --no-pull  (frissites nelkul)"""
import os
import sys
import json
import time
import shutil
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
JOBS = os.path.join(HERE, "terrain_jobs.json")
DONE = os.path.join(HERE, ".auto_done.json")
BRANCH = "terrain-results"
OUTS = [os.path.join("data", "tours_javaslat.json"), "terrain_javaslat.txt", "terrain_eredmeny.txt", "terrain_eredmeny.json"]


def sh(args, cwd=None, env=None, check=False):
    r = subprocess.run(args, cwd=cwd or ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and r.returncode:
        raise RuntimeError("%s: %s" % (" ".join(args), (r.stderr or r.stdout).strip()))
    return r


def remote_url():
    r = sh(["git", "config", "--get", "remote.origin.url"])
    return r.stdout.strip() or "https://github.com/k0nk3y/AiROGUIDE"


REPO = "k0nk3y/AiROGUIDE"
SYNC = ["tools/terrain_auto.py", "tools/terrain_auto.bat", "tools/terrain_fix.py", "tools/terrain_snap.py", "tools/terrain_map.py", "tools/terrain_route.py", "tools/terrain_check.py", "tools/terrain_jobs.json", "data/tours.json"]


def raw_update():
    """Nem git-mappa (a program ZIP-bol kicsomagolt mappaja): a legujabb eszkozoket es a tours.json-t a GitHubrol toltjuk le (ugyanonnan, ahonnan a program frissul)."""
    import re
    import urllib.request
    ref = "main"
    try:
        rq = urllib.request.Request("https://api.github.com/repos/%s/commits/main" % REPO, headers={"User-Agent": "terrain-auto", "Accept": "application/vnd.github.sha"})
        h = urllib.request.urlopen(rq, timeout=10).read().decode("ascii", "ignore").strip()
        if re.fullmatch(r"[0-9a-f]{40}", h):
            ref = h
    except Exception:
        pass
    changed = False
    for name in SYNC:
        try:
            rq = urllib.request.Request("https://raw.githubusercontent.com/%s/%s/%s" % (REPO, ref, name), headers={"User-Agent": "terrain-auto", "Cache-Control": "no-cache"})
            data = urllib.request.urlopen(rq, timeout=60).read()
        except Exception as e:
            print("Letoltes sikertelen: %s (%s)" % (name, e))
            continue
        p = os.path.join(ROOT, *name.split("/"))
        old = open(p, "rb").read() if os.path.exists(p) else None
        if old != data:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "wb").write(data)
            print("frissitve:", name)
            if name.startswith("tools/") and name.endswith(".py"):
                changed = True
    return changed


def pull():
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        return raw_update()
    r = sh(["git", "pull", "--ff-only"])
    out = (r.stdout + r.stderr).strip()
    print("git pull:", out.splitlines()[-1] if out else "ok")
    return r.returncode == 0 and "Already up to date" not in out and "up to date" not in out


def run_job(job):
    jid = job["id"]
    print("\n=== %s ===" % jid)
    for fn in OUTS:
        try:
            os.remove(os.path.join(ROOT, fn))
        except OSError:
            pass
    env = dict(os.environ, AUTO="1", PYTHONIOENCODING="utf-8")
    env.update({str(k): str(v) for k, v in (job.get("env") or {}).items()})
    cmd = [sys.executable, "-u", os.path.join(HERE, job["cmd"][0])] + list(job["cmd"][1:])
    t0 = time.time()
    log = []
    p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    for ln in p.stdout:
        log.append(ln)
        sys.stdout.write(ln)
        sys.stdout.flush()
    p.wait()
    res = os.path.join(ROOT, "results", jid)
    shutil.rmtree(res, ignore_errors=True)
    os.makedirs(res, exist_ok=True)
    with open(os.path.join(res, "naplo.txt"), "w", encoding="utf-8") as f:
        f.write("".join(log))
        f.write("\n[kilepesi kod %s, %.0f mp]\n" % (p.returncode, time.time() - t0))
    for fn in OUTS:
        src = os.path.join(ROOT, fn)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(res, os.path.basename(fn)))
    tm = os.path.join(ROOT, "data", "terrain_map")
    if os.path.isdir(tm):
        for fn in os.listdir(tm):
            shutil.copy(os.path.join(tm, fn), os.path.join(res, fn))
    return p.returncode == 0


def upload(ids):
    res = os.path.join(ROOT, "results")
    if not os.path.isdir(res):
        return False
    tmp = tempfile.mkdtemp(prefix="terrain_up_")
    try:
        sh(["git", "init", "-q"], cwd=tmp, check=True)
        sh(["git", "checkout", "-q", "-b", BRANCH], cwd=tmp, check=True)
        shutil.copytree(res, os.path.join(tmp, "results"))
        sh(["git", "add", "-A"], cwd=tmp, check=True)
        sh(["git", "-c", "user.name=terrain-auto", "-c", "user.email=terrain-auto@localhost", "commit", "-q", "-m", "terrain results: " + ", ".join(ids)], cwd=tmp, check=True)
        r = sh(["git", "push", "-f", remote_url(), "HEAD:refs/heads/" + BRANCH], cwd=tmp)
        if r.returncode:
            print("FELTOLTES SIKERTELEN:", (r.stderr or r.stdout).strip())
            return False
        print("Feltoltve a(z) %s agra." % BRANCH)
        return True
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    args = sys.argv[1:]
    if "--no-pull" not in args and os.environ.get("TERRAIN_AUTO_STAGE2") != "1":
        if pull():
            print("Az eszkoz frissult - ujrainditas...")
            env = dict(os.environ, TERRAIN_AUTO_STAGE2="1")
            sys.exit(subprocess.call([sys.executable, os.path.abspath(__file__)] + args, env=env))
    jobs = json.load(open(JOBS, encoding="utf-8")).get("jobs", [])
    done = json.load(open(DONE, encoding="utf-8")) if os.path.exists(DONE) and "--all" not in args else []
    todo = [j for j in jobs if j["id"] not in done]
    if not todo:
        print("Nincs uj feladat. (--all: mindent ujra)")
        return
    ran = []
    for j in todo:
        if run_job(j):
            done.append(j["id"])
            ran.append(j["id"])
            json.dump(done, open(DONE, "w", encoding="utf-8"))
        else:
            print("A(z) %s feladat hibaval lefutott - az eredmeny igy is feltoltodik." % j["id"])
            ran.append(j["id"])
    upload(ran)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nLeallitva.")
    except Exception:
        import traceback
        traceback.print_exc()
    if os.name == "nt" and not os.environ.get("AUTO"):
        input("\nNyomj Entert a bezarashoz...")
