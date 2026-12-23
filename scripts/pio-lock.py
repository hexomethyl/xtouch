#!/usr/bin/env python3
"""Pins xtouch's PlatformIO registry packages by version and sha256 in platformio-lock.json.

    python3 scripts/pio-lock.py install [-e ENV]   install the locked packages, checking each archive's sha256
    python3 scripts/pio-lock.py verify [-e ENV]    fail unless every installed package is locked or pinned
    python3 scripts/pio-lock.py update             regenerate the lock from a clean-room run of the CI steps
    python3 scripts/pio-lock.py outdated           markdown report of newer releases of the pinned dependencies

Run install before `pio pkg install`: PlatformIO executes platform.py and package postinstall scripts, so the
packages must be verified before PlatformIO first loads them. Installed packages are then found by `pio pkg install`,
which downloads nothing. Git lib_deps are pinned by full commit SHA in platformio.ini instead.

tool-esptoolpy's postinstall script pip-installs esptool's Python dependencies by version range into _contrib/.
install skips that script and installs the locked versions with pip --require-hashes instead.

outdated reports newer releases of the direct dependencies in platformio.ini and of the locked Python packages. It uses
only the standard library; its exit status is 0 when everything is up to date and 10 when updates exist.
The other commands need PlatformIO; without it on this interpreter they re-run under PlatformIO's own Python.
"""

import argparse
import configparser
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK_FILE = os.path.join(ROOT, "platformio-lock.json")
REGISTRY_API = "https://api.registry.platformio.org/v3/packages"
PYPI_API = "https://pypi.org/pypi"
TYPE_ORDER = ("platform", "tool", "library")
# Libraries that `test_framework` adds (platformio/test/runners/*.py EXTRA_LIB_DEPS)
TEST_FRAMEWORKS = {"unity": "throwtheswitch/Unity", "googletest": "google/googletest", "doctest": "doctest/doctest"}
GIT_URI = re.compile(r"git\+https://[^#\s]+#([0-9a-f]{40})")
REGISTRY_PIN = re.compile(r"([\w.-]+)/([\w.-]+)@(\d[\w.+-]*)")
EXIT_UPDATES = 10


def fail(message):
    sys.exit(f"pio-lock: {message}")


def fetch_json(url):
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "xtouch-pio-lock"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except OSError as exc:
        fail(f"GET {url}: {exc}")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_lock():
    if not os.path.isfile(LOCK_FILE):
        fail("platformio-lock.json is missing; run `python3 scripts/pio-lock.py update`")
    with open(LOCK_FILE) as f:
        return json.load(f)


def ensure_platformio():
    """Re-runs this script under PlatformIO's interpreter when platformio is not importable here."""
    try:
        import platformio  # noqa: F401 pylint: disable=import-outside-toplevel,unused-import
        return
    except ImportError:
        pass
    if os.environ.get("PIO_LOCK_REEXEC"):
        fail("PlatformIO's interpreter cannot import platformio")
    pio = shutil.which("pio") or shutil.which("platformio")
    if not pio:
        fail("PlatformIO (pio) is not on PATH")
    info = subprocess.run([pio, "system", "info", "--json-output"], stdout=subprocess.PIPE, check=True)
    python = json.loads(info.stdout)["python_exe"]["value"]
    os.environ["PIO_LOCK_REEXEC"] = "1"
    os.execv(python, [python, os.path.abspath(__file__)] + sys.argv[1:])


def check_platformio_version(lock):
    import platformio  # pylint: disable=import-outside-toplevel

    if platformio.__version__ != lock["platformio"]:
        fail(f"the lock was made with PlatformIO {lock['platformio']}, this is {platformio.__version__}; "
             "run `python3 scripts/pio-lock.py update`")


def project_config():
    from platformio.project.config import ProjectConfig  # pylint: disable=import-outside-toplevel

    os.chdir(ROOT)
    return ProjectConfig.get_instance()


def package_dirs(config, env):
    """Where PlatformIO keeps each package type; libraries are per project environment."""
    return {
        "platform": config.get("platformio", "platforms_dir"),
        "tool": config.get("platformio", "packages_dir"),
        "library": os.path.join(config.get("platformio", "libdeps_dir"), env or ""),
    }


def installed(directory):
    """Yields (path, metadata) for each package in a PlatformIO package directory; metadata is None without .piopm."""
    from platformio.package.meta import PackageItem  # pylint: disable=import-outside-toplevel

    if not os.path.isdir(directory):
        return
    for name in sorted(os.listdir(directory)):
        path = os.path.join(directory, name)
        if os.path.isdir(path):
            yield path, PackageItem(path).metadata


def registry_key(metadata):
    spec = metadata.spec
    return (str(metadata.type), (spec.owner or "").lower(), spec.name.lower(), str(metadata.version))


def entry_key(entry):
    return (entry["type"], entry["owner"].lower(), entry["name"].lower(), entry["version"])


def entry_label(entry):
    return f"{entry['type']} {entry['owner']}/{entry['name']}@{entry['version']}"


def selected_envs(config, names):
    envs = config.envs()
    for name in names or ():
        if name not in envs:
            fail(f"platformio.ini has no [env:{name}]")
    return set(names or envs)


def entry_targets(entry, envs):
    """The selected environments a locked library belongs to, or [None] for a shared platform or tool it needs."""
    wanted = sorted(envs & set(entry["envs"]))
    if entry["type"] == "library":
        return wanted
    return [None] if wanted else []


def contrib_versions(package_path):
    """{name: version} of the Python distributions in a tool's _contrib directory."""
    result = {}
    contrib = os.path.join(package_path, "_contrib")
    if not os.path.isdir(contrib):
        return result
    for name in os.listdir(contrib):
        metadata = os.path.join(contrib, name, "METADATA")
        if not name.endswith(".dist-info") or not os.path.isfile(metadata):
            continue
        fields = {}
        with open(metadata, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    break
                key, _, value = line.partition(":")
                fields.setdefault(key, value.strip())
        result[re.sub(r"[-_.]+", "-", fields["Name"]).lower()] = fields["Version"]
    return result


def has_postinstall(manager, path):
    from platformio.package.exception import MissingPackageManifestError  # pylint: disable=import-outside-toplevel

    try:
        scripts = manager.load_manifest(path).get("scripts")
    except MissingPackageManifestError:
        return False
    return isinstance(scripts, dict) and bool(scripts.get("postinstall"))


def pick_file(entry):
    """The archive PlatformIO would pick for this host: an exact system match, else a "*" file."""
    from platformio import util  # pylint: disable=import-outside-toplevel

    systype = util.get_systype()
    files = entry["files"]
    for item in files:
        if systype in util.items_to_list(item["system"]):
            return item
    for item in files:
        if "*" in util.items_to_list(item["system"]):
            return item
    fail(f"{entry_label(entry)} has no archive for {systype}")
    return None


def pip_install_locked(entry, package_path):
    with tempfile.TemporaryDirectory(prefix="pio-lock-") as tmp:
        requirements = os.path.join(tmp, "requirements.txt")
        with open(requirements, "w") as f:
            for dist in entry["python"]:
                hashes = " ".join(f"--hash=sha256:{h}" for h in dist["sha256"])
                f.write(f"{dist['name']}=={dist['version']} {hashes}\n")
        result = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
                                 "--no-compile", "--no-deps", "--only-binary", ":all:", "--require-hashes",
                                 "--target", os.path.join(package_path, "_contrib"), "-r", requirements])
    return result.returncode == 0


def manager_for(kind, directory):
    # pylint: disable=import-outside-toplevel
    from platformio.package.manager.library import LibraryPackageManager
    from platformio.package.manager.platform import PlatformPackageManager
    from platformio.package.manager.tool import ToolPackageManager

    return {"platform": PlatformPackageManager, "tool": ToolPackageManager, "library": LibraryPackageManager}[kind](
        directory)


def install_entry(entry, directory):
    """Downloads, checks and unpacks one locked package with PlatformIO's own installer.

    install_from_uri only downloads, checks the sha256, unpacks, parses the manifest and writes .piopm with the
    registry spec. It never imports platform.py, never calls on_installed and never runs postinstall scripts: those
    happen in PackageManager._install() and PlatformPackageManager.install(), which this does not call.
    """
    from platformio.package.meta import PackageSpec  # pylint: disable=import-outside-toplevel

    manager = manager_for(entry["type"], directory)
    archive = pick_file(entry)
    # PlatformIO reuses a cached download without checking it again, so drop a cached file that does not match
    cached = manager.compute_download_path(archive["download_url"], archive["sha256"])
    if os.path.isfile(cached) and sha256_file(cached) != archive["sha256"]:
        os.remove(cached)
    spec = PackageSpec(owner=entry["owner"], id=entry["id"], name=entry["name"])
    manager.lock()
    try:
        package = manager.install_from_uri(archive["download_url"], spec, checksum=archive["sha256"])
    except Exception as exc:  # pylint: disable=broad-except
        fail(f"{entry_label(entry)}: {exc}")
    finally:
        manager.unlock()
        manager.memcache_reset()
    problem = None
    if registry_key(package.metadata) != entry_key(entry):
        problem = f"the archive installed {package.metadata.name}@{package.metadata.version}"
    elif entry.get("python"):
        if not pip_install_locked(entry, package.path):
            problem = "pip could not install its locked Python dependencies"
    elif has_postinstall(manager, package.path):
        problem = "it has a postinstall script and the lock has no \"python\" list to replace it"
    if problem:
        shutil.rmtree(package.path)
        fail(f"{entry_label(entry)}: {problem}; removed it")
    print(f"pio-lock: installed {entry_label(entry)} (sha256 {archive['sha256'][:12]}…)")


def install(args):
    lock = load_lock()
    check_platformio_version(lock)
    config = project_config()
    envs = selected_envs(config, args.environment)
    for entry in lock["packages"]:
        for env in entry_targets(entry, envs):
            directory = package_dirs(config, env)[entry["type"]]
            if any(m and not m.spec.external and registry_key(m) == entry_key(entry) for _, m in installed(directory)):
                print(f"pio-lock: {entry_label(entry)} is already installed")
                continue
            install_entry(entry, directory)


def check_lib_dep(env, raw, locked):
    """None when a lib_deps entry is a git URL pinned to a commit, a locked exact registry version or a built-in."""
    from platformio.package.meta import PackageSpec  # pylint: disable=import-outside-toplevel

    spec = PackageSpec(raw)
    if spec.external:
        if not GIT_URI.fullmatch(spec.uri):
            return f"[env:{env}] lib_deps {raw} is not a git URL pinned to a full commit SHA"
        return None
    if not spec.owner:
        return None  # a framework built-in such as FS; pio pkg install never fetches owner-less names
    match = REGISTRY_PIN.fullmatch(raw.strip())
    if not match:
        return f"[env:{env}] lib_deps {raw} is not pinned as owner/name@version"
    if ("library", match.group(1).lower(), match.group(2).lower(), match.group(3)) not in locked:
        return f"[env:{env}] lib_deps {raw} is not in platformio-lock.json; run `python3 scripts/pio-lock.py update`"
    return None


def git_head(path):
    result = subprocess.run(["git", "-C", path, "rev-parse", "HEAD"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def verify(args):
    lock = load_lock()
    check_platformio_version(lock)
    config = project_config()
    envs = selected_envs(config, args.environment)
    locked = {entry_key(entry): entry for entry in lock["packages"]}
    problems = []

    for env in sorted(config.envs()):
        platform = config.get(f"env:{env}", "platform", "")
        match = REGISTRY_PIN.fullmatch(platform)
        if not match or ("platform", match.group(1).lower(), match.group(2).lower(), match.group(3)) not in locked:
            problems.append(f"[env:{env}] platform {platform} is not a locked owner/name@version")
        for raw in config.get(f"env:{env}", "lib_deps", []):
            problem = check_lib_dep(env, raw, locked)
            if problem:
                problems.append(problem)

    seen = set()
    scans = [("platform", None), ("tool", None)] + [("library", env) for env in sorted(config.envs())]
    for kind, env in scans:
        directory = package_dirs(config, env)[kind]
        for path, metadata in installed(directory):
            where = os.path.relpath(path, ROOT) if env else path
            if metadata is None:
                problems.append(f"{where} has no PlatformIO metadata (.piopm)")
            elif str(metadata.type) != kind:
                problems.append(f"{where} is a {metadata.type} package in the {kind} directory")
            elif metadata.spec.external:
                commit = GIT_URI.fullmatch(metadata.spec.uri or "")
                if kind != "library" or not commit:
                    problems.append(f"{where} comes from {metadata.spec.uri}, not a git URL pinned to a full commit")
                elif git_head(path) != commit.group(1):
                    problems.append(f"{where} is not checked out at {commit.group(1)}")
            else:
                key = registry_key(metadata)
                entry = locked.get(key)
                if not entry or (env and env not in entry["envs"]) or entry["id"] != metadata.spec.id:
                    problems.append(f"{where} is {kind} {metadata.spec.owner}/{metadata.spec.name}@{metadata.version}, "
                                    "which platformio-lock.json does not list" + (f" for [env:{env}]" if env else ""))
                    continue
                seen.add((key, env))
                manager = manager_for(kind, directory)
                if entry.get("python"):
                    expected = {dist["name"]: dist["version"] for dist in entry["python"]}
                    if contrib_versions(path) != expected:
                        problems.append(f"{where}/_contrib does not hold exactly the locked Python packages")
                elif has_postinstall(manager, path):
                    problems.append(f"{where} has a postinstall script the lock does not replace")

    for entry in lock["packages"]:
        for env in entry_targets(entry, envs):
            if (entry_key(entry), env) not in seen:
                problems.append(f"{entry_label(entry)} is not installed" + (f" in .pio/libdeps/{env}" if env else ""))

    for problem in problems:
        print(f"pio-lock: {problem}", file=sys.stderr)
    if problems:
        sys.exit(1)
    print(f"pio-lock: installed packages match platformio-lock.json ({', '.join(sorted(envs))})")


def ci_flows():
    """The PlatformIO commands CI runs, one clean core directory per environment."""
    return {
        "esp32dev": [
            ["pkg", "install", "-e", "esp32dev"],
            ("copy", "resources/lv_conf.h", ".pio/libdeps/esp32dev/lv_conf.h"),
            ("copy", "resources/User_Setup.h", ".pio/libdeps/esp32dev/TFT_eSPI/User_Setup.h"),
            ["run", "-e", "esp32dev"],
        ],
        "native": [
            ["pkg", "install", "-e", "native"],
            ["test", "-e", "native"],
        ],
    }


def clean_room_run(env, steps, tmp):
    """Runs the CI steps for one environment in a fresh core dir and project copy; returns the installed packages."""
    core = os.path.join(tmp, f"core-{env}")
    workspace = os.path.join(tmp, f"project-{env}")
    ignore = shutil.ignore_patterns(".git", ".pio", ".venv", "dist")
    shutil.copytree(ROOT, workspace, symlinks=True, ignore=ignore)
    environ = {k: v for k, v in os.environ.items()
               if not k.startswith("PLATFORMIO_") and k not in ("XTOUCH_OTA_SIGNING_KEY", "XTOUCH_REFRESH_ERRORS")}
    environ.update(PLATFORMIO_CORE_DIR=core, PLATFORMIO_SETTING_ENABLE_TELEMETRY="No")
    for step in steps:
        if step[0] == "copy":
            shutil.copyfile(os.path.join(workspace, step[1]), os.path.join(workspace, step[2]))
            continue
        print(f"pio-lock: [{env}] pio {' '.join(step)}", file=sys.stderr)
        result = subprocess.run([sys.executable, "-m", "platformio"] + step, cwd=workspace, env=environ,
                                stdout=sys.stderr)
        if result.returncode != 0:
            fail(f"[{env}] pio {' '.join(step)} failed (exit code {result.returncode})")
    found = []
    dirs = [("platform", os.path.join(core, "platforms")), ("tool", os.path.join(core, "packages"))]
    libdeps = os.path.join(workspace, ".pio", "libdeps")
    dirs += [("library", os.path.join(libdeps, name)) for name in sorted(os.listdir(libdeps))]
    for kind, directory in dirs:
        lib_env = os.path.basename(directory) if kind == "library" else env
        for path, metadata in installed(directory):
            if metadata is None or metadata.spec.external:
                continue
            found.append((metadata, lib_env, contrib_versions(path) if kind == "tool" else {}))
    return found


def registry_files(metadata):
    spec = metadata.spec
    data = fetch_json(f"{REGISTRY_API}/{spec.owner}/{metadata.type}/{spec.name}")
    if data.get("id") != spec.id:
        fail(f"registry id of {spec.owner}/{spec.name} is {data.get('id')}, the installed package has {spec.id}")
    for version in data["versions"]:
        if version["name"] == str(metadata.version):
            files = [{"system": f["system"], "sha256": f["checksum"]["sha256"], "download_url": f["download_url"]}
                     for f in version["files"]]
            return sorted(files, key=lambda f: (json.dumps(f["system"]), f["download_url"]))
    fail(f"the registry has no {spec.owner}/{spec.name}@{metadata.version}")
    return None


def python_lock(contrib):
    """Every wheel's sha256 for each distribution, so pip --require-hashes works on any host."""
    result = []
    for name, version in sorted(contrib.items()):
        data = fetch_json(f"{PYPI_API}/{name}/{version}/json")
        hashes = sorted(u["digests"]["sha256"] for u in data["urls"] if u["packagetype"] == "bdist_wheel")
        if not hashes:
            fail(f"PyPI has no wheels for {name} {version}")
        result.append({"name": name, "version": version, "sha256": hashes})
    return result


def update(_args):
    import platformio  # pylint: disable=import-outside-toplevel

    tmp = tempfile.mkdtemp(prefix="pio-lock-update-")
    try:
        found = []
        for env, steps in ci_flows().items():
            found += clean_room_run(env, steps, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    entries = {}
    for metadata, env, contrib in found:
        key = registry_key(metadata)
        if key not in entries:
            entry = {"type": str(metadata.type), "owner": metadata.spec.owner, "name": metadata.spec.name,
                     "id": metadata.spec.id, "version": str(metadata.version), "envs": [],
                     "files": registry_files(metadata)}
            if contrib:
                entry["python"] = python_lock(contrib)
            entries[key] = entry
        if env not in entries[key]["envs"]:
            entries[key]["envs"] = sorted(entries[key]["envs"] + [env])
    packages = sorted(entries.values(), key=lambda e: (TYPE_ORDER.index(e["type"]),) + entry_key(e)[1:])
    lock = {"platformio": platformio.__version__, "packages": packages}
    with open(LOCK_FILE, "w") as f:
        json.dump(lock, f, indent=2)
        f.write("\n")
    print(f"pio-lock: wrote platformio-lock.json ({len(packages)} packages)")


# outdated: standard library only

def parse_version(text):
    match = re.fullmatch(r"[vV]?(\d+)\.(\d+)(?:\.(\d+))?", text)
    return tuple(int(part or 0) for part in match.groups()) if match else None


def format_version(version):
    return ".".join(map(str, version))


def git_tags(url):
    """{commit: version} and the versions of a repository's semver tags; annotated tags map to their commit."""
    result = subprocess.run(["git", "ls-remote", "--tags", url], stdout=subprocess.PIPE, text=True)
    if result.returncode != 0:
        fail(f"git ls-remote --tags {url} failed")
    commits = {}
    versions = set()
    for line in sorted(result.stdout.splitlines(), key=lambda ref_line: ref_line.endswith("^{}")):
        commit, ref = line.split("\t")
        version = parse_version(ref[len("refs/tags/"):].removesuffix("^{}"))
        if version:
            commits[commit] = version
            versions.add(version)
    return commits, versions


def pypi_versions(name):
    """Versions of a PyPI project that still have a file that is not yanked."""
    releases = fetch_json(f"{PYPI_API}/{name}/json")["releases"]
    return {v for v in (parse_version(release) for release, files in releases.items()
                        if any(not f.get("yanked") for f in files)) if v}


def pinned_dependencies():
    """(label, source, pinned version or None, pinned text, available versions) per direct dependency in
    platformio.ini and per locked Python package."""
    config = configparser.ConfigParser(interpolation=None, strict=False)
    config.read(os.path.join(ROOT, "platformio.ini"))
    with open(LOCK_FILE) as f:
        packages = json.load(f)["packages"]
    lock = {(e["type"], e["owner"].lower(), e["name"].lower()): e["version"] for e in packages}
    specs = []
    for section in config.sections():
        if not section.startswith("env:"):
            continue
        options = config[section]
        specs.append(("platform", options.get("platform", "")))
        for line in options.get("lib_deps", "").splitlines():
            if line.strip() and not line.strip().startswith(";"):
                specs.append(("library", line.strip()))
        framework = TEST_FRAMEWORKS.get(options.get("test_framework", ""))
        if framework:
            owner, name = framework.split("/")
            version = lock.get(("library", owner.lower(), name.lower()))
            if not version:
                fail(f"platformio-lock.json does not lock {framework}, which test_framework adds")
            specs.append(("library", f"{framework}@{version}"))
    rows = []
    for kind, spec in dict.fromkeys(specs):
        match = REGISTRY_PIN.fullmatch(spec)
        git = re.fullmatch(r"(?:git\+)?(https://[^#\s]+?)(?:\.git)?#([0-9a-f]{40})", spec)
        if match:
            owner, name, pinned = match.groups()
            data = fetch_json(f"{REGISTRY_API}/{owner}/{kind}/{name}")
            versions = {v for v in (parse_version(item["name"]) for item in data["versions"]) if v}
            rows.append((name, f"registry {owner}/{name}", parse_version(pinned), pinned, versions))
        elif git:
            url, commit = git.groups()
            commits, versions = git_tags(url + ".git")
            pinned = commits.get(commit)
            name = url.rstrip("/").split("/")[-1]
            source = "git " + "/".join(url.split("/")[-2:])
            rows.append((name, source, pinned, format_version(pinned) if pinned else commit[:12], versions))
    for entry in packages:
        for dist in entry.get("python", []):
            rows.append((dist["name"], f"PyPI via {entry['name']}", parse_version(dist["version"]), dist["version"],
                         pypi_versions(dist["name"])))
    return rows


def outdated(_args):
    rows = pinned_dependencies()
    updates = 0
    lines = ["| Dependency | Source | Pinned | Latest patch | Latest in major | Latest |", "|---|---|---|---|---|---|"]
    for name, source, pinned, pinned_text, versions in sorted(rows, key=lambda r: r[0].lower()):
        cells = []
        for scope in (2, 1, 0):
            candidates = [v for v in versions if pinned and v[:scope] == pinned[:scope]] if scope else list(versions)
            best = max(candidates) if candidates else None
            newer = best is not None and (pinned is None or best > pinned)
            updates += newer
            cells.append("-" if best is None else (f"**{format_version(best)}**" if newer else format_version(best)))
        lines.append(f"| {name} | {source} | {pinned_text} | {' | '.join(cells)} |")
    print("\n".join(lines))
    print()
    if updates:
        print("Bold versions are newer than the pin. To update, change the pin in platformio.ini (rows from PyPI need "
              "no change: `update` takes the newest versions tool-esptoolpy allows), run "
              "`python3 scripts/pio-lock.py update`, build, test and commit platformio.ini with platformio-lock.json.")
        sys.exit(EXIT_UPDATES)
    print("Every PlatformIO dependency is at its newest release.")


def main():
    parser = argparse.ArgumentParser(description="Lock and check xtouch's PlatformIO dependencies.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, run, help_text in (("install", install, "install the locked registry packages, checking sha256"),
                                 ("verify", verify, "fail unless all installed packages are locked or pinned")):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("-e", "--environment", action="append",
                             help="project environment (repeatable; default: all)")
        command.set_defaults(run=run)
    commands.add_parser("update", help="regenerate platformio-lock.json in a clean room").set_defaults(run=update)
    commands.add_parser("outdated", help="report newer releases (exit 10 when any)").set_defaults(run=outdated)
    args = parser.parse_args()
    if args.command != "outdated":
        ensure_platformio()
    args.run(args)


if __name__ == "__main__":
    main()
