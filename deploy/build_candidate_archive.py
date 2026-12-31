"""Package only allow-listed, committed sources. Never sign, tag or publish a release."""
from pathlib import Path, PurePosixPath
import argparse, hashlib, io, json, subprocess, zipfile, xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1]
def git(*args):return subprocess.check_output(["git",*args],cwd=ROOT)
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def build(out):
    manifest=out/"candidate-manifest.json"
    if manifest.exists():raise SystemExit("Manifest already exists; choose a fresh directory")
    source=git("rev-parse","HEAD").decode().strip()
    docs=git("ls-tree","-r","-z","--name-only",source,"--","项目工程文档").decode("utf8").split(chr(0))
    scopes=["android","api-contract","deploy",".gitmodules","README.md",*sorted(n for n in docs if n and PurePosixPath(n).name[:3] in {"39-","44-","45-","46-","47-","48-"})]
    if git("status","--porcelain","--untracked-files=no","--",*scopes).strip():raise RuntimeError("Commit or reconcile source changes before archiving")
    metadata=json.loads((out/"android-acceptance.json").read_text(encoding="utf8"))
    runtime=json.loads((out/"runtime/report.json").read_text(encoding="utf8"))
    ablation=json.loads((out/"quote-ablation.json").read_text(encoding="utf8"))["summary"]
    if metadata["expected"] != "1.0.0-rc.1":raise RuntimeError("Historical rc.1 tool only; use build_frozen_candidate.py for bound rc.2 and later")
    if metadata["expected"]!=runtime["live_openapi"]["version"]:raise RuntimeError("Candidate version mismatch")
    for apk in metadata["files"]:
        if sha(out/apk["file"])!=apk["sha256"]:raise RuntimeError("APK hash mismatch")
    suites=ET.parse(out/"backend-final.xml").findall("testsuite")
    totals={k:sum(int(r.get(k,0)) for r in suites) for k in ("tests","errors","failures","skipped")}
    if not totals["tests"] or any(totals[k] for k in ("failures","errors","skipped")):raise RuntimeError("Backend tests incomplete")
    if ablation["checked_matches"]!=ablation["total"] or not all(runtime["readiness"].values()):raise RuntimeError("Verification gates not met")
    ptr=git("rev-parse",source+":android/app/src/main/cpp/vendor/llama.cpp").decode().strip()
    local=git("-C","android/app/src/main/cpp/vendor/llama.cpp","rev-parse","HEAD").decode().strip()
    if ptr!=local or git("-C","android/app/src/main/cpp/vendor/llama.cpp","status","--porcelain","--untracked-files=no").strip():raise RuntimeError("Native dependency does not match the recorded version")
    name="DigitalSelection-"+metadata["expected"]+"-source.zip"; archive=out/name
    if archive.exists(): raise FileExistsError(name)
    data=git("archive","--format=zip",source,"--",*scopes)
    with zipfile.ZipFile(io.BytesIO(data)) as original:
        names=original.namelist()
        if original.testzip() is not None:raise RuntimeError("Corrupt source archive")
        for f in names:
            pos=PurePosixPath(f)
            if pos.is_absolute() or ".." in pos.parts or any(t in pos.parts for t in (".git",".idea","build","output","tmp","var","__pycache__")):raise RuntimeError("Unexpected local directory in archive")
            if pos.name in (".env","agent.env","jd-oauth.env","local.properties") or pos.suffix.lower() in {".pem",".jks",".keystore",".db",".sqlite3",".apk",".gguf",".mp3",".ogg",".mp4",".wav",".mid"}:raise RuntimeError("Private or runtime artifact in source archive")
    with archive.open("xb") as f:f.write(data)
    artifact_names=[name,*(f["file"] for f in metadata["files"]),"android-acceptance.json","backend-final.xml","runtime/report.json","quote-ablation.json"]
    result=dict(source_commit=source,android_native_dep=dict(path="android/app/src/main/cpp/vendor/llama.cpp",commit=ptr,source_is_separate=True),
        source_count=sum(not f.endswith("/") for f in names),backend=totals,android=metadata["android_unit"],debug_only=True,
        distribution="LOCAL_CANDIDATE_NOT_RELEASED",hard_gates={"candidate_device_journey":False,"candidate_original_screenshots":False,"final_materials_synchronized":False},
        files=[dict(name=n,bytes=(out/n).stat().st_size,sha256=sha(out/n)) for n in artifact_names])
    with manifest.open("x",encoding="utf8") as f:json.dump(result,f,ensure_ascii=False,indent=2)
    print(f"Candidate source {source}, {result['source_count']} files. No public release.")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("out",type=Path);build(p.parse_args().out.resolve())
