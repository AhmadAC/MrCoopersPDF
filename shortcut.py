"""
create_shortcut.py
Creates application shortcuts and registers file associations for MrCoopersPDF
on Windows 10/11 and Fedora Kinoite (KDE Plasma) without compiling to an executable.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any, Sequence

SUPPORTED_EXTENSIONS = [".pdf"]


def get_pythonw_executable() -> str:
    """Finds pythonw.exe for windowless execution on Windows."""
    current_exe = sys.executable
    dir_name = os.path.dirname(current_exe)

    candidates = [
        os.path.join(dir_name, "pythonw.exe"),
        re.sub(
            r"python\.exe$", "pythonw.exe", current_exe, flags=re.IGNORECASE
        ),
        os.path.join(sys.exec_prefix, "pythonw.exe"),
        os.path.join(sys.base_exec_prefix, "pythonw.exe"),
        os.path.join(sys.base_exec_prefix, "Scripts", "pythonw.exe"),
    ]

    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return candidate

    which_path = shutil.which("pythonw.exe") or shutil.which("pythonw")
    if which_path and os.path.isfile(which_path):
        return which_path

    return current_exe


def find_entry_script(project_root: Path) -> Path:
    """Detects the main MrCoopersPDF entry point script in the project directory."""
    candidates = [
        "main.py",
        "MrCoopersPDF.py",
        "run.py",
        "app.py",
    ]
    for name in candidates:
        p = project_root / name
        if p.is_file():
            return p

    for p in project_root.glob("*.py"):
        if p.name == "create_shortcut.py":
            continue
        try:
            content = p.read_text(encoding="utf-8", errors="ignore")
            if "MrCoopersPDF – entry point" in content or "MainWindow()" in content:
                return p
        except Exception:
            continue

    return project_root / "main.py"


def resolve_windows_icon(project_root: Path) -> Path | None:
    """
    Finds or generates a valid Windows .ico file.
    Windows shell requires .ico (PNGs are ignored for context menus and DefaultIcon).
    """
    ico_path = project_root / "icon.ico"
    if ico_path.exists():
        return ico_path

    png_path = project_root / "icon_512.png"
    if not png_path.exists():
        png_candidates = list(project_root.glob("*.png"))
        if png_candidates:
            png_path = png_candidates[0]

    if png_path.exists():
        try:
            from PIL import Image

            img = Image.open(png_path)
            img.save(
                ico_path,
                format="ICO",
                sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
            )
            print(f"[INFO] Generated {ico_path.name} from {png_path.name}")
            return ico_path
        except Exception:
            pass

    return None


def register_windows_association(
    app_name: str,
    python_exe: str,
    target_script: Path,
    icon_path: Path | None,
    extensions: Sequence[str] = SUPPORTED_EXTENSIONS,
):
    """
    Registers the application under HKCU so Windows adds it to:
    - The "Open with" submenu for the specified extensions.
    - The "How do you want to open this file?" dialog.
    - Direct Explorer context menu ("Open with <App>").
    """
    if sys.platform != "win32":
        return

    import ctypes

    try:
        import winreg as _winreg
        winreg: Any = _winreg
    except ImportError:
        winreg = None

    if winreg is None:
        return

    python_exe_str = os.path.abspath(python_exe)
    target_script_str = os.path.abspath(target_script)

    prog_id = f"{app_name}.Assoc"
    open_command = f'"{python_exe_str}" "{target_script_str}" "%1"'
    capabilities_path = rf"Software\{app_name}\Capabilities"

    # Normalize extensions (.pdf, .PDF -> .pdf)
    norm_exts = [
        ext.lower() if ext.startswith(".") else f".{ext.lower()}"
        for ext in extensions
    ]

    try:
        # 1. Create the ProgID and execution command
        with winreg.CreateKey(
            winreg.HKEY_CURRENT_USER, rf"Software\Classes\{prog_id}"
        ) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, f"{app_name} Document")
            winreg.SetValueEx(
                key, "FriendlyTypeName", 0, winreg.REG_SZ, f"{app_name} Document"
            )

        with winreg.CreateKey(
            winreg.HKEY_CURRENT_USER,
            rf"Software\Classes\{prog_id}\shell\open\command",
        ) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, open_command)

        # Handle Icon Assignment
        icon_str = str(icon_path.resolve()) if (icon_path and icon_path.exists()) else ""
        icon_val = f'"{icon_str}",0' if icon_str else ""

        if icon_val:
            with winreg.CreateKey(
                winreg.HKEY_CURRENT_USER,
                rf"Software\Classes\{prog_id}\DefaultIcon",
            ) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, icon_val)

        # Application identity
        with winreg.CreateKey(
            winreg.HKEY_CURRENT_USER, rf"Software\Classes\{prog_id}\Application"
        ) as key:
            winreg.SetValueEx(key, "ApplicationName", 0, winreg.REG_SZ, app_name)
            winreg.SetValueEx(key, "ApplicationCompany", 0, winreg.REG_SZ, app_name)
            winreg.SetValueEx(
                key,
                "ApplicationDescription",
                0,
                winreg.REG_SZ,
                f"{app_name} — fast desktop PDF editor",
            )
            if icon_val:
                winreg.SetValueEx(key, "ApplicationIcon", 0, winreg.REG_SZ, icon_val)

        # Supported types for this ProgID
        with winreg.CreateKey(
            winreg.HKEY_CURRENT_USER, rf"Software\Classes\{prog_id}\SupportedTypes"
        ) as key:
            for ext in norm_exts:
                winreg.SetValueEx(key, ext, 0, winreg.REG_SZ, "")

        # 2. Register for each extension
        for ext in norm_exts:
            # Associate extension to ProgID
            with winreg.CreateKey(
                winreg.HKEY_CURRENT_USER, rf"Software\Classes\{ext}"
            ) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, prog_id)

            # Standard OpenWithProgids
            with winreg.CreateKey(
                winreg.HKEY_CURRENT_USER, rf"Software\Classes\{ext}\OpenWithProgids"
            ) as key:
                winreg.SetValueEx(key, prog_id, 0, winreg.REG_NONE, b"")

            # CRITICAL: Windows 10 & 11 Explorer OpenWithProgids
            # Explorer reads this specific key to populate the "Open with" flyout list
            with winreg.CreateKey(
                winreg.HKEY_CURRENT_USER,
                rf"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\{ext}\OpenWithProgids",
            ) as key:
                winreg.SetValueEx(key, prog_id, 0, winreg.REG_NONE, b"")

            # Direct Right-Click Context Menu ("Open with MrCoopersPDF")
            context_menu_path = (
                rf"Software\Classes\SystemFileAssociations\{ext}\shell\{app_name}"
            )
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, context_menu_path) as key:
                winreg.SetValueEx(
                    key, "", 0, winreg.REG_SZ, f"Open with {app_name}"
                )
                if icon_str:
                    winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, icon_str)

            with winreg.CreateKey(
                winreg.HKEY_CURRENT_USER, rf"{context_menu_path}\command"
            ) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, open_command)

        # 3. Register Application Capabilities for Default Apps Settings
        with winreg.CreateKey(
            winreg.HKEY_CURRENT_USER, capabilities_path
        ) as key:
            winreg.SetValueEx(key, "ApplicationName", 0, winreg.REG_SZ, app_name)
            winreg.SetValueEx(
                key,
                "ApplicationDescription",
                0,
                winreg.REG_SZ,
                f"{app_name} — fast desktop PDF editor",
            )

        with winreg.CreateKey(
            winreg.HKEY_CURRENT_USER, rf"{capabilities_path}\FileAssociations"
        ) as key:
            for ext in norm_exts:
                winreg.SetValueEx(key, ext, 0, winreg.REG_SZ, prog_id)

        with winreg.CreateKey(
            winreg.HKEY_CURRENT_USER, r"Software\RegisteredApplications"
        ) as key:
            winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, capabilities_path)

        # 4. Notify Windows Shell to refresh associations and context menus immediately
        SHCNE_ASSOCCHANGED = 0x08000000
        SHCNF_IDLIST = 0x0000
        windll: Any = getattr(ctypes, "windll", None)
        if windll:
            windll.shell32.SHChangeNotify(
                SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None
            )

        print(
            f"[SUCCESS] Registered 'Open with' and context menu for: {', '.join(norm_exts)}"
        )
    except Exception as e:
        print(f"[ERROR] Failed registering Windows file association: {e}")


def create_windows_shortcut(
    app_name: str,
    python_exe: str,
    target_script: Path,
    working_dir: Path,
    icon_path: Path | None,
):
    """Creates a Windows .lnk shortcut in the project folder, Desktop, and Start Menu."""
    destinations = [
        working_dir / f"{app_name}.lnk",
    ]

    user_profile = os.environ.get("USERPROFILE")
    appdata = os.environ.get("APPDATA")

    if user_profile:
        desktop_dir = Path(user_profile) / "Desktop"
        if desktop_dir.is_dir():
            destinations.append(desktop_dir / f"{app_name}.lnk")

    if appdata:
        start_menu_dir = (
            Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        )
        if start_menu_dir.is_dir():
            destinations.append(start_menu_dir / f"{app_name}.lnk")

    def ps_quote(s: Any) -> str:
        return "'" + str(s).replace("'", "''") + "'"

    print(f"Target interpreter : {python_exe}")
    print(f"Target script      : {target_script}")

    for dest in destinations:
        if dest.exists():
            try:
                dest.unlink()
            except Exception:
                pass

        ps_command = f"""
        $WshShell = New-Object -ComObject WScript.Shell
        $Shortcut = $WshShell.CreateShortcut({ps_quote(dest)})
        $Shortcut.TargetPath = {ps_quote(python_exe)}
        $Shortcut.Arguments = {ps_quote(f'"{target_script}"')}
        $Shortcut.WorkingDirectory = {ps_quote(working_dir)}
        $Shortcut.Description = "MrCoopersPDF — fast desktop PDF editor"
        """
        if icon_path and icon_path.exists():
            ps_command += f"\n$Shortcut.IconLocation = {ps_quote(icon_path.resolve())}"

        ps_command += "\n$Shortcut.Save()"

        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_command],
                check=True,
                capture_output=True,
                text=True,
            )
            print(f"[SUCCESS] Created shortcut: {dest}")
        except subprocess.CalledProcessError as e:
            print(f"[ERROR] Failed creating {dest}: {e.stderr.strip()}")


def create_linux_shortcut(
    app_name: str,
    python_exe: str,
    target_script: Path,
    working_dir: Path,
    icon_path: Path | None,
):
    desktop_entry = f"""[Desktop Entry]
Version=1.0
Type=Application
Name={app_name}
GenericName=PDF Editor
Comment=Fast desktop PDF editor
Exec=env QT_USE_PORTAL=1 "{python_exe}" "{target_script}" %F
Path={working_dir}
Icon={icon_path.resolve() if icon_path and icon_path.exists() else 'application-pdf'}
Terminal=false
StartupNotify=true
MimeType=application/pdf;
Categories=Office;Viewer;Graphics;
"""

    home_dir = Path.home()
    destinations = [
        working_dir / "MrCoopersPDF.desktop",
        home_dir / ".local" / "share" / "applications" / "MrCoopersPDF.desktop",
    ]

    desktop_folder = home_dir / "Desktop"
    if desktop_folder.is_dir():
        destinations.append(desktop_folder / "MrCoopersPDF.desktop")

    for dest in destinations:
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            dest.write_text(desktop_entry, encoding="utf-8")
            dest.chmod(
                dest.stat().st_mode | stat.S_IXUSR | stat.S_IRUSR | stat.S_IWUSR
            )

            if "Desktop" in str(dest):
                shutil_gio = shutil.which("gio")
                if shutil_gio:
                    subprocess.run(
                        [
                            shutil_gio,
                            "set",
                            str(dest),
                            "metadata::trusted",
                            "true",
                        ],
                        check=False,
                        capture_output=True,
                    )

            print(f"[SUCCESS] Created shortcut: {dest}")
        except Exception as e:
            print(f"[ERROR] Failed writing to {dest}: {e}")

    if shutil.which("update-desktop-database"):
        subprocess.run(
            [
                "update-desktop-database",
                str(home_dir / ".local" / "share" / "applications"),
            ],
            check=False,
            capture_output=True,
        )


def main():
    project_root = Path(__file__).resolve().parent
    app_name = "MrCoopersPDF"

    target_script = find_entry_script(project_root)
    if not target_script.exists():
        print(f"Error: Entry point script not found in {project_root}.")
        sys.exit(1)

    print(f"Configuring shortcuts and associations for {app_name}...")

    if sys.platform == "win32":
        python_exe = get_pythonw_executable()
        icon_path = resolve_windows_icon(project_root)

        create_windows_shortcut(
            app_name, python_exe, target_script, project_root, icon_path
        )
        register_windows_association(
            app_name, python_exe, target_script, icon_path, SUPPORTED_EXTENSIONS
        )

    elif sys.platform.startswith("linux"):
        python_exe = sys.executable
        png = project_root / "icon_512.png"
        ico = project_root / "icon.ico"
        icon_path = png if png.exists() else (ico if ico.exists() else None)

        create_linux_shortcut(
            app_name, python_exe, target_script, project_root, icon_path
        )
    else:
        print(f"Unsupported operating system: {sys.platform}")


if __name__ == "__main__":
    main()