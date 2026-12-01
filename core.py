"""System layer for Sitecore Switcher.

Windows services (sc.exe), IIS (appcmd.exe), Sitecore instance discovery
and profile persistence. No UI code lives here.
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
import winreg
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from urllib.parse import urlparse

APP_NAME = "Sitecore Switcher"
CREATE_NO_WINDOW = 0x08000000
WINDIR = os.environ.get("windir", r"C:\Windows")
APPCMD = os.path.join(WINDIR, "System32", "inetsrv", "appcmd.exe")
SC = os.path.join(WINDIR, "System32", "sc.exe")
WWWROOT = os.path.join(os.environ.get("SystemDrive", "C:") + "\\", "inetpub", "wwwroot")
DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "SitecoreSwitcher")
DATA_FILE = os.path.join(DATA_DIR, "profiles.json")

PALETTE = ["#6366f1", "#10b981", "#f59e0b", "#ec4899", "#06b6d4", "#8b5cf6", "#f97316", "#84cc16"]

RUNNING, STOPPED, PENDING, PARTIAL, UNKNOWN, MISSING, EMPTY = (
    "running", "stopped", "pending", "partial", "unknown", "missing", "empty")

DEFAULT_SETTINGS = {
    "stop_others": True,      # stop every other site's components when switching
    "warmup": True,           # request the CM URL after a switch so Sitecore boots
    "minimize_to_tray": True,
    "selected": None,
    "tray_hint_shown": False,
}


# --------------------------------------------------------------------------- utils
def run(args, timeout=60):
    """Run a console command without flashing a window. Returns (code, output)."""
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           creationflags=CREATE_NO_WINDOW, encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError:
        return -1, f"not found: {args[0]}"
    except subprocess.TimeoutExpired:
        return -2, "timed out"


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin(extra_args=()) -> bool:
    """Re-run this program elevated through UAC. True if the elevated copy launched."""
    args = [a for a in sys.argv[1:] if a != "--no-elevate"] + list(extra_args)
    if getattr(sys, "frozen", False):
        exe, params = sys.executable, args
    else:
        exe = sys.executable
        pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(pyw):
            exe = pyw
        params = [os.path.abspath(sys.argv[0])] + args
    line = subprocess.list2cmdline(params)
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, line, None, 1)
    return rc > 32


def is_solr(service_name: str) -> bool:
    return "solr" in service_name.lower()


# --------------------------------------------------------------------------- model
@dataclass
class Profile:
    name: str
    url: str = ""
    sites: list = field(default_factory=list)
    services: list = field(default_factory=list)
    color: str = PALETTE[0]
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})

    @property
    def component_count(self):
        return len(self.sites) + len(self.services)


class Store:
    """profiles.json under %LOCALAPPDATA%\\SitecoreSwitcher."""

    def __init__(self, path=DATA_FILE):
        self.path = path
        self.profiles: list[Profile] = []
        self.settings = dict(DEFAULT_SETTINGS)
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        self.profiles = [Profile.from_dict(p) for p in data.get("profiles", [])]
        self.settings.update(data.get("settings", {}))

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"profiles": [asdict(p) for p in self.profiles],
                       "settings": self.settings}, f, indent=2)
        os.replace(tmp, self.path)

    def get(self, pid):
        return next((p for p in self.profiles if p.id == pid), None)

    def next_color(self):
        used = {p.color for p in self.profiles}
        return next((c for c in PALETTE if c not in used), PALETTE[len(self.profiles) % len(PALETTE)])

    def upsert(self, profile: Profile):
        for i, p in enumerate(self.profiles):
            if p.id == profile.id:
                self.profiles[i] = profile
                break
        else:
            self.profiles.append(profile)
        self.save()

    def delete(self, pid):
        self.profiles = [p for p in self.profiles if p.id != pid]
        self.save()


# --------------------------------------------------------------------------- snapshot
_SC_STATES = {1: STOPPED, 2: PENDING, 3: PENDING, 4: RUNNING, 5: PENDING, 6: PENDING, 7: STOPPED}


@dataclass
class IISSite:
    name: str
    state: str
    hosts: list
    https: bool
    path: str
    pools: list


@dataclass
class Snapshot:
    services: dict            # lower name -> state
    service_names: dict       # lower name -> real name
    iis_ok: bool
    sites: dict               # lower name -> IISSite
    pools: dict               # lower name -> state
    taken_at: float

    def service_state(self, name):
        return self.services.get(name.lower(), MISSING)

    def site_state(self, name):
        if not self.iis_ok:
            return UNKNOWN
        s = self.sites.get(name.lower())
        return s.state if s else MISSING

    def component_states(self, p: Profile):
        return [self.site_state(s) for s in p.sites] + [self.service_state(s) for s in p.services]

    def profile_state(self, p: Profile):
        states = [s for s in self.component_states(p) if s != UNKNOWN]
        if not p.component_count:
            return EMPTY
        if not states:
            return UNKNOWN
        if PENDING in states:
            return PENDING
        up = states.count(RUNNING)
        if up == len(states):
            return RUNNING
        return STOPPED if up == 0 else PARTIAL

    def pool_sites(self, pool):
        return [s for s in self.sites.values() if pool.lower() in (x.lower() for x in s.pools)]


def query_services():
    code, out = run([SC, "query", "type=", "service", "state=", "all"], timeout=30)
    states, names, cur = {}, {}, None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("SERVICE_NAME:"):
            cur = line.split(":", 1)[1].strip()
            names[cur.lower()] = cur
        elif cur and line.startswith("STATE") and ":" in line:
            m = re.search(r":\s*(\d+)", line)
            if m:
                states[cur.lower()] = _SC_STATES.get(int(m.group(1)), UNKNOWN)
    return states, names


def _appcmd_xml(*args):
    code, out = run([APPCMD, "list", *args, "/xml"], timeout=30)
    if code != 0 or "<appcmd" not in out:
        return None
    try:
        return ET.fromstring(out[out.index("<appcmd"):])
    except ET.ParseError:
        return None


def _parse_bindings(bindings: str):
    hosts, https = [], False
    for b in bindings.split(","):
        if "/" not in b:
            continue
        proto, info = b.split("/", 1)
        if proto.lower() not in ("http", "https"):
            continue
        https = https or proto.lower() == "https"
        host = info.rsplit(":", 1)[-1].strip()
        if host and host not in hosts:
            hosts.append(host)
    return hosts, https


def query_iis():
    """Returns (sites, pools) or (None, None) when IIS is unreadable (not admin / not installed)."""
    if not os.path.exists(APPCMD):
        return None, None
    xs = _appcmd_xml("site")
    if xs is None:
        return None, None
    xa, xv, xp = _appcmd_xml("app"), _appcmd_xml("vdir"), _appcmd_xml("apppool")
    sites = {}
    for el in xs.findall("SITE"):
        name = el.get("SITE.NAME", "")
        hosts, https = _parse_bindings(el.get("bindings", ""))
        st = el.get("state", "").lower()
        state = RUNNING if st == "started" else STOPPED if st == "stopped" else (
            PENDING if st in ("starting", "stopping") else UNKNOWN)
        sites[name.lower()] = IISSite(name, state, hosts, https, "", [])
    for el in (xa.findall("APP") if xa is not None else []):
        s = sites.get(el.get("SITE.NAME", "").lower())
        pool = el.get("APPPOOL.NAME")
        if s and pool and pool not in s.pools:
            s.pools.append(pool)
    for el in (xv.findall("VDIR") if xv is not None else []):
        vname = el.get("VDIR.NAME", "")
        if vname.endswith("/") and vname.count("/") == 1:      # root vdir of root app
            s = sites.get(vname[:-1].lower())
            if s:
                s.path = os.path.expandvars(el.get("physicalPath", ""))
    pools = {}
    for el in (xp.findall("APPPOOL") if xp is not None else []):
        st = el.get("state", "").lower()
        pools[el.get("APPPOOL.NAME", "").lower()] = RUNNING if st == "started" else (
            STOPPED if st == "stopped" else PENDING)
    return sites, pools


def take_snapshot() -> Snapshot:
    with ThreadPoolExecutor(2) as ex:
        fs, fi = ex.submit(query_services), ex.submit(query_iis)
        (states, names), (sites, pools) = fs.result(), fi.result()
    return Snapshot(states, names, sites is not None, sites or {}, pools or {}, time.time())


# --------------------------------------------------------------------------- actions
def _sc_state(name):
    code, out = run([SC, "query", name], timeout=15)
    m = re.search(r"STATE\s*:\s*(\d+)", out)
    return _SC_STATES.get(int(m.group(1)), UNKNOWN) if m else MISSING


def service_action(name, start: bool, timeout=120):
    target = RUNNING if start else STOPPED
    if _sc_state(name) == target:
        return True, "already " + target
    code, out = run([SC, "start" if start else "stop", name], timeout=30)
    if code not in (0, 1056, 1062):          # already running / not started are fine
        m = re.search(r"FAILED\s+\d+:\s*(.+)", out, re.S)
        msg = (m.group(1) if m else out).strip().splitlines()
        return False, (msg[0] if msg else f"sc exit code {code}")
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = _sc_state(name)
        if st == target:
            return True, target
        if st == MISSING:
            return False, "service not found"
        time.sleep(0.6)
    return False, f"timed out waiting for {target}"


def _iis_state(kind, name):
    code, out = run([APPCMD, "list", kind, f"/{kind}.name:{name}", "/text:state"], timeout=15)
    out = out.strip().lower()
    return RUNNING if out == "started" else STOPPED if out == "stopped" else UNKNOWN


def _iis_action(kind, name, start: bool):
    target = RUNNING if start else STOPPED
    if _iis_state(kind, name) == target:
        return True, "already " + target
    code, out = run([APPCMD, "start" if start else "stop", kind, f"/{kind}.name:{name}"], timeout=60)
    for _ in range(20):
        if _iis_state(kind, name) == target:
            return True, target
        time.sleep(0.3)
    m = re.search(r"message:([^)]*)", out)
    return False, (m.group(1) if m else out).strip() or f"appcmd exit code {code}"


def pool_action(name, start):
    return _iis_action("apppool", name, start)


def site_action(name, start):
    return _iis_action("site", name, start)


class Executor:
    """Applies a start/stop plan in dependency order with per-phase parallelism.

    Start order: Solr -> app pools + IIS sites -> other services (xConnect jobs)
    Stop order : other services -> IIS sites -> unused app pools -> Solr
    """

    def __init__(self, log):
        self.log = log          # log(message, level) where level in info/ok/warn/err
        self.errors = 0

    def _batch(self, label, items, fn):
        if not items:
            return
        self.log(f"{label}: {', '.join(items)}", "info")
        with ThreadPoolExecutor(max(1, min(8, len(items)))) as ex:
            for name, (ok, msg) in zip(items, ex.map(fn, items)):
                if ok:
                    self.log(f"  ✓ {name} — {msg}", "ok")
                else:
                    self.errors += 1
                    self.log(f"  ✗ {name} — {msg}", "err")

    def apply(self, snap: Snapshot, start_sites=(), start_services=(), stop_sites=(), stop_services=()):
        self.errors = 0
        start_sites = [s for s in dict.fromkeys(start_sites)]
        start_services = [s for s in dict.fromkeys(start_services)]
        stop_sites = [s for s in dict.fromkeys(stop_sites)
                      if s.lower() not in {x.lower() for x in start_sites}
                      and snap.site_state(s) not in (STOPPED, MISSING)]
        stop_services = [s for s in dict.fromkeys(stop_services)
                         if s.lower() not in {x.lower() for x in start_services}
                         and snap.service_state(s) not in (STOPPED, MISSING)]

        # ---- stop
        self._batch("Stopping services", [s for s in stop_services if not is_solr(s)],
                    lambda n: service_action(n, False))
        self._batch("Stopping IIS sites", stop_sites, lambda n: site_action(n, False))
        if stop_sites and snap.iis_ok:
            stopping = {s.lower() for s in stop_sites}
            keep_pools = {p.lower() for s in start_sites for p in self._site_pools(snap, s)}
            pools = []
            for s in stop_sites:
                for pool in self._site_pools(snap, s):
                    users = snap.pool_sites(pool)
                    others_up = any(u.name.lower() not in stopping and u.state == RUNNING for u in users)
                    if pool.lower() not in keep_pools and not others_up and pool not in pools:
                        pools.append(pool)
            self._batch("Stopping app pools", pools, lambda n: pool_action(n, False))
        self._batch("Stopping Solr", [s for s in stop_services if is_solr(s)],
                    lambda n: service_action(n, False))

        # ---- start
        self._batch("Starting Solr", [s for s in start_services if is_solr(s)],
                    lambda n: service_action(n, True))
        if start_sites:
            for core_svc in ("WAS", "W3SVC"):
                if snap.service_state(core_svc) not in (RUNNING, MISSING):
                    self._batch("Starting IIS", [core_svc], lambda n: service_action(n, True))
            pools = list(dict.fromkeys(p for s in start_sites for p in self._site_pools(snap, s)))
            self._batch("Starting app pools", pools, lambda n: pool_action(n, True))
            self._batch("Starting IIS sites", start_sites, lambda n: site_action(n, True))
        self._batch("Starting services", [s for s in start_services if not is_solr(s)],
                    lambda n: service_action(n, True))
        return self.errors

    @staticmethod
    def _site_pools(snap, site):
        s = snap.sites.get(site.lower())
        if s and s.pools:
            return s.pools
        return [site] if not snap.iis_ok else []   # Sitecore installs name pools after sites


def warm_up(url, timeout=300):
    """Request the site so Sitecore boots. Returns (ok, status, seconds)."""
    if not url:
        return False, "no URL", 0
    ctx = ssl.create_default_context()
    ctx.check_hostname = False             # local dev certificates
    ctx.verify_mode = ssl.CERT_NONE
    t = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "SitecoreSwitcher/1.0"})
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return True, str(r.status), time.time() - t
    except urllib.error.HTTPError as e:
        return e.code < 500, str(e.code), time.time() - t
    except Exception as e:  # noqa: BLE001 - report anything to the activity log
        return False, str(getattr(e, "reason", e)), time.time() - t


# --------------------------------------------------------------------------- discovery
_SUFFIX_RE = re.compile(r"\.(dev\.local|local|localhost|test)$", re.I)
_ROLE_RE = re.compile(
    r"[.\-_]?(xconnect|collection|identityserver|identity|cm|cd|sc|mareporting|ma|prc|"
    r"processingengine|refdata|reporting|search|cortexprocessing|cortexreporting|xdb)$", re.I)
_JOB_RE = re.compile(r"-(IndexWorker|MarketingAutomationService|ProcessingEngineService|"
                     r"AutomationEngine|CortexProcessing\w*|XConnectSearchIndexer)$", re.I)


def group_key(name: str):
    """'nbesc.dev.local' -> 'nbe', 'fab.collection' -> 'fab', 'hbccm.dev.local' -> 'hbc'."""
    base = _SUFFIX_RE.sub("", name)
    stripped = _ROLE_RE.sub("", base).strip(".-_")
    return stripped or base


def _services_with_paths():
    script = ("Get-CimInstance Win32_Service | Select-Object Name,PathName | "
              "ConvertTo-Json -Compress")
    code, out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=60)
    try:
        data = json.loads(out[out.index("["):]) if "[" in out else []
    except ValueError:
        data = []
    result = {}
    for d in data:
        path = (d.get("PathName") or "").strip()
        exe = path[1:path.index('"', 1)] if path.startswith('"') and '"' in path[1:] else path.split(" -")[0]
        result[d.get("Name", "")] = exe
    return result


def _solr_port(service, exe):
    try:   # NSSM-wrapped Solr keeps args in the service registry key
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            rf"SYSTEM\CurrentControlSet\Services\{service}\Parameters") as k:
            params = str(winreg.QueryValueEx(k, "AppParameters")[0])
            m = re.search(r"-p\s+(\d+)", params)
            if m:
                return int(m.group(1))
            root = str(winreg.QueryValueEx(k, "AppDirectory")[0])
    except OSError:
        root = None
    if not root:
        low = exe.lower()
        root = exe[:low.index("\\daemon")] if "\\daemon" in low else os.path.dirname(os.path.dirname(exe))
    for candidate in (os.path.join(root, "bin", "solr.in.cmd"), os.path.join(os.path.dirname(root), "bin", "solr.in.cmd")):
        try:
            with open(candidate, encoding="utf-8", errors="replace") as f:
                for line in f:
                    m = re.match(r"\s*set\s+SOLR_PORT(?:_LISTEN)?\s*=\s*(\d+)", line, re.I)
                    if m:
                        return int(m.group(1))
            return 8983
        except OSError:
            continue
    return None


def _read_connection_strings(root):
    path = os.path.join(root, "App_Config", "ConnectionStrings.config")
    try:
        tree = ET.parse(path)
    except (OSError, ET.ParseError):
        return {}
    return {el.get("name", ""): el.get("connectionString", "") for el in tree.getroot().iter("add")}


def _identity_authority(root):
    pattern = re.compile(r'name="identityServerAuthority"\s+value="(https?://[^"]+)"', re.I)
    for sub in ("Include", "Environment"):
        for dirpath, _, files in os.walk(os.path.join(root, "App_Config", sub)):
            for fn in files:
                if fn.lower().endswith(".config"):
                    try:
                        with open(os.path.join(dirpath, fn), encoding="utf-8", errors="replace") as f:
                            m = pattern.search(f.read())
                    except OSError:
                        continue
                    if m:
                        return m.group(1)
    return None


def _is_sitecore_web(root):
    return os.path.exists(os.path.join(root, "bin", "Sitecore.Kernel.dll"))


def discover(snap: Snapshot | None = None):
    """Build Profile suggestions from IIS sites, Windows services and Sitecore configs.

    Returns (profiles, notes)."""
    snap = snap or take_snapshot()
    notes = []
    if snap.iis_ok:
        sites = list(snap.sites.values())
    else:
        notes.append("IIS config is not readable without admin rights — "
                     "site names were inferred from C:\\inetpub\\wwwroot folders.")
        sites = []
        if os.path.isdir(WWWROOT):
            for d in sorted(os.listdir(WWWROOT)):
                full = os.path.join(WWWROOT, d)
                if os.path.exists(os.path.join(full, "web.config")):
                    sites.append(IISSite(d, UNKNOWN, [d], True, full, [d]))

    svc_paths = _services_with_paths()
    solr_ports = {}
    for name, exe in svc_paths.items():
        if is_solr(name):
            port = _solr_port(name, exe)
            if port:
                solr_ports.setdefault(port, name)

    host_to_site = {}
    for s in sites:
        for h in s.hosts + [s.name]:
            host_to_site.setdefault(h.lower(), s)

    groups: dict[str, dict] = {}

    def group(key):
        return groups.setdefault(key.lower(), {"name": key, "sites": [], "services": [], "web": []})

    for s in sites:
        g = group(group_key(s.name))
        g["sites"].append(s)
        if s.path and _is_sitecore_web(s.path):
            g["web"].append(s)

    # link by configuration: xConnect / identity / Solr referenced from the CM web.config tree
    for g in groups.values():
        for web in list(g["web"]):
            cs = _read_connection_strings(web.path)
            urls = [v for v in cs.values() if v.lower().startswith("http")]
            auth = _identity_authority(web.path)
            if auth:
                urls.append(auth)
            for u in urls:
                host = (urlparse(u.split(";")[0]).hostname or "").lower()
                linked = host_to_site.get(host)
                if linked and linked not in g["sites"]:
                    g["sites"].append(linked)
            solr = cs.get("solr.search", "")
            port = urlparse(solr.split(";")[0]).port if solr.startswith("http") else None
            if port and port in solr_ports and solr_ports[port] not in g["services"]:
                g["services"].append(solr_ports[port])

    # xConnect job services: by install path, then by name
    for name, exe in svc_paths.items():
        if is_solr(name):
            continue
        owner = None
        low = exe.lower()
        for g in groups.values():
            if any(s.path and low.startswith(s.path.lower().rstrip("\\") + "\\") for s in g["sites"]):
                owner = g
                break
        if owner is None and _JOB_RE.search(name):
            owner = groups.get(group_key(_JOB_RE.sub("", name)).lower())
        if owner is not None and name not in owner["services"]:
            owner["services"].append(name)

    profiles = []
    for key, g in sorted(groups.items()):
        if not g["web"]:
            continue                      # not a Sitecore instance (identity-only leftovers etc.)
        cm = sorted(g["web"], key=lambda s: (not re.search(r"(cm|sc)([.\-]|$)", s.name, re.I), s.name))[0]
        host = next((h for h in cm.hosts if h != "*"), cm.name)
        url = f"{'https' if cm.https else 'http'}://{host}"
        profiles.append(Profile(
            name=g["name"], url=url,
            sites=sorted({s.name for s in g["sites"]}, key=str.lower),
            services=sorted(g["services"], key=lambda n: (not is_solr(n), n.lower()))))
    return profiles, notes
