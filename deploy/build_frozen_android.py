"""Build one exact committed Android candidate; never publish or install it."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import shutil
import time
from datetime import datetime, timezone

from candidate_artifacts import (ROOT, VERSION, ROLES, file_record, inspect_apk, json_write, junit_totals,
                                 require, source_state, sha)


def utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def build(role: str, out: Path, sdk: Path, jdk: Path, alias: Path, root: Path = ROOT) -> dict:
    state = source_state(root)
    require(role in ROLES, "invalid build role")
    android = root / "android"
    require(alias.is_dir() and alias.samefile(android) and str(alias).isascii(), "choose an ASCII junction to the exact Android project")
    require(sdk.is_dir() and (jdk/"bin").is_dir(), "SDK/JDK not available")
    require(not out.exists(), "choose a new build evidence directory")
    out.mkdir(parents=True)
    wrapper = alias / ("gradlew.bat" if os.name == "nt" else "gradlew")
    init = alias/"tools/windows-junction-tests.gradle"
    tasks = [":app:assembleDebug", ":app:assembleDebugAndroidTest", ":app:testDebugUnitTest"]
    flags = ["--offline","--no-configuration-cache","--max-workers=2","-Pandroid.overridePathCheck=true",
             "-PdsSourceCommit="+state["source_commit"],"-PdsRepositoryRoot="+str(root),
             "-PdsTestRoot="+str(alias),"-I",str(init)]
    if role == "qa-x86_64":
        flags += ["-PdsQaEmulator=true"]
    args = [str(wrapper),*flags,*tasks]
    env = {**os.environ,"JAVA_HOME":str(jdk),"ANDROID_HOME":str(sdk),"ANDROID_SDK_ROOT":str(sdk)}
    started_utc=utc()
    start=time.time()
    log=out/"gradle.log"
    with log.open("xb") as sink:
        result=subprocess.run(args,cwd=alias,env=env,stdout=sink,stderr=subprocess.STDOUT)
    if result.returncode:
        json_write(out/"failed-build.json",{**state,"role":role,"started_utc":started_utc,"ended_utc":utc(),
            "return_code":result.returncode,"gradle_log_sha256":sha(log)})
        raise RuntimeError("Actual Gradle failed; raw attempt log retained, do not archive it as passing")
    require(source_state(root,state["source_commit"]) == state, "source changed while building")
    lines=log.read_text("utf8",errors="replace").splitlines()
    require(any("BUILD SUCCESSFUL" in line for line in lines), "missing Gradle completion")
    require(any(line.strip()=="> Task :app:testDebugUnitTest" for line in lines),
            "candidate JVM suite was not freshly executed")
    build_root=android/"app"/("build-qa-emulator" if role=="qa-x86_64" else "build")
    src_app=build_root/"outputs/apk/debug/app-debug.apk"
    src_test=build_root/"outputs/apk/androidTest/debug/app-debug-androidTest.apk"
    reports=sorted((build_root/"test-results/testDebugUnitTest").glob("TEST-*.xml"))
    require(all(p.is_file() and p.stat().st_mtime>=start-2 for p in (src_app,src_test,*reports)),
            "old build/test artifacts cannot be rebound to this invocation")
    counts=junit_totals(reports)
    stem="DigitalSelection-"+VERSION+"-"+role
    app_name=stem+"-debug.apk";test_name=stem+"-androidTest.apk"
    for source,name in [(src_app,app_name),(src_test,test_name)]:
        with source.open("rb") as a,(out/name).open("xb") as b:
            shutil.copyfileobj(a,b)
    (out/"junit").mkdir()
    for source in reports:
        with source.open("rb") as a,(out/"junit"/source.name).open("xb") as b:
            shutil.copyfileobj(a,b)
    app=inspect_apk(out/app_name,sdk,jdk,role,state["source_commit"])
    test=inspect_apk(out/test_name,sdk,jdk,role,state["source_commit"],instrumentation=True)
    require(app["certificate_sha256"]==test["certificate_sha256"],"target/test signing certificate mismatch")
    record={**state,"schema_version":2,"artifact_role":role,"version":VERSION,
        "started_utc":started_utc,"ended_utc":utc(),"source_tree_verified_before_and_after":True,
        "command": ["gradlew",*tasks,"--offline","--no-configuration-cache","--max-workers=2",
             "-PdsSourceCommit="+state["source_commit"],"-PdsRepositoryRoot=<PROJECT>",
             "-PdsTestRoot=<ASCII_ANDROID_ROOT>","-I","tools/windows-junction-tests.gradle"]+
             (["-PdsQaEmulator=true"] if role=="qa-x86_64" else []),
        "init_script_sha256":sha(init),"android_unit":counts,
        "app":app,"instrumentation_apk":test,
        "files":[file_record(out,app_name,"app_apk"),file_record(out,test_name,"instrumentation_apk"),
                 file_record(out,"gradle.log","gradle_log")]+
                [file_record(out,"junit/"+p.name,"junit_xml") for p in reports]}
    json_write(out/"android-build-record.json",record)
    print(role,state["source_commit"],counts,app["sha256"],test["sha256"],flush=True)
    return record


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--role",choices=sorted(ROLES),required=True)
    p.add_argument("--out",type=Path,required=True);p.add_argument("--sdk",type=Path,required=True)
    p.add_argument("--jdk",type=Path,required=True);p.add_argument("--android-alias",type=Path,required=True)
    a=p.parse_args()
    build(a.role,a.out.resolve(),a.sdk.resolve(),a.jdk.resolve(),a.android_alias.absolute())
