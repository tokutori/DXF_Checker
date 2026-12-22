"""対象 OS 上で DXF Checker の配布アプリをビルドし、自己試験する。

Windows x64 では単一実行ファイル、Apple Silicon の Mac では
``DXF_Checker.app`` を PyInstaller で作成する。Release workflow が
各 OS の runner 上でこのモジュールを実行する。
"""

from __future__ import annotations

import argparse
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import platform
import struct
import subprocess
import sys
import tempfile

from . import __version__

PACKAGE = Path(__file__).resolve().parent
PROJECT = PACKAGE.parent
RESULTS = PROJECT / "dist" / "app"
APP_NAME = "DXF_Checker"


def _target() -> tuple[str, tuple[str, ...]]:
    architecture = platform.machine().lower()
    if (
        sys.platform == "win32"
        and architecture in ("amd64", "x86_64")
        and struct.calcsize("P") == 8
    ):
        return "windows-x64", ("--onefile",)
    if sys.platform == "darwin" and architecture == "arm64":
        return "macos-arm64", (
            "--onedir",
            "--target-architecture",
            "arm64",
            "--osx-bundle-identifier",
            "io.github.tokutori.dxfchecker",
        )
    raise RuntimeError(
        "ビルドには対象 OS の Windows x64 または Apple Silicon の Mac が必要である。"
    )


def _build(output: Path, platform_options: tuple[str, ...]) -> None:
    requirements = PROJECT / "requirements-build.txt"
    expected = requirements.read_text(encoding="utf-8").strip()
    try:
        installed = f"PyInstaller=={version('PyInstaller')}"
    except PackageNotFoundError:
        installed = None
    if installed != expected:
        raise RuntimeError(
            "`python -m pip install -r requirements-build.txt` で"
            "ビルド用の依存関係を準備すること。"
        )
    try:
        import tkinter
    except ImportError as error:
        raise RuntimeError("Tkinter 付きの Python でビルドすること。") from error
    print(
        f"Python {platform.python_version()} / Tk {tkinter.TkVersion} / "
        f"{installed} / DXF Checker {__version__}",
        flush=True,
    )

    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--windowed",
        "--noupx",
        "--name",
        APP_NAME,
        "--paths",
        str(PROJECT),
        "--distpath",
        str(output / "dist"),
        "--workpath",
        str(output / "work"),
        "--specpath",
        str(output / "spec"),
        *platform_options,
        str(PROJECT / "app_entry.py"),
    ]
    subprocess.run(command, cwd=PROJECT, check=True)


def _receipt_ok(receipt: object) -> bool:
    return (
        isinstance(receipt, dict)
        and receipt.get("ok") is True
        and receipt.get("version") == __version__
        and receipt.get("level") == 1
        and receipt.get("entity_count") == 4
        and receipt.get("drawn_count_a") == 4
        and receipt.get("drawn_count_b") == 4
    )


def _verify(output: Path, executable: Path) -> None:
    excluded = {
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONEXECUTABLE",
        "VIRTUAL_ENV",
        "TCL_LIBRARY",
        "TK_LIBRARY",
        "TCLLIBPATH",
        "DYLD_LIBRARY_PATH",
        "DYLD_FRAMEWORK_PATH",
    }
    env = {
        name: value
        for name, value in os.environ.items()
        if name.upper() not in excluded
    }
    if sys.platform == "win32":
        windows = Path(os.environ["SystemRoot"])
        env["PATH"] = os.pathsep.join((str(windows / "System32"), str(windows)))
    else:
        env["PATH"] = os.defpath

    with tempfile.TemporaryDirectory(prefix="dxf-checker-app-test-") as temporary:
        report = Path(temporary) / "self-test.json"
        process = subprocess.run(
            [str(executable), "--self-test", str(report)],
            cwd=temporary,
            env=env,
            timeout=240,
        )
        if not report.is_file():
            raise RuntimeError(
                "配布アプリの自己試験結果が無い。"
                f"終了コード {process.returncode}"
            )
        payload = report.read_bytes()
        receipt = json.loads(payload)
        if process.returncode != 0 or not _receipt_ok(receipt):
            raise RuntimeError(
                "配布アプリの自己試験結果が基準と異なる。"
                f"終了コード {process.returncode} / {receipt}"
            )
        (output / "self-test.json").write_bytes(payload)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="DXF Checker の配布アプリをビルドする。"
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="ビルド済みのアプリで自己試験を実行する。",
    )
    args = parser.parse_args(argv)
    try:
        target, platform_options = _target()
        output = RESULTS / target
        macos = target == "macos-arm64"
        artifact = output / "dist" / (APP_NAME + (".app" if macos else ".exe"))
        executable = (
            artifact / "Contents" / "MacOS" / APP_NAME if macos else artifact
        )
        if not args.verify:
            _build(output, platform_options)
        if not executable.is_file():
            raise RuntimeError(f"配布アプリを確認できない。{artifact}")
        if args.verify:
            _verify(output, executable)
            print(output / "self-test.json")
        else:
            print(artifact)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
