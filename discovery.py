"""Find the installed Windows executable."""
import os
import shutil
import winreg
from pathlib import Path

import psutil


def registry_programs():
    uninstall = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, uninstall, 0, winreg.KEY_READ | view) as root:
                    for i in range(winreg.QueryInfoKey(root)[0]):
                        try:
                            with winreg.OpenKey(root, winreg.EnumKey(root, i)) as product:
                                name = winreg.QueryValueEx(product, "DisplayName")[0]
                                if not name.lower().startswith("tecplot 360"):
                                    continue
                                for field in ("DisplayIcon", "InstallLocation"):
                                    try:
                                        raw = winreg.QueryValueEx(product, field)[0]
                                    except OSError:
                                        continue
                                    if raw:
                                        path = Path(os.path.expandvars(raw.split(",")[0].strip('" ')))
                                        yield path if field == "DisplayIcon" else path / "bin" / "tec360.exe"
                        except OSError:
                            continue
            except OSError:
                continue


def discover():
    programs = []
    for proc in psutil.process_iter(["name"]):
        if (proc.info["name"] or "").lower() == "tec360.exe":
            try:
                programs.append(Path(proc.exe()))
            except (psutil.Error, OSError):
                pass
    in_path = shutil.which("tec360.exe")
    if in_path:
        programs.append(Path(in_path))
    programs.extend(registry_programs())
    if os.environ.get("TECPLOT_360_HOME"):
        programs.append(Path(os.environ["TECPLOT_360_HOME"]) / "bin" / "tec360.exe")
    for env in ("ProgramW6432", "ProgramFiles"):
        if os.environ.get(env):
            programs.extend(sorted((Path(os.environ[env]) / "Tecplot").glob("Tecplot 360*/bin/tec360.exe"), reverse=True))
    return next((str(p) for p in programs if p.name.lower() == "tec360.exe" and p.is_file()), "")
