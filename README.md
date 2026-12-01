# ⇄ Sitecore Switcher

[![Python](https://img.shields.io/badge/Python-3.12-blue?logo=python&logoColor=white)](https://python.org)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-0078d4?logo=windows&logoColor=white)](https://microsoft.com)
[![UI](https://img.shields.io/badge/UI-tkinter%20dark%20theme-6366f1)](#-the-dashboard)

A dark-themed Windows desktop app for developers who run **several local Sitecore instances on one machine**.

Every Sitecore XP install brings its own IIS sites (CM/CD, xConnect, Identity Server), app pools, a Solr
service and several xConnect background services. Running all of them at once uses a lot of RAM and CPU and
can cause port or binding clashes. With Sitecore Switcher you pick a site and click **Switch**. The app stops
everything that belongs to your other sites and starts the chosen one in the right order.

<div align="center">
  <img src="assets/icon.png" width="80" alt="Sitecore Switcher icon"/>
</div>

---

## 📑 Contents

1. [Requirements](#-requirements)
2. [Installation](#-installation)
   - [Option A: Installer (recommended)](#option-a--installer-recommended)
   - [Option B: Portable EXE](#option-b--portable-exe)
   - [Option C: Run from source](#option-c--run-from-source)
3. [First run](#-first-run)
4. [Features](#-features)
5. [The dashboard](#-the-dashboard)
6. [How discovery works](#-how-discovery-works)
7. [How switching works](#-how-switching-works)
8. [Status pills](#-status-pills)
9. [Adding and editing sites manually](#-adding-and-editing-sites-manually)
10. [System tray](#-system-tray)
11. [Keyboard shortcuts and command-line options](#-keyboard-shortcuts-and-command-line-options)
12. [Where data is stored](#-where-data-is-stored)
13. [Start with Windows](#-start-with-windows)
14. [Building from source](#-building-from-source)
15. [Uninstalling](#-uninstalling)
16. [Troubleshooting](#-troubleshooting)
17. [Project layout](#-project-layout)
18. [Known limitations](#-known-limitations)

---

## 💻 Requirements

| Requirement | Notes |
|---|---|
| **Windows 10 or 11 (x64)** | Uses `sc.exe`, `appcmd.exe` and the Windows UAC APIs. |
| **IIS installed** | `C:\Windows\System32\inetsrv\appcmd.exe` must exist to control websites and app pools. |
| **Administrator rights** | Needed to read the IIS configuration and to start or stop sites and services. The app asks for them through UAC. |
| **Local Sitecore instances** | Installed the usual way (SIF / SIA): IIS sites, Solr as a Windows service, xConnect job services. |
| Python 3.10+ (source only) | Only if you run from source. The EXE and installer bundle everything. |

---

## 📥 Installation

### Option A: Installer (recommended)

1. Get **`SitecoreSwitcherSetup.exe`**. You can build it yourself with `build.ps1`, see [Building from source](#-building-from-source).
2. Double-click it and accept the UAC prompt (the installer needs admin rights to write to Program Files).
3. Follow the wizard. You can choose:
   - **Create a desktop shortcut** (checked by default)
   - **Start with Windows (minimized to the tray)** (unchecked by default, see [Start with Windows](#-start-with-windows))
4. Optionally tick **Launch Sitecore Switcher** on the last page.

What the installer does:

| Item | Location |
|---|---|
| Program | `C:\Program Files\Sitecore Switcher\SitecoreSwitcher.exe` |
| Start-menu entries | *Sitecore Switcher* and *Uninstall Sitecore Switcher* |
| Desktop shortcut | Optional |
| Logon task | Optional scheduled task `SitecoreSwitcher` (runs with highest privileges) |
| Uninstaller | Listed under *Settings → Apps → Installed apps* |

### Option B: Portable EXE

`dist\SitecoreSwitcher.exe` is a single, self-contained file. No Python or other install is needed.

1. Copy `SitecoreSwitcher.exe` anywhere, for example `C:\Tools\`.
2. Double-click it. Windows shows a UAC prompt because the EXE has an embedded *requireAdministrator* manifest.

### Option C: Run from source

```powershell
git clone <your-repo-url> SitecoreSwitcher
cd SitecoreSwitcher
py -m pip install -r requirements.txt
py sitecore_switcher.py
```

Dependencies (`requirements.txt`):

| Package | Used for |
|---|---|
| `pystray` | System-tray icon and menu |
| `pillow` | Drawing the tray, window and `.ico` icons |

Both are optional at runtime. Without them the app still works, but it has no tray icon and closing the window exits the app.

When run from source, the app relaunches itself elevated through UAC. Use `--no-elevate` to stay in read-only mode.

---

## 🚀 First run

1. **Accept the UAC prompt.** If you decline, the app opens in **read-only mode**: it shows a yellow banner
   and a *Read-only* badge, and it can show service status but cannot start or stop anything.
   Click **Restart as administrator** in the banner at any time.
2. The dashboard is empty the first time. Click **✦ Discover sites**.
3. Discover scans your machine and lists every Sitecore instance it found, each marked **NEW** or **UPDATE**,
   with its URL, number of IIS sites and services, and the Solr service it uses.
4. Untick anything you don't want and click **Import selected**.
5. Select a site in the left list and click **⇄ Switch to this site**. That's it.

---

## ✨ Features

| Feature | What it does |
|---|---|
| **One-click switch** | Stops every other site's components and starts the selected site's components in dependency order. |
| **Auto-discovery** | Finds Sitecore instances and links their xConnect, Identity Server, Solr and job services automatically. |
| **Start / Stop a whole site** | Start a site without touching the others, or stop it while keeping parts that other running sites share. |
| **Per-component control** | Start or stop any single IIS site or Windows service with the ▶ / ■ buttons on its row. |
| **Live status** | Status pills for every site and component, refreshed in the background every 5 seconds. |
| **Smart stop of shared parts** | A Solr service (or any component) used by more than one site keeps running if a site still needs it. |
| **App pool handling** | Starts a site's app pools before the site. When stopping, it stops a pool only if no other running site uses it. |
| **IIS auto-start** | If `WAS` / `W3SVC` are stopped, they are started before any IIS site. |
| **Parallel execution** | Components in the same phase start or stop in parallel (up to 8 at a time) to keep switching fast. |
| **Warm-up request** | After a successful switch, the app requests the site URL so Sitecore boots, and logs the HTTP status and time taken. |
| **Quick links** | **Open site** opens the site URL and **Sitecore login** opens `<url>/sitecore` in your browser. |
| **Activity log** | Timestamped, colour-coded log of every action and its result (✓ success, ✗ failure with the error message). |
| **System tray** | Closing the window hides it to the tray. The tray menu switches sites, stops all sites or quits. Shows Windows notifications. |
| **Search** | Filter the site list by name, URL or IIS site name. |
| **Colours and avatars** | Each site gets a colour and initials avatar. You can change the colour in Edit. |
| **Self-elevation** | Asks for admin rights through UAC. Falls back to read-only mode if declined. |
| **Single instance** | Launching the app a second time brings the existing window to the front instead of opening a new one. |
| **High-DPI aware** | Sharp text and correctly scaled controls at 125% / 150% / 200% display scaling. |
| **Dark title bar** | Uses the native Windows dark title bar to match the theme. |

---

## 🖥 The dashboard

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ ⇄ Sitecore Switcher        [spinner: Switching…] 🛡 Administrator  ⟳ ✦ +     │  ← header
├──────────────────────────────────────────────────────────────────────────────┤
│ ⚠ Running without administrator rights…        [Restart as administrator]    │  ← read-only only
├───────────────┬──────────────────────────────────────────────────────────────┤
│ SITES       8 │  NB  nbe                                       ● Running     │
│ [Search…    ] │      https://nbesc.dev.local ↗                               │
│ ┌───────────┐ │  [⇄ Switch to this site] [▶ Start] [■ Stop]   Open site …  ✎ 🗑 │
│ │NB nbe   ● │ │  ☑ Stop other sites when switching   ☑ Warm up after switching│
│ └───────────┘ │  COMPONENTS                    3 IIS sites · 1 Solr · 3 svcs │
│ ┌───────────┐ │  [IIS SITE] nbesc.dev.local          ● Running   ▶ ■         │
│ │FA fab     ● │ │  [SOLR]     solrsolr-8.11.2          ● Running   ▶ ■         │
│ └───────────┘ │  [SERVICE]  nbexconnect…-IndexWorker ● Running   ▶ ■         │
├───────────────┴──────────────────────────────────────────────────────────────┤
│ ACTIVITY                                                              Clear │
│ 11:49:48  Switching to nbe …                                                 │
├──────────────────────────────────────────────────────────────────────────────┤
│ ● Active: nbe     IIS: readable                            Updated 11:50:02 │  ← status bar
└──────────────────────────────────────────────────────────────────────────────┘
```

| Area | Contents |
|---|---|
| **Header** | App title, a spinner with the running operation's name, the *Administrator* or *Read-only* badge, and the **Refresh**, **Discover** and **Add site** buttons. |
| **Sites list** (left) | One card per site with its avatar, name, host and status pill. Click to select, double-click to switch. The selected card has an indigo border. |
| **Detail panel** (right) | The selected site's name, URL, overall status, action buttons, switch options and the list of components. |
| **Component rows** | A coloured badge (**IIS SITE** indigo, **SOLR** orange, **SERVICE** cyan), the name, hosts and app pool (IIS sites), a status pill, and ▶ / ■ buttons. |
| **Activity** | Log of everything the app does. Keeps the last 500 lines. **Clear** empties it. |
| **Status bar** | Which sites are fully running, how many are partially running, whether IIS is readable, and the last refresh time. |

While an operation runs, the action buttons are disabled so two operations can't overlap. Refresh, Discover and Add site stay available.

---

## 🔍 How discovery works

**✦ Discover** builds site profiles from what is installed on the machine. It never changes anything.

1. **Collect IIS sites.** As administrator, it reads every IIS site with `appcmd`: name, state, bindings
   (host names, http/https), physical path and app pools.
   Without admin rights it falls back to the folders in `C:\inetpub\wwwroot` that contain a `web.config`.
2. **Group by naming convention.** The site name is normalised by removing the domain suffix
   (`.dev.local`, `.local`, `.localhost`, `.test`) and a trailing role word
   (`sc`, `cm`, `cd`, `xconnect`, `collection`, `identityserver`, `identity`, `ma`, `mareporting`, `prc`,
   `processingengine`, `refdata`, `reporting`, `search`, `cortexprocessing`, `cortexreporting`, `xdb`). For example:

   | IIS site | Group |
   |---|---|
   | `nbesc.dev.local`, `nbexconnect.dev.local`, `nbeidentityserver.dev.local` | **nbe** |
   | `fab.cm`, `fab.cd`, `fab.collection`, `fab.identityserver`, `fab.search` … | **fab** |
   | `hbccm.dev.local`, `hbccd.dev.local` | **hbc** |

3. **Find the Sitecore web roots.** A site counts as a Sitecore CM/CD root if `bin\Sitecore.Kernel.dll` exists.
   Groups without one (leftover identity servers, unrelated sites) are skipped.
4. **Link by configuration.** For every web root it reads `App_Config\ConnectionStrings.config` and the
   `identityServerAuthority` variable under `App_Config\Include` / `App_Config\Environment`:
   - every `http(s)://host` URL (`xconnect.collection`, `xdb.referencedata.client`, the identity authority …) is matched
     against IIS bindings, and the matching site joins the group.
   - the **port** of `solr.search` (e.g. `https://localhost:9595/solr`) is matched against the Solr services.
5. **Find Solr ports.** For every Windows service with `solr` in its name, it reads the port from:
   - NSSM-wrapped services: the `-p <port>` argument in the service's registry `AppParameters`
   - Procrun / other services: `SOLR_PORT=` or `SOLR_PORT_LISTEN=` in `<solr root>\bin\solr.in.cmd` (default `8983`)
6. **Attach job services.** Services whose executable lives inside a group's site folder (for example
   `…\nbexconnect.dev.local\App_Data\jobs\continuous\IndexWorker\…`) join that group. Services named
   `*-IndexWorker`, `*-MarketingAutomationService`, `*-ProcessingEngineService` … are matched by name if the path doesn't match.
7. **Pick the URL.** The CM (a root whose name contains `cm` / `sc`) becomes the site URL, using its first
   host binding, and `https` if an https binding exists.

On import, a discovered site whose **name matches an existing site** updates it (URL, IIS sites, services).
The existing colour and ID are kept. New sites get the next free colour.

> Discovery is a best guess based on standard SIF naming. Always check the result in **Edit**.

---

## ⇄ How switching works

When you click **Switch to this site** (or double-click a card, or pick a site in the tray menu):

1. A fresh snapshot of all services and IIS states is taken.
2. **Stop list** = every IIS site and service of **all other sites**, minus anything the target site also uses,
   minus anything already stopped or not installed.
   (If *Stop other sites when switching* is unticked, the stop list is empty.)
3. **Start list** = every IIS site and service of the target site.
4. Steps run in this order. Each step runs its items in parallel:

   | # | Phase | Details |
   |---|---|---|
   | 1 | Stop services | Non-Solr services of the other sites (xConnect jobs) |
   | 2 | Stop IIS sites | |
   | 3 | Stop app pools | Only pools no longer used by a running site and not needed by the target |
   | 4 | Stop Solr | |
   | 5 | Start Solr | |
   | 6 | Start IIS | `WAS` and `W3SVC`, only if they are stopped |
   | 7 | Start app pools | The target's IIS sites' pools |
   | 8 | Start IIS sites | |
   | 9 | Start services | xConnect jobs and any other services |

5. Each action is checked: services are polled until they reach *Running* / *Stopped* (120 s timeout), and
   IIS objects are re-queried after `appcmd start/stop`. Items already in the right state are skipped
   and logged as `already running` / `already stopped`.
6. The log shows the total time and the number of errors. A Windows notification appears when the window is hidden in the tray.
7. If there were no errors and *Warm up site after switching* is ticked, a background request is sent to the
   site URL (5-minute timeout, local certificates accepted). The log reports e.g. `nbe responded 200 after 48s`.

**Other actions**

| Button | Behaviour |
|---|---|
| **▶ Start** | Starts this site's components. Doesn't stop anything else. |
| **■ Stop** | Stops this site's components, **except** those shared with another site that is currently running or partially running. The log says how many were kept. |
| **▶ / ■ on a row** | Starts or stops just that one IIS site (with its app pools on start) or service. |
| **Stop all sites** (tray) | Stops every component of every site. |

---

## 🟢 Status pills

| Pill | Meaning |
|---|---|
| 🟢 **Running** | All components are running (for a site) / the component is running. |
| 🔴 **Stopped** | Nothing is running. |
| 🟠 **Partial** | Some components of the site are running and some are not. |
| 🟠 **Pending** | A service or site is starting or stopping right now. |
| ⚪ **Unknown** | The state can't be read. IIS sites always show this in read-only mode. |
| ⚪ **Not found** | The IIS site or service named in the profile doesn't exist (renamed or uninstalled). |
| ⚪ **No components** | The site profile has no IIS sites or services yet. |

A site's status ignores *Unknown* components. In read-only mode, a site's status is based on its services only.

---

## ✎ Adding and editing sites manually

Click **+ Add site** (`Ctrl+N`), or select a site and click **✎ Edit**.

| Field | Description |
|---|---|
| **Name** | Display name (required). |
| **Site URL** | Used by *Open site*, *Sitecore login* and warm-up. Leave as `https://` to have no URL. |
| **Colour** | One of 8 accent colours for the avatar. |
| **IIS sites** | Multi-select list of all IIS sites (or `wwwroot` folders in read-only mode). |
| **Windows services** | Multi-select list of every Windows service on the machine. |

Each list has:
- a **Filter** box. Your selection is kept while you filter.
- **Show selected only**, to review what's ticked.
- a counter of selected items.
- selected items sorted to the top when the dialog opens.

`Ctrl+Enter` saves and `Esc` cancels. **🗑** removes a site profile after a confirmation. It **only removes the
profile**; IIS sites and services are not touched.

---

## 🗂 System tray

When `pystray` and `pillow` are available:

- **Closing the window (X) hides the app to the tray.** The first time, a notification explains this.
- **Double-click / left-click** the tray icon → opens the window.
- **Right-click** the tray icon:
  - *Open Sitecore Switcher*
  - one entry per site. The fully running site has a radio mark. Click a site to switch to it.
  - *Stop all sites*
  - *Quit* (the only way to fully exit while the tray is active)
- While the window is hidden, status refreshes every 15 s instead of 5 s, and finished switches show a notification.

---

## ⌨ Keyboard shortcuts and command-line options

| Shortcut | Action |
|---|---|
| `F5` | Refresh status now |
| `Ctrl+N` | Add a site |
| `Ctrl+F` | Focus the search box |
| Double-click a site card | Switch to that site |
| `Ctrl+Enter` (in Edit) | Save |
| `Esc` (in a dialog) | Close the dialog |

| Argument | Effect |
|---|---|
| `--no-elevate` | Don't ask for UAC; run in read-only mode (source runs only; the EXE's manifest always asks). |
| `--minimized` | Start hidden in the tray (used by the *Start with Windows* task). |

```powershell
py sitecore_switcher.py --no-elevate
```

---

## 💾 Where data is stored

Everything is in one JSON file:

```
%LOCALAPPDATA%\SitecoreSwitcher\profiles.json
```

```json
{
  "profiles": [
    {
      "name": "nbe",
      "url": "https://nbesc.dev.local",
      "sites": ["nbeidentityserver.dev.local", "nbesc.dev.local", "nbexconnect.dev.local"],
      "services": ["solrsolr-8.11.2", "nbexconnect.dev.local-IndexWorker"],
      "color": "#6366f1",
      "id": "3f9c1a7b2e4d"
    }
  ],
  "settings": {
    "stop_others": true,
    "warmup": true,
    "minimize_to_tray": true,
    "selected": "3f9c1a7b2e4d",
    "tray_hint_shown": true
  }
}
```

| Setting | Default | Meaning |
|---|---|---|
| `stop_others` | `true` | "Stop other sites when switching" checkbox |
| `warmup` | `true` | "Warm up site after switching" checkbox |
| `minimize_to_tray` | `true` | Close button hides to tray. Set to `false` (with the app closed) to make X exit. |
| `selected` | – | Last selected site, restored at startup |
| `tray_hint_shown` | `false` | Whether the "still running in the tray" tip was shown |

The file is written atomically (temp file + replace). Back it up or copy it to another machine to move your
profiles. Uninstalling does **not** delete it.

---

## 🔁 Start with Windows

Tick **Start with Windows (minimized to the tray)** in the installer. This creates a scheduled task:

```
Task name : SitecoreSwitcher
Trigger   : At log on
Run level : Highest privileges
Command   : "C:\Program Files\Sitecore Switcher\SitecoreSwitcher.exe" --minimized
```

A scheduled task is used because Windows silently blocks programs that need elevation from starting through the
`Run` registry key. To add or remove it manually (from an elevated PowerShell):

```powershell
schtasks /Create /F /TN "SitecoreSwitcher" /TR "\"C:\Program Files\Sitecore Switcher\SitecoreSwitcher.exe\" --minimized" /SC ONLOGON /RL HIGHEST
```

```powershell
schtasks /Delete /F /TN "SitecoreSwitcher"
```

---

## 🛠 Building from source

One command builds everything:

```powershell
.\build.ps1
```

It will:
1. install `pystray`, `pillow` and `pyinstaller`
2. build **`dist\SitecoreSwitcher.exe`** from `sitecore_switcher.spec` (single file, no console window,
   embedded admin manifest, app icon)
3. if **Inno Setup 6** is installed, compile **`dist\SitecoreSwitcherSetup.exe`** from `installer\SitecoreSwitcher.iss`

To install Inno Setup:

```powershell
winget install JRSoftware.InnoSetup
```

Manual steps, if you prefer:

```powershell
py -m pip install -r requirements.txt pyinstaller
```

```powershell
py -m PyInstaller sitecore_switcher.spec --noconfirm --clean
```

```powershell
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" installer\SitecoreSwitcher.iss
```

To change the version shown by the installer, edit `#define AppVersion` in `installer\SitecoreSwitcher.iss`.
The icon (`assets\icon.ico`) is generated by `make_icon_image()` in `sitecore_switcher.py`. Regenerate it with:

```powershell
py -c "import sitecore_switcher as u; u.make_icon_image(256).save('assets/icon.ico', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])"
```

---

## 🗑 Uninstalling

- **Installer version:** *Settings → Apps → Installed apps → Sitecore Switcher → Uninstall*. This closes the app,
  removes the program, its shortcuts and the logon task.
- **Portable EXE:** quit from the tray menu and delete the file.
- In both cases, delete `%LOCALAPPDATA%\SitecoreSwitcher` to remove your saved profiles.

Uninstalling never touches IIS sites, app pools, Solr or any other service.

---

## 🧯 Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Yellow banner *"Running without administrator rights"* | UAC was declined, or the app ran with `--no-elevate`. Click **Restart as administrator**. |
| IIS sites show **Unknown** | IIS config can't be read without admin rights. Restart as administrator. |
| A component shows **Not found** | The IIS site or service was renamed or removed. Click **Edit** and update the list, or run **Discover** again. |
| `✗ … The service cannot be started, either because it is disabled…` | The service's startup type is *Disabled*. Set it to *Manual* in `services.msc`. |
| An IIS site fails to start (binding in use) | Another site uses the same IP:port:host binding. Make sure *Stop other sites when switching* is ticked, or stop the conflicting site. |
| Solr not linked by Discover | `solr.search` has no explicit port, or the Solr service's port couldn't be read. Add the Solr service in **Edit**. |
| Wrong items grouped together | Discovery uses naming conventions. Fix the lists in **Edit**; the profile is never overwritten unless you re-import it. |
| Warm-up says *failed* or times out | Sitecore may still be booting, or the URL/host isn't in your `hosts` file. Open the site manually. |
| Nothing happens when launching a second time | The app is already running (single instance). Look for the icon in the tray's hidden icons (^). |
| Closing the window exits the app | `pystray` / `pillow` are missing (source runs) or `minimize_to_tray` is `false`. |
| SmartScreen warning on first run | The EXE is unsigned. Click **More info → Run anyway**, or sign the binary with your code-signing certificate. |

The **Activity** panel always shows the exact error returned by `sc.exe` or `appcmd.exe`.

---

## 🧩 Project layout

| File | Purpose |
|---|---|
| `sitecore_switcher.py` | UI (tkinter): theme, widgets, dashboard, Edit and Discover dialogs, tray, background threading, entry point |
| `core.py` | System layer: `sc.exe` / `appcmd.exe` control, status snapshots, switch executor, discovery, profile store |
| `requirements.txt` | Runtime dependencies (`pystray`, `pillow`) |
| `sitecore_switcher.spec` | PyInstaller build definition (single file, admin manifest, icon) |
| `build.ps1` | Builds the EXE and, if available, the installer |
| `installer\SitecoreSwitcher.iss` | Inno Setup 6 installer script |
| `assets\icon.ico`, `assets\icon.png` | App icon |

**Architecture notes**
- All system calls run on background threads. Results are sent to the UI thread through a queue polled every 80 ms, so the window never freezes.
- A status snapshot costs one `sc query` call plus four `appcmd list` calls (about 0.2 s).
- Commands run with `CREATE_NO_WINDOW`, so no console windows flash.

---

## ⚠ Known limitations

- Windows only, and only for **local** IIS-hosted Sitecore. Docker / container-based Sitecore is not covered.
- SQL Server is not started or stopped, because it is usually shared by all instances. You can add `MSSQLSERVER` /
  `MSSQL$SQLEXPRESS` to a site's services in **Edit** if you want it controlled.
- Discovery relies on standard SIF naming and folder layout. Custom setups may need manual edits.
- Warm-up requests ignore TLS certificate errors on purpose, because local dev certificates are usually self-signed.
