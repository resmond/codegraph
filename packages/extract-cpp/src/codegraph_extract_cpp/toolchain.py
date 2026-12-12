"""libclang setup that exactly matches the compiler a project was built with (docs/projects.md,
"Why the compiler version matters"; the FreeCAD lessons are in docs/build-log-2026-11.md).

Per project (schema 0.4): the compiler and the project/skip rules come from its profile
(codegraph_schema/projects/<name>.toml). FreeCAD:

- Library: Ubuntu's libclang 21.1.8 (``libclang-21.so.1``), the same version as FreeCAD's pixi
  ``clang++``. The pixi env's own ``libclang.so.13`` is clang 23 (conda ``libclang13``); with
  clang 21's builtin headers it fails on x86 SIMD built-ins and truncates TUs at 20 errors.
- Headers: the pixi compiler's resource dir and include search list. libclang ignores the conda
  compiler's ``.cfg`` include setup, so we pass ``-nostdinc -nostdinc++`` and then ``-isystem``
  for every path the real ``clang++`` searches.
- ``-ferror-limit=0``: never stop a TU early; errors are counted in the ``tu`` record instead.
- C translation units (``.c``, e.g. LinuxCNC) get the compiler's C include search list
  (``base_args("c")``); libclang picks the language from the file suffix.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path

from codegraph_schema.projects import Project, load_project


@dataclass(frozen=True)
class Toolchain:
    """libclang setup for one project's C++ build (a ``codegraph_schema.projects.Project``)."""

    project: Project

    @classmethod
    def for_project(
        cls, name: str, root: str | Path | None = None, build: str | Path | None = None
    ):
        p = load_project(name, root)
        if build is not None and p.cpp is not None:
            p = replace(p, cpp=replace(p.cpp, build=str(Path(build).relative_to(p.root))))
        if p.cpp is None:
            raise ValueError(f"project {name!r} has no C++ build")
        return cls(p)

    @property
    def root(self) -> Path:
        return self.project.root

    freecad = root  # older name, kept for callers that still use it

    @property
    def build(self) -> Path:
        return self.project.build

    libclang_path: Path = Path("/usr/lib/llvm-21/lib/libclang-21.so.1")

    @property
    def libclang(self) -> Path:
        return self.libclang_path

    @property
    def clangxx(self) -> Path:
        return self.project.compiler

    @property
    def resource_dir(self) -> Path:
        out = subprocess.run(
            [str(self.clangxx), "-print-resource-dir"], capture_output=True, text=True, check=True
        )
        return Path(out.stdout.strip())

    @property
    def compile_db(self) -> Path:
        return self.build / "compile_commands.json"

    def version(self) -> str:
        out = subprocess.run([str(self.clangxx), "--version"], capture_output=True, text=True)
        return out.stdout.splitlines()[0] if out.stdout else "unknown"

    def base_args(self, lang: str = "c++") -> list[str]:
        """Flags that reproduce the compiler's own include search order for ``lang`` ("c++" or
        "c": a C translation unit must not see libstdc++'s directories first)."""
        out = subprocess.run(
            [str(self.clangxx), "-E", "-x", lang, "-", "-v"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        ).stderr
        inc = out.split("#include <...> search starts here:")[1].split("End of search list.")[0]
        args = ["-ferror-limit=0", "-nostdinc"]
        if lang != "c":  # unused in C, and an error under -Werror (LinuxCNC's module_helper.c)
            args.append("-nostdinc++")
        args += ["-resource-dir", str(self.resource_dir)]
        for d in inc.split():
            args += ["-isystem", d]
        return args

    def check_versions(self) -> tuple[str, str]:
        """Return (libclang version, compiler version); raise if their x.y.z differ."""
        import re

        import clang.cindex as ci

        ci.Config.set_library_file(str(self.libclang))
        lib = ci.conf.lib
        lib.clang_getClangVersion.restype = ci._CXString
        libv = ci._CXString.from_result(lib.clang_getClangVersion())
        ccv = self.version()

        def ver(text: str) -> str:
            m = re.search(r"clang version (\d+\.\d+\.\d+)", text)
            return m.group(1) if m else "?"

        if ver(libv) != ver(ccv) or ver(libv) == "?":
            raise RuntimeError(
                f"libclang {ver(libv)} ({self.libclang}) does not match the compiler {ver(ccv)} "
                f"({self.clangxx}); results would be unreliable."
            )
        return libv, ccv

    def is_project_file(self, path: str) -> bool:
        return self.project.is_project_file(path)

    def skip_tu(self, path: str) -> bool:
        return self.project.skip_tu(path)

    def rel(self, path: str) -> str:
        """Path relative to the checkout, normalised: a moc file that a .cpp includes reaches
        its header as ``build/.../autogen/include/../../../src/Gui/Action.h``."""
        return self.project.rel(path)

    def module_of(self, rel: str) -> str:
        return self.project.module_of(rel)


# Options whose value is a directory or file to read, joined (-Iinclude) or as the next argument.
_PATH_OPTIONS = ("-I", "-isystem", "-iquote", "-idirafter", "-include", "-imacros")


def _absolute_paths(args: list[str], d: str) -> list[str]:
    """``-I../include`` -> ``-I/checkout/include``. libclang names a header by the include
    directory it was found in, so with a relative one the header is ``../include/hal.h``: not
    under the checkout, hence not project code, and its declarations are lost."""

    def absolute(p: str) -> str:  # an absolute path stays as written
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(d, p))

    out: list[str] = []
    value = False  # this argument is the value of the option before it
    for a in args:
        if value:
            a, value = absolute(a), False
        elif a in _PATH_OPTIONS:
            value = True
        else:
            for o in _PATH_OPTIONS:
                if a.startswith(o):
                    a = o + absolute(a[len(o) :])
                    break
        out.append(a)
    return out


def load_compile_db(tc: Toolchain) -> list[dict]:
    """Entries with ``file`` and cleaned ``args`` (no compiler, -c, -o, or the source itself).

    Entries for the compiler's internal ``-cc1`` invocations (bear records them beside the
    driver's own entry) are dropped: libclang cannot parse them.

    Relative paths (autotools under bear, e.g. LinuxCNC: ``-I.``, ``hal/hal_lib.c``) are relative
    to the entry's ``directory``: the source is matched there and ``-working-directory`` tells
    libclang where to resolve the rest; include paths are made absolute (``_absolute_paths``).
    CMake writes absolute paths, so FreeCAD is unaffected."""
    entries = []
    for e in json.loads(tc.compile_db.read_text()):
        raw = e.get("arguments") or shlex.split(e["command"])
        if "-cc1" in raw:  # bear also records the driver's internal clang -cc1 invocation
            continue
        d = e.get("directory", "")
        src = os.path.normpath(os.path.join(d, e["file"]))
        e = {**e, "file": src}
        args, skip = ([f"-working-directory={d}"] if d else []), False
        for a in raw[1:]:
            if skip:
                skip = False
                continue
            if a == "-o":
                skip = True
                continue
            if a == "-c" or a == src or os.path.normpath(os.path.join(d, a)) == src:
                continue
            args.append(a)
        if d:
            args = _absolute_paths(args, d)
        entries.append({"file": e["file"], "dir": e.get("directory", ""), "args": args})
    return entries
