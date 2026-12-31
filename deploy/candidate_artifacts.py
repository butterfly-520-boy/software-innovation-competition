"""Integrity and provenance rules for the local rc.2 candidate workflow.

No signing keys, account credentials, network requests, publishing or Git mutations.
An integrity manifest is not an externally authenticated release signature.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.0.0-rc.2"
CODE = 53
PACKAGE = "com.example.digitalselection"
NATIVE = "android/app/src/main/cpp/vendor/llama.cpp"
ROLES = {"arm64": "arm64-v8a", "qa-x86_64": "x86_64"}
SHA1 = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
DENIED_COMPONENTS = {".git", ".idea", ".gradle", ".cxx", "build", "build-qa-emulator",
                     "output", "tmp", "var", "__pycache__", "node_modules"}
DENIED_NAMES = {".env", "agent.env", "jd-oauth.env", "local.properties", "gradle.properties.local"}
DENIED_EXTENSIONS = {".pem", ".key", ".pfx", ".jks", ".keystore", ".db", ".sqlite", ".sqlite3",
                     ".apk", ".gguf", ".bin", ".mp3", ".ogg", ".mp4", ".wav", ".mid", ".midi"}
TEXT_EXTENSIONS = {".py", ".kt", ".kts", ".xml", ".json", ".yaml", ".yml", ".md", ".txt", ".toml",
                   ".properties", ".example", ".html", ".ini", ".sql", ".ps1", ".gradle", ".bat", ".cpp", ".log"}
PRIVATE_PATTERNS = {
    "private key": re.compile(r"-----BEGIN (?:ENCRYPTED |RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "literal provider token": re.compile(r"(?i)\b(?:sk-(?:proj-|live-)?[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16}|gh[pousr]_[A-Za-z0-9]{20,})\b"),
    "personal home path": re.compile(r'(?i)(?:[a-z]:[\\/]+users[\\/]+|/home/|/Users/)[\w .-]{2,}(?=[\\/\s"\'<>]|$)'),
    "private email domain": re.compile(r"(?i)\b[A-Z0-9._%+-]+@(?:gmail|outlook|qq|163|126|hotmail)\.com\b"),
    "personal student identity": re.compile(r"(?:学号|学生证号)\s*[:：]\s*[0-9]{6,}"),
}


def require(condition: Any, message: str) -> None:
    if not condition:
        raise ValueError(message)


def git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.PIPE)


def sha(path: Path) -> str:
    with path.open("rb") as value:
        return hashlib.file_digest(value, "sha256").hexdigest()


def json_read(path: Path) -> dict:
    def unique(items):
        result = {}
        for key, value in items:
            require(key not in result, "duplicate JSON key")
            result[key] = value
        return result
    require(path.stat().st_size <= 20_000_000, f"JSON exceeds limit: {path.name}")
    value = json.loads(path.read_text("utf8"), object_pairs_hook=unique)
    require(isinstance(value, dict), f"JSON object required: {path.name}")
    return value


def json_write(path: Path, data: dict) -> None:
    with path.open("x", encoding="utf8", newline="\n") as target:
        json.dump(data, target, ensure_ascii=False, indent=2, allow_nan=False)
        target.write("\n")


def safe_name(name: str) -> str:
    require(isinstance(name, str) and 0 < len(name) <= 400 and not CONTROL.search(name), "invalid artifact name")
    require("\\" not in name and ":" not in name and not name.startswith("/") and not name.endswith("/"),
            "artifact must be a relative POSIX file path")
    require(all(x not in ("", ".", "..") for x in name.split("/")), "unsafe artifact path")
    return name


def file_record(root: Path, name: str, kind: str) -> dict:
    safe_name(name)
    require(root.joinpath(name).is_file() and not root.joinpath(name).is_symlink(), f"missing file: {name}")
    path = root / name
    return {"path": name, "kind": kind, "bytes": path.stat().st_size, "sha256": sha(path)}


def check_file(root: Path, row: dict) -> Path:
    require(set(row) == {"path", "kind", "bytes", "sha256"}, "unknown file receipt fields")
    name = safe_name(row["path"])
    require(isinstance(row["kind"], str) and type(row["bytes"]) is int and row["bytes"] > 0 and
            isinstance(row["sha256"], str) and SHA256.fullmatch(row["sha256"]), f"bad file receipt: {name}")
    path = root / name
    require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root.resolve()),
            f"absent or unsafe artifact: {name}")
    require(path.stat().st_size == row["bytes"] and sha(path) == row["sha256"], f"file integrity mismatch: {name}")
    return path


def source_state(root: Path = ROOT, expected: str | None = None) -> dict:
    commit = git(root, "rev-parse", "HEAD").decode().strip()
    tree = git(root, "rev-parse", "HEAD^{tree}").decode().strip()
    require(SHA1.fullmatch(commit) and SHA1.fullmatch(tree) and (expected is None or commit == expected),
            "candidate source SHA mismatch")
    require(not git(root, "status", "--porcelain", "--untracked-files=no").strip(),
            "tracked source changes exist; commit or reconcile first")
    require(not git(root, "ls-files", "--others", "--exclude-standard", "--", "android/app/src",
        "android/gradle", "api-contract/dynamic_backend", "deploy").strip(),
        "untracked build inputs exist")
    require(not git(root, "ls-files", "--others", "--ignored", "--exclude-standard", "--",
        "android/app/src/main/assets","android/app/src/main/res","android/app/src/main/java").strip(),
        "ignored packaged app assets exist")
    native = git(root, "rev-parse", f"HEAD:{NATIVE}").decode().strip()
    require(SHA1.fullmatch(native) and git(root, "-C", NATIVE, "rev-parse", "HEAD").decode().strip() == native and
            not git(root, "-C", NATIVE, "status", "--porcelain", "--untracked-files=normal").strip(),
            "native dependency is not the clean pinned commit")
    return {"source_commit": commit, "source_tree": tree, "native_commit": native}


def private_scan(name: str, data: bytes) -> None:
    if PurePosixPath(name).suffix.lower() not in TEXT_EXTENSIONS or len(data) > 10_000_000:
        return
    try:
        value = data.decode("utf8")
    except UnicodeDecodeError:
        raise ValueError(f"unreadable candidate text: {name}") from None
    for kind, pattern in PRIVATE_PATTERNS.items():
        require(not pattern.search(value), f"private material ({kind}) in {name}; no value printed")


def source_name(name: str) -> str:
    safe_name(name)
    path = PurePosixPath(name)
    require(not any(part.lower() in DENIED_COMPONENTS for part in path.parts[:-1]), f"runtime directory in source: {name}")
    require(path.name.lower() not in DENIED_NAMES and path.suffix.lower() not in DENIED_EXTENSIONS,
            f"private/runtime artifact in source: {name}")
    return name


def source_scopes(root: Path, commit: str) -> list[str]:
    docs = git(root, "ls-tree", "-r", "-z", "--name-only", commit, "--", "项目工程文档").decode("utf8").split("\0")
    current = [n for n in docs if n and re.fullmatch(r"(?:39|4[4-9]|5[0-2])-.+\.md", PurePosixPath(n).name)]
    return ["README.md", ".gitignore", ".gitmodules", "android", "api-contract", "deploy", *sorted(current)]


def source_index(root: Path, commit: str, scopes: list[str]) -> list[dict]:
    output = git(root, "ls-tree", "-r", "-z", commit, "--", *scopes).decode("utf8").split("\0")
    index = []
    for row in output:
        if not row:
            continue
        fields, name = row.split("\t", 1)
        mode, kind, oid = fields.split(" ")
        if kind == "commit":
            require(name == NATIVE, f"unapproved native pointer: {name}")
            continue
        source_name(name)
        require(kind == "blob" and mode in {"100644", "100755"} and SHA1.fullmatch(oid),
                f"unexpected source entry: {name}")
        index.append({"path": name, "blob": oid, "mode": mode})
    require(bool(index), "empty source index")
    return sorted(index, key=lambda item: item["path"])


def write_source_zip(path: Path, index: list[dict], root: Path) -> None:
    """Write raw frozen Git blobs, never checkout/export-converted line endings.

    git archive observes local autocrlf/export settings on Windows. Reading the
    object database directly makes the ZIP byte representation deterministic.
    """
    ordered = sorted(index, key=lambda item: item["path"])
    require(ordered == index and len({item["path"] for item in ordered}) == len(ordered), "invalid sorted source index")
    objects = []
    for item in ordered:
        source_name(item["path"])
        oid=item["blob"]
        require(item["mode"] in {"100644","100755"} and SHA1.fullmatch(oid),"invalid source object")
        objects.append(oid)
    data=subprocess.check_output(["git","cat-file","--batch"],cwd=root,stderr=subprocess.PIPE,
                                 input=("".join(oid+"\n" for oid in objects)).encode("ascii"))
    stream=io.BytesIO(data)
    with zipfile.ZipFile(path,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
        for record in ordered:
            name=record["path"];oid=record["blob"]
            header=stream.readline().split()
            require(len(header)==3 and header[0].decode("ascii")==oid and header[1]==b"blob" and header[2].isdigit(),
                    f"invalid Git blob receipt: {name}")
            size=int(header[2]);require(0<=size<=30_000_000,f"oversized Git blob: {name}")
            raw=stream.read(size)
            require(len(raw)==size and stream.read(1)==b"\n" and
                    hashlib.sha1(f"blob {size}\0".encode()+raw).hexdigest()==oid,
                    f"truncated or changed Git blob: {name}")
            private_scan(name,raw)
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.create_system=3
            info.external_attr=int(record["mode"],8)<<16
            archive.writestr(info,raw,compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
        require(stream.read(1)==b"","unexpected extra Git object bytes")


def check_source_archive(path: Path, index: list[dict], root: Path | None = None, commit: str | None = None) -> None:
    expected = {}
    for row in index:
        require(set(row) == {"path", "blob", "mode"}, "invalid source index fields")
        name = source_name(row["path"])
        require(name not in expected and SHA1.fullmatch(row["blob"]) and row["mode"] in {"100644","100755"},
                f"invalid/duplicate source entry: {name}")
        expected[name] = (row["blob"], int(row["mode"],8))
    if root is not None:
        require(commit and source_index(root, commit, source_scopes(root, commit)) == index,
                "source receipt is not the trusted committed tree")
    with zipfile.ZipFile(path) as archive:
        names = set()
        for row in archive.infolist():
            name = row.filename.rstrip("/")
            source_name(name)
            require(not stat.S_ISLNK(row.external_attr >> 16), f"symbolic link in ZIP: {name}")
            require(not row.is_dir() and name not in names and name in expected,f"unexpected/duplicate source entry: {name}")
            require(row.create_system==3 and (row.external_attr>>16)==expected[name][1],f"source mode mismatch: {name}")
            require(0 <= row.file_size <= 30_000_000, f"oversized source entry: {name}")
            raw = archive.read(row)
            blob = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()
            require(blob == expected[name][0], f"source blob mismatch: {name}")
            private_scan(name, raw)
            names.add(name)
        require(names == set(expected) and archive.testzip() is None, "missing or corrupt committed source files")


def junit_totals(paths: list[Path]) -> dict:
    require(paths, "no JUnit files")
    totals = dict(tests=0, errors=0, failures=0, skipped=0)
    suites = []
    for path in paths:
        raw = path.read_bytes()
        require(len(raw) <= 25_000_000 and b"<!DOCTYPE" not in raw and b"<!ENTITY" not in raw,
                f"unsafe JUnit XML: {path.name}")
        root = ET.fromstring(raw)
        suites.extend(s for s in root.iter("testsuite") if not s.findall("testsuite"))
    require(suites, "no JUnit suites")
    for suite in suites:
        cases = suite.findall("testcase")
        actual = dict(tests=len(cases), errors=sum(c.find("error") is not None for c in cases),
                      failures=sum(c.find("failure") is not None for c in cases),
                      skipped=sum(c.find("skipped") is not None for c in cases))
        stated = {k: int(suite.get(k, "0")) for k in totals}
        require(actual == stated, "JUnit count does not match actual cases")
        for k in totals:
            totals[k] += stated[k]
    require(totals["tests"] > 0 and not any(totals[k] for k in ("errors", "failures", "skipped")),
            "JUnit run incomplete or failing")
    return totals


def apk_tools(sdk: Path, jdk: Path) -> tuple[Path, Path, Path]:
    executable = "aapt.exe" if os.name == "nt" else "aapt"
    candidates = sorted((sdk / "build-tools").glob("*"),
        key=lambda p: tuple(int(x) for x in re.findall(r"\d+", p.name)), reverse=True)
    tool = next((p for p in candidates if (p/executable).is_file() and (p/"lib/apksigner.jar").is_file()), None)
    java = jdk / "bin" / ("java.exe" if os.name == "nt" else "java")
    require(tool is not None and java.is_file(), "aapt/apksigner/JDK unavailable")
    return tool/executable, tool/"lib/apksigner.jar", java


def run_text(*cmd: Path | str, cwd: Path | None = None) -> str:
    return subprocess.check_output([str(v) for v in cmd], cwd=cwd, stderr=subprocess.STDOUT).decode("utf8", "replace")


def manifest_meta(xml_tree: str, key: str) -> str:
    for group in re.split(r"(?m)^\s*E: meta-data\b", xml_tree)[1:]:
        block = re.split(r"(?m)^\s*E: ", group, maxsplit=1)[0]
        if re.search(r'android:name\([^)]*\)="'+re.escape(key)+r'"', block):
            match = re.search(r'android:value\([^)]*\)="([^"]+)"', block)
            require(match, f"non-string manifest metadata: {key}")
            return match[1]
    raise ValueError(f"missing APK manifest metadata: {key}")


def inspect_apk(path: Path, sdk: Path, jdk: Path, role: str, commit: str, instrumentation: bool = False) -> dict:
    require(role in ROLES and SHA1.fullmatch(commit), "invalid APK expectation")
    aapt, signer, java = apk_tools(sdk,jdk)
    # Windows aapt uses a narrow argument parser; a Unicode checkout path can
    # fail even when the APK exists. Use the verified directory and ASCII filename.
    require(path.name.isascii() and path.is_file(), "candidate APK requires an existing ASCII filename")
    badging = run_text(aapt,"dump","badging",path.name,cwd=path.parent)
    header = next((s for s in badging.splitlines() if s.startswith("package: ")), "")
    package = re.search(r"\bname='([^']+)'", header)
    require(package and package[1] == PACKAGE + (".test" if instrumentation else ""), "APK package mismatch")
    verified = run_text(java,"-jar",signer,"verify","--verbose","--print-certs",path.name,cwd=path.parent)
    require("Verified using v2 scheme (APK Signature Scheme v2): true" in verified, "APK lacks verified v2 signature")
    digest = re.findall(r"(?im)^Signer #\d+ certificate SHA-256 digest:\s*([a-f0-9]{64})\s*$", verified)
    require(len(digest) == 1, "unexpected APK signing certificate count")
    info = {"package": package[1], "sha256": sha(path), "v2_signature": True, "certificate_sha256": digest[0].lower()}
    if instrumentation:
        tree = run_text(aapt,"dump","xmltree",path.name,"AndroidManifest.xml",cwd=path.parent)
        targets = re.findall(r'android:targetPackage\([^)]*\)="([^"]+)"',tree)
        require(targets == [PACKAGE] and re.search(r'android:name\([^)]*\)="androidx\.test\.runner\.AndroidJUnitRunner"',tree)
                and "application-debuggable" in badging, "instrumentation target or runner mismatch")
        return {**info,"target_package":PACKAGE,"runner":"androidx.test.runner.AndroidJUnitRunner"}
    require(f"versionName='{VERSION}'" in header and f"versionCode='{CODE}'" in header, "APK version mismatch")
    require("application-debuggable" in badging, "candidate APK must be debug build")
    tree = run_text(aapt,"dump","xmltree",path.name,"AndroidManifest.xml",cwd=path.parent)
    require(manifest_meta(tree,PACKAGE+".SOURCE_COMMIT") == commit and manifest_meta(tree,PACKAGE+".BUILD_ROLE") == role,
            "APK source commit or build role mismatch")
    with zipfile.ZipFile(path) as archive:
        libs = [n for n in archive.namelist() if n.startswith("lib/") and n.endswith(".so")]
        abi = {n.split("/")[1] for n in libs}
        require(abi == {ROLES[role]} and f"lib/{ROLES[role]}/libphone_ai.so" in libs,
                "wrong or missing native ABI in candidate APK")
    return {**info,"version":VERSION,"version_code":CODE,"build_role":role,"abi":ROLES[role],
            "embedded_source_commit":commit,"debug_only":True}
