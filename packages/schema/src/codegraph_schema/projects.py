"""Project profiles: what codegraph indexes for each source tree (schema 0.4, multi-project).

A profile (``projects/<name>.toml`` in this package) says where a project is and how to read it:
its C++ build (compile_commands.json, the compiler libclang must match, which paths are the
project's own code and which TUs to skip), its Python files, the git paths for churn and
co-change, how paths map to modules, and how the night run syncs it. FreeCAD's profile
reproduces codegraph's behaviour from before profiles existed.

Every fact a run produces belongs to one project; in Neo4j each fact node carries ``project``
and a ``uid`` of ``<project>:<usr | path | id | name>``, unique across projects.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

DEFAULT_PROJECT = "freecad"


@dataclass(frozen=True)
class CppProfile:
    build: str = "build/release"
    compiler: str = ""
    project_dirs: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    skip_tu: tuple[str, ...] = ()
    skip_tu_names: tuple[str, ...] = ()
    generated: tuple[str, ...] = ()  # path prefixes (relative) of generated sources outside build


@dataclass(frozen=True)
class Project:
    name: str
    root: Path
    module_rule: str = "depth:2"
    cpp: CppProfile | None = None
    python_paths: tuple[str, ...] = ()
    python_exclude: tuple[str, ...] = ()
    python_strip_prefix: str = ""
    git_paths: tuple[str, ...] = ()
    git_suffixes: tuple[str, ...] = ()
    sync: dict = field(default_factory=dict)
    build_command: str = ""
    flow_load: bool = False  # [flow] load: cg-load takes flow.jsonl (control flow, schema 0.6)
    flow_cpp: tuple[str, ...] = ()  # [flow] cpp_paths: C++ flow for functions under these (0.7)
    builtins: tuple[str, ...] = ()  # [findings] builtins: names the host provides (ruff F821)

    # ---- paths --------------------------------------------------------------------------
    @property
    def build(self) -> Path | None:
        return self.root / self.cpp.build if self.cpp else None

    @property
    def compiler(self) -> Path | None:
        if not self.cpp or not self.cpp.compiler:
            return None
        c = Path(self.cpp.compiler).expanduser()
        return c if c.is_absolute() else self.root / c

    def rel(self, path: str) -> str:
        """Path relative to the checkout, normalised (``build/.../../src/x.h`` -> ``src/x.h``)."""
        path = os.path.normpath(path)
        root = str(self.root) + "/"
        return path[len(root) :] if path.startswith(root) else path

    def is_project_file(self, path: str) -> bool:
        """The project's own code: its source dirs and generated files in the build dir,
        minus vendored code (``exclude``)."""
        if self.cpp is None:
            return False
        path = os.path.normpath(path)
        dirs = [str(self.root / d) + "/" for d in self.cpp.project_dirs]
        dirs.append(str(self.build) + "/")
        if not any(path.startswith(d) for d in dirs):
            return False
        return not any(x in path[len(str(self.root)) :] for x in self.cpp.exclude)

    def is_generated(self, rel: str) -> bool:
        """Generated source, by path relative to the checkout: anything under ``build/`` or the
        C++ build dir, plus the profile's ``[cpp] generated`` prefixes (LinuxCNC's
        ``src/objects/``, where halcompile writes C from the ``.comp`` files)."""
        if rel.startswith("build/"):
            return True
        if self.cpp is None:
            return False
        return rel.startswith((self.cpp.build + "/", *self.cpp.generated))

    def skip_tu(self, path: str) -> bool:
        if self.cpp is None:
            return True
        name = path.rsplit("/", 1)[-1]
        return any(x in path for x in self.cpp.skip_tu) or name.startswith(self.cpp.skip_tu_names)

    # ---- modules ------------------------------------------------------------------------
    def module_of(self, rel: str) -> str:
        if self.module_rule == "freecad":
            from codegraph_schema import module_of

            return module_of(rel)
        if self.module_rule.startswith("depth:"):
            depth = int(self.module_rule.split(":", 1)[1])
            parts = rel.split("/")
            if self.cpp and rel.startswith(self.cpp.build + "/"):
                return "build"  # generated files (parsers, uic headers, moc)
            dirs = parts[:-1][:depth]
            return "/".join(dirs) if dirs else "."
        raise ValueError(f"{self.name}: unknown module_rule {self.module_rule!r}")


def _tuple(v) -> tuple[str, ...]:
    return tuple(v or ())


def from_dict(d: dict, root: str | Path | None = None) -> Project:
    cpp = d.get("cpp")
    py, git = d.get("python", {}), d.get("git", {})
    return Project(
        name=d["name"],
        root=Path(root or d["root"]).expanduser(),
        module_rule=d.get("module_rule", "depth:2"),
        cpp=CppProfile(
            build=cpp.get("build", "build/release"),
            compiler=cpp.get("compiler", ""),
            project_dirs=_tuple(cpp.get("project_dirs")),
            exclude=_tuple(cpp.get("exclude")),
            skip_tu=_tuple(cpp.get("skip_tu")),
            skip_tu_names=_tuple(cpp.get("skip_tu_names")),
            generated=_tuple(cpp.get("generated")),
        )
        if cpp
        else None,
        python_paths=_tuple(py.get("paths")),
        python_exclude=_tuple(py.get("exclude")),
        python_strip_prefix=py.get("strip_prefix", ""),
        git_paths=_tuple(git.get("paths")),
        git_suffixes=_tuple(git.get("suffixes")),
        sync=dict(d.get("sync", {})),
        build_command=d.get("build", {}).get("command", ""),
        flow_load=bool(d.get("flow", {}).get("load", False)),
        flow_cpp=_tuple(d.get("flow", {}).get("cpp_paths")),
        builtins=_tuple(d.get("findings", {}).get("builtins")),
    )


def names() -> list[str]:
    return sorted(
        p.name.removesuffix(".toml")
        for p in resources.files("codegraph_schema").joinpath("projects").iterdir()
        if p.name.endswith(".toml")
    )


def config_path() -> Path:
    """The user config file (shared with codegraph_store.settings): $CODEGRAPH_CONFIG or
    ~/.config/codegraph/config.toml."""
    return Path(os.environ.get("CODEGRAPH_CONFIG", "~/.config/codegraph/config.toml")).expanduser()


def root_env(name: str) -> str:
    """Environment variable that overrides a project's checkout: CODEGRAPH_<NAME>_ROOT."""
    return "CODEGRAPH_" + re.sub(r"[^A-Za-z0-9]", "_", name).upper() + "_ROOT"


def configured_root(name: str) -> str | None:
    """This machine's checkout of ``name``, if set: $CODEGRAPH_<NAME>_ROOT, else
    ``[projects.<name>] root`` in the user config file. None = the profile's default."""
    if os.environ.get(root_env(name)):
        return os.environ[root_env(name)]
    p = config_path()
    if p.exists():
        with p.open("rb") as f:
            return (tomllib.load(f).get("projects", {}).get(name) or {}).get("root")
    return None


def load_project(name: str, root: str | Path | None = None) -> Project:
    """A profile by name (``freecad``, ``openscad``, ``nodegraphqt``). Checkout: ``root`` if given
    (e.g. a worktree), else this machine's setting (``configured_root``), else the profile's
    ``root``."""
    f = resources.files("codegraph_schema").joinpath("projects", f"{name}.toml")
    if not f.is_file():
        raise KeyError(f"no project profile {name!r} (known: {', '.join(names())})")
    return from_dict(tomllib.loads(f.read_text()), root or configured_root(name))


FIELDS = {
    "root": lambda p: str(p.root),
    "build": lambda p: p.build_command,
    "sync.policy": lambda p: p.sync.get("policy", ""),
    "sync.branch": lambda p: p.sync.get("branch", ""),
    "sync.ref": lambda p: p.sync.get("ref", ""),
    "cpp": lambda p: "yes" if p.cpp else "",
    "python": lambda p: "yes" if p.python_paths else "",
    "flow": lambda p: "yes" if p.flow_load else "",
    "flow.cpp_paths": lambda p: " ".join(p.flow_cpp),
}


def main(argv: list[str] | None = None) -> int:
    """``cg-project list`` | ``cg-project NAME FIELD``: profile values for shell scripts
    (scripts/nightly.sh). Fields: root, build, sync.policy, sync.branch, sync.ref, cpp, python."""
    import sys

    args = sys.argv[1:] if argv is None else argv
    if args == ["list"]:
        print("\n".join(names()))
        return 0
    if len(args) != 2 or args[1] not in FIELDS:
        print(main.__doc__, file=sys.stderr)
        return 2
    print(FIELDS[args[1]](load_project(args[0])))
    return 0
