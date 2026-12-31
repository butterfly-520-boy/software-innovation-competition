"""Assemble and independently verify a version-bound local candidate package."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from datetime import datetime, timezone
from collections import Counter

from candidate_artifacts import (
    ROOT, VERSION, CODE, NATIVE, ROLES, SHA1, SHA256, check_file, check_source_archive, file_record,
    git, inspect_apk, json_read, json_write, junit_totals, private_scan, require, safe_name, sha,
    source_index, source_scopes, source_state,
)


def log_receipt(path: Path, test_task: str = ":app:testDebugUnitTest") -> None:
    lines = path.read_text("utf8", errors="replace").splitlines()
    require(any("BUILD SUCCESSFUL" in x for x in lines), "Gradle log does not show success")
    require(any(x.strip() == "> Task " + test_task for x in lines), "Gradle log does not show fresh JVM execution")


def test_log_total(path: Path) -> int:
    text = path.read_text("utf8")
    require("FAILURES!!!" not in text and "INSTRUMENTATION_FAILED" not in text and
            re.search(r"(?m)^INSTRUMENTATION_STATUS_CODE:\s*-(?:1|2)\s*$",text) is None,
            "Android device receipt contains a failure")
    total = sum(int(n) for n in re.findall(r"OK \((\d+) tests?\)", text))
    require(total >= 7, "candidate emulator acceptance requires the full seven-or-more test journey")
    return total


def exactly(root: Path, rows: list[dict], exceptions: set[str] | None = None) -> dict[str, Path]:
    expected = {}
    for row in rows:
        path = check_file(root, row)
        require(row["path"] not in expected, "duplicate manifest entry")
        expected[row["path"]] = path
    actual = set()
    for path in root.rglob("*"):
        require(not path.is_symlink(), "unexpected symlink in artifact directory")
        if path.is_file():
            actual.add(path.relative_to(root).as_posix())
    require(actual == set(expected) | (exceptions or set()), "artifact directory has missing or undeclared files")
    return expected


def verify_build(path: Path, role: str, state: dict, sdk: Path, jdk: Path) -> tuple[dict, dict[str, Path]]:
    record = json_read(path/"android-build-record.json")
    require(record.get("schema_version")==2 and record.get("artifact_role")==role and record.get("version")==VERSION and
            record.get("source_tree_verified_before_and_after") is True and all(record.get(k)==v for k,v in state.items()),
            "Android build receipt does not match exact frozen tree")
    rows = record["files"]
    paths = exactly(path,rows,{"android-build-record.json"})
    kinds = Counter(row["kind"] for row in rows)
    require(set(kinds)=={"app_apk","instrumentation_apk","gradle_log","junit_xml"} and all(kinds[k]==1 for k in
            ("app_apk","instrumentation_apk","gradle_log")) and kinds["junit_xml"]>=1,"invalid build receipt inventory")
    def one(kind):
        return paths[next(row["path"] for row in rows if row["kind"]==kind)]
    app_path=one("app_apk");instrument=one("instrumentation_apk")
    require(record["app"] == inspect_apk(app_path,sdk,jdk,role,state["source_commit"]) and
            record["instrumentation_apk"] == inspect_apk(instrument,sdk,jdk,role,state["source_commit"],True),
            "APK metadata differs from build receipt")
    require(record["app"]["certificate_sha256"]==record["instrumentation_apk"]["certificate_sha256"],"different target/test signing certificates")
    require(junit_totals([paths[row["path"]] for row in rows if row["kind"]=="junit_xml"])==record["android_unit"],
            "JVM count differs from receipt")
    log_receipt(one("gradle_log"))
    require(record["init_script_sha256"]==sha(ROOT/"android/tools/windows-junction-tests.gradle"),"wrong JVM init script")
    return record,paths


def sanitized_bytes(source: Path, roots: list[tuple[Path,str]]) -> tuple[bytes,int]:
    text = source.read_bytes().decode("utf8", "replace")
    count = 0
    variants = []
    for path, marker in roots:
        raw = str(path)
        if raw:
            variants.extend((v,marker) for v in {raw,raw.replace("\\","/"),raw.replace("\\","\\\\")} if len(v)>4)
    for pattern, marker in sorted(variants,key=lambda x:len(x[0]),reverse=True):
        text,n = re.subn(re.escape(pattern),lambda _: marker,text,flags=re.I)
        count+=n
    for pat,marker in [
        (r"(?i)[a-z]:[\\/]+users[\\/]+[^\\/\s\"'<>]+","<HOME>"),
        (r"(?i)(?<![:/])/(?:home|Users)/[^/\s\"'<>]+","<HOME>"),
        (r'(?i)hostname="[^"]+"','hostname="local-test-host"'),
    ]:
        text,n=re.subn(pat,marker,text);count+=n
    raw=text.encode("utf8")
    private_scan(source.name,raw)
    return raw,count


def write_copy(src: Path, out: Path, name: str) -> None:
    target=out/safe_name(name);target.parent.mkdir(parents=True,exist_ok=True)
    with src.open("rb") as a,target.open("xb") as b:
        shutil.copyfileobj(a,b)


def write_redacted(src: Path, out: Path, name: str, roots: list, redactions: dict) -> None:
    target=out/safe_name(name);target.parent.mkdir(parents=True,exist_ok=True)
    raw,n=sanitized_bytes(src,roots)
    with target.open("xb") as sink:
        sink.write(raw)
    redactions[name]={"raw_sha256":sha(src),"redactions":n}


def validate_integration(receipt: dict, state: dict, backend: Path, runtime: Path, ablation: Path,
                         instrumentation: Path, qa_record: dict) -> dict:
    require(receipt.get("source_commit")==state["source_commit"],"integration evidence belongs to another source")
    for key,path in [("backend_junit_sha256",backend),("runtime_report_sha256",runtime),("quote_ablation_sha256",ablation)]:
        require(receipt.get(key)==sha(path),"raw integration receipt digest mismatch: "+key)
    totals=junit_totals([backend])
    require(totals["tests"]>=752,"backend regression count below prior frozen baseline")
    readiness=json_read(runtime)
    require(readiness.get("live_openapi",{}).get("version")==VERSION and
            readiness.get("live_openapi",{}).get("mock_routes")==0 and
            all(readiness.get("readiness",{}).get(k) is True for k in ("ready","mysql","redis","schema_ready")) and
            readiness.get("mock_http",{}).get("passed") is True,
            "runtime version/readiness or mock separation failed")
    control=json_read(ablation).get("summary",{})
    require(type(control.get("total")) is int and control["total"]>=18 and control.get("checked_matches")==control["total"],
            "quote evidence boundary controls failed")
    device=receipt.get("instrumentation",{})
    require(device.get("emulator") is True and device.get("physical_device") is False and device.get("failures")==0 and
            device.get("app_sha256")==qa_record["app"]["sha256"] and
            device.get("test_apk_sha256")==qa_record["instrumentation_apk"]["sha256"] and
            device.get("log_sha256")==sha(instrumentation) and device.get("tests")==test_log_total(instrumentation),
            "emulator acceptance is not bound to the exact QA APKs or has failures")
    return {"backend":totals,"runtime":readiness["live_openapi"],"quote_controls":control["total"],
            "emulator_tests":device["tests"]}


def build_package(out: Path, arm: Path, qa: Path, backend: Path, runtime: Path, ablation: Path,
                  instrumentation: Path, integration: Path, sdk: Path, jdk: Path, root: Path = ROOT) -> dict:
    state=source_state(root)
    records={}; paths={}
    for role,path in [("arm64",arm),("qa-x86_64",qa)]:
        records[role],paths[role]=verify_build(path,role,state,sdk,jdk)
    require(records["arm64"]["app"]["sha256"]!=records["qa-x86_64"]["app"]["sha256"],"ARM and QA artifacts cannot be identical")
    external=json_read(integration)
    summary=validate_integration(external,state,backend,runtime,ablation,instrumentation,records["qa-x86_64"])
    require(not out.exists(),"choose a new distribution directory")
    out.mkdir(parents=True)
    inventory={}
    def track(name,kind):
        inventory[name]=file_record(out,name,kind)
    roots=[(root,"<PROJECT>"),(Path.home(),"<HOME>"),(sdk,"<ANDROID_SDK>"),(jdk,"<JAVA_HOME>")]
    redactions={}
    for role,raw_dir in [("arm64",arm),("qa-x86_64",qa)]:
        prefix="acceptance/"+role
        for entry in records[role]["files"]:
            source=paths[role][entry["path"]]
            if entry["kind"] in ("app_apk","instrumentation_apk"):
                name=entry["path"]
                write_copy(source,out,name);track(name,role+"_"+entry["kind"])
            else:
                name=prefix+"/"+entry["path"]
                write_redacted(source,out,name,roots,redactions);track(name,entry["kind"])
        name=prefix+"/android-build-record.json"
        write_copy(raw_dir/"android-build-record.json",out,name)
        private_scan(name,(out/name).read_bytes());track(name,"android_build_record")
    for src,name,kind in [
        (backend,"acceptance/backend-final.xml","backend_junit"),(runtime,"acceptance/runtime-report.json","runtime_report"),
        (ablation,"acceptance/quote-ablation.json","quote_ablation"),(instrumentation,"acceptance/instrumentation-final.log","device_log"),
        (integration,"acceptance/integration-receipt.json","integration_receipt"),
    ]:
        write_redacted(src,out,name,roots,redactions);track(name,kind)
    scopes=source_scopes(root,state["source_commit"])
    idx=source_index(root,state["source_commit"],scopes)
    name="source-index.json"
    json_write(out/name,{"source_commit":state["source_commit"],"source_tree":state["source_tree"],"files":idx})
    track(name,"source_index")
    archive_name="DigitalSelection-"+VERSION+"-source.zip"
    with (out/archive_name).open("xb") as sink:
        raw=git(root,"archive","--format=zip",state["source_commit"],"--",*scopes)
        sink.write(raw)
    check_source_archive(out/archive_name,idx,root,state["source_commit"])
    track(archive_name,"source_archive")
    require(source_state(root,state["source_commit"])==state,"source changed during packaging")
    manifest={"schema_version":2,**state,"version":VERSION,"version_code":CODE,
          "created_utc":datetime.now(timezone.utc).isoformat(),
          "distribution":"LOCAL_DEBUG_CANDIDATE_NOT_PUBLICLY_RELEASED",
          "native_dependency":{"path":NATIVE,"commit":state["native_commit"],"separately_initialized":True},
          "summary":summary,
          "android_builds":{role:{"app":records[role]["app"],"instrumentation_apk":records[role]["instrumentation_apk"],
                                 "android_unit":records[role]["android_unit"]} for role in ROLES},
          "gates":{"source_and_apk_bound":True,"backend_regression":True,"arm64_build_and_unit":True,
            "qa_x86_64_emulator":True,"physical_phone_journey":False,"official_materials_synchronized":False,
            "public_distribution":False},
          "redacted_from_raw":redactions,
          "files":[inventory[k] for k in sorted(inventory)]}
    json_write(out/"candidate-manifest.json",manifest)
    return manifest


def verify_candidate(out: Path,sdk: Path,jdk: Path,expected_commit: str,repo: Path | None = None) -> dict:
    manifest=json_read(out/"candidate-manifest.json")
    require(set(manifest)=={"schema_version","source_commit","source_tree","native_commit","version","version_code",
        "created_utc","distribution","native_dependency","summary","android_builds","gates","redacted_from_raw","files"},
        "unknown or absent manifest metadata")
    private_scan("candidate-manifest.json",(out/"candidate-manifest.json").read_bytes())
    require(manifest.get("schema_version")==2 and manifest.get("version")==VERSION and manifest.get("version_code")==CODE and
            SHA1.fullmatch(expected_commit) and manifest.get("source_commit")==expected_commit and
            SHA1.fullmatch(manifest.get("source_tree","")) and SHA1.fullmatch(manifest.get("native_commit","")),"candidate identity mismatch")
    require(manifest.get("distribution")=="LOCAL_DEBUG_CANDIDATE_NOT_PUBLICLY_RELEASED","candidate distribution boundary changed")
    state={k:manifest[k] for k in ("source_commit","source_tree","native_commit")}
    if repo is not None:
        require(git(repo,"rev-parse",expected_commit+"^{tree}").decode().strip()==state["source_tree"] and
                git(repo,"rev-parse",expected_commit+":"+NATIVE).decode().strip()==state["native_commit"],"trusted Git tree/pointer mismatch")
    require(manifest.get("native_dependency")=={"path":NATIVE,"commit":state["native_commit"],"separately_initialized":True},"native pin metadata mismatch")
    require(manifest.get("gates")=={"source_and_apk_bound":True,"backend_regression":True,"arm64_build_and_unit":True,
        "qa_x86_64_emulator":True,"physical_phone_journey":False,"official_materials_synchronized":False,"public_distribution":False},
        "unsupported or missing acceptance gate")
    rows=manifest["files"]; files=exactly(out,rows,{"candidate-manifest.json"})
    reviewed=set();records={}
    mapping={r["path"]:r["kind"] for r in rows};red=manifest["redacted_from_raw"]
    def take(name,kind):
        require(name in files and mapping[name]==kind and name not in reviewed,"missing/wrong/duplicate required artifact: "+name)
        reviewed.add(name);return files[name]
    def redacted(name,raw_sha):
        value=red.get(name,{})
        require(set(value)=={"raw_sha256","redactions"} and isinstance(raw_sha,str) and SHA256.fullmatch(raw_sha) and
                value["raw_sha256"]==raw_sha and type(value["redactions"]) is int and value["redactions"]>=0,
                "raw evidence binding invalid: "+name)
        if value["redactions"]==0:
            require(sha(files[name])==raw_sha,"unredacted evidence differs from raw hash: "+name)
    for role in ROLES:
        prefix="acceptance/"+role
        record=json_read(take(prefix+"/android-build-record.json","android_build_record"))
        require(record.get("schema_version")==2 and all(record.get(k)==v for k,v in state.items()) and
            record.get("artifact_role")==role and record.get("version")==VERSION and record.get("source_tree_verified_before_and_after") is True,
            "wrong build/source receipt")
        kinds=Counter(x["kind"] for x in record["files"])
        require(set(kinds)=={"app_apk","instrumentation_apk","gradle_log","junit_xml"} and
            kinds["app_apk"]==kinds["instrumentation_apk"]==kinds["gradle_log"]==1 and kinds["junit_xml"]>=1,
            "invalid recorded artifact set")
        junit=[]
        for row in record["files"]:
            old=safe_name(row["path"]);kind=row["kind"]
            require(set(row)=={"path","kind","bytes","sha256"} and type(row["bytes"]) is int and row["bytes"]>0 and SHA256.fullmatch(row["sha256"]),
                    "invalid raw file record")
            if kind in ("app_apk","instrumentation_apk"):
                path=take(old,role+"_"+kind)
                require(sha(path)==row["sha256"] and path.stat().st_size==row["bytes"],"raw APK differs from build")
                actual=inspect_apk(path,sdk,jdk,role,expected_commit,kind=="instrumentation_apk")
                require(actual==record["app" if kind=="app_apk" else "instrumentation_apk"],"forged APK receipt")
            else:
                name=prefix+"/"+old;path=take(name,kind);redacted(name,row["sha256"])
                if kind=="gradle_log":log_receipt(path)
                else:junit.append(path)
        require(junit_totals(junit)==record["android_unit"],"Android JVM counts altered")
        require(record["app"]["certificate_sha256"]==record["instrumentation_apk"]["certificate_sha256"],"APK signature mismatch")
        require(manifest["android_builds"][role]=={"app":record["app"],"instrumentation_apk":record["instrumentation_apk"],
                    "android_unit":record["android_unit"]},"manifest Android summary altered")
        records[role]=record
    back=take("acceptance/backend-final.xml","backend_junit")
    runtime=take("acceptance/runtime-report.json","runtime_report")
    ablation=take("acceptance/quote-ablation.json","quote_ablation")
    device_log=take("acceptance/instrumentation-final.log","device_log")
    external_path=take("acceptance/integration-receipt.json","integration_receipt")
    external=json_read(external_path)
    require(external.get("source_commit")==expected_commit,"integration source mismatch")
    for name,key in [("acceptance/backend-final.xml","backend_junit_sha256"),
        ("acceptance/runtime-report.json","runtime_report_sha256"),("acceptance/quote-ablation.json","quote_ablation_sha256")]:
        redacted(name,external.get(key))
    device=external.get("instrumentation",{})
    redacted("acceptance/instrumentation-final.log",device.get("log_sha256"))
    # The integration receipt itself is retained with a redaction link; all other
    # raw hashes must agree with that receipt. No raw secret is copied.
    ext_red=red.get("acceptance/integration-receipt.json",{})
    require(set(ext_red)=={"raw_sha256","redactions"} and SHA256.fullmatch(ext_red["raw_sha256"]) and type(ext_red["redactions"]) is int and ext_red["redactions"]>=0,"integration receipt redaction proof missing")
    totals=junit_totals([back]);runtime_data=json_read(runtime)
    controls=json_read(ablation).get("summary",{})
    require(totals["tests"]>=752 and runtime_data.get("live_openapi",{}).get("version")==VERSION and
            runtime_data.get("live_openapi",{}).get("mock_routes")==0 and
            all(runtime_data.get("readiness",{}).get(k) is True for k in ("ready","mysql","redis","schema_ready")) and
            runtime_data.get("mock_http",{}).get("passed") is True and
            type(controls.get("total")) is int and controls["total"]>=18 and controls.get("checked_matches")==controls["total"],
            "backend acceptance summary incomplete")
    require(device.get("emulator") is True and device.get("physical_device") is False and device.get("failures")==0 and
            device.get("app_sha256")==records["qa-x86_64"]["app"]["sha256"] and
            device.get("test_apk_sha256")==records["qa-x86_64"]["instrumentation_apk"]["sha256"] and
            device.get("tests")==test_log_total(device_log),"emulator acceptance mismatch")
    require(manifest["summary"]=={"backend":totals,"runtime":runtime_data["live_openapi"],"quote_controls":controls["total"],
                                  "emulator_tests":device["tests"]},"manifest count summary forged")
    idx=json_read(take("source-index.json","source_index"))
    require(idx.get("source_commit")==expected_commit and idx.get("source_tree")==state["source_tree"],"source index mismatch")
    archive_path=take("DigitalSelection-"+VERSION+"-source.zip","source_archive")
    check_source_archive(archive_path,idx["files"],repo,expected_commit)
    import zipfile
    with zipfile.ZipFile(archive_path) as archive:
        init_hash=hashlib.sha256(archive.read("android/tools/windows-junction-tests.gradle")).hexdigest()
    require(all(r["init_script_sha256"]==init_hash for r in records.values()),"build used an init script outside the committed source")
    require(set(manifest["android_builds"])==set(ROLES),"unknown Android build role")
    require(set(files)==reviewed,"manifest has declared but unverified extra artifacts")
    require(set(red)=={name for name,kind in mapping.items() if kind in ("gradle_log","junit_xml","backend_junit","runtime_report","quote_ablation","device_log","integration_receipt")},
            "redaction receipt inventory mismatch")
    for name,path in files.items():
        if path.suffix.lower() in (".json",".xml",".log"):
            private_scan(name,path.read_bytes())
    return {"source_commit":expected_commit,"verified_files":len(files),"summary":manifest["summary"],"release":"LOCAL_CANDIDATE_ONLY"}
