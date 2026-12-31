"""Archive an actual verified debug build. Never imply physical-device acceptance."""
from pathlib import Path
import argparse, hashlib, json, re, shutil, subprocess, xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[2]
def main(out,expected,code,sdk,jdk):
    if expected.startswith("1.0.0-rc.") and expected!="1.0.0-rc.1":
        raise RuntimeError("Bound candidates must use deploy/build_frozen_android.py; this is a historical checkpoint tool")
    root=ROOT/"android/app/build"
    apk=root/"outputs/apk/debug/app-debug.apk"; instrumentation=root/"outputs/apk/androidTest/debug/app-debug-androidTest.apk"
    tools=sorted((sdk/"build-tools").glob("*"),key=lambda p:tuple(int(x) for x in re.findall(r"\d+",p.name)),reverse=True)
    bt=next(p for p in tools if (p/"aapt.exe").is_file() and (p/"lib/apksigner.jar").is_file())
    def run(*cmd,cwd=None):return subprocess.check_output([str(x) for x in cmd],cwd=cwd,encoding="utf-8",errors="replace")
    metadata=run(bt/"aapt.exe","dump","badging",apk.name,cwd=apk.parent).splitlines()[0]
    if f"versionName='{expected}'" not in metadata or f"versionCode='{code}'" not in metadata:raise RuntimeError("APK version mismatch")
    entries=[]
    for src,name in [(apk,f"DigitalSelection-{expected}-debug.apk"),(instrumentation,f"DigitalSelection-{expected}-androidTest.apk")]:
        signed=run(jdk/"bin/java.exe","-jar",bt/"lib/apksigner.jar","verify","--verbose",src)
        if "Verified using v2 scheme (APK Signature Scheme v2): true" not in signed:raise RuntimeError("APK v2 signing not verified")
        with src.open("rb") as a,(out/name).open("xb") as b:shutil.copyfileobj(a,b)
        entries.append(dict(file=name,bytes=src.stat().st_size,sha256=hashlib.sha256((out/name).read_bytes()).hexdigest(),apk_v2_signature=True))
    suites=[ET.parse(f).getroot() for f in (root/"test-results/testDebugUnitTest").glob("TEST-*.xml")]
    counts={k:sum(int(r.get(k,0)) for r in suites) for k in ("tests","errors","failures","skipped")}
    if counts["tests"]<1 or any(counts[k] for k in ("errors","failures","skipped")):raise RuntimeError("Incomplete Android unit run")
    bench=next((r.findtext("system-out","").strip() for r in suites if "CurveReadingsTest" in r.get("name","")),"")
    result=dict(android_package=metadata,expected=expected,code=code,android_unit=counts,files=entries,jvm_lookup=bench,
                verified_on_physical_phone=False,distribution="debug; not a public release")
    with (out/"android-acceptance.json").open("x",encoding="utf8") as file:json.dump(result,file,ensure_ascii=False,indent=2)
    print(json.dumps(result,ensure_ascii=False))
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("out",type=Path);parser.add_argument("expected");parser.add_argument("code",type=int)
    parser.add_argument("--sdk",type=Path,required=True);parser.add_argument("--jdk",type=Path,required=True)
    a=parser.parse_args();main(a.out,a.expected,a.code,a.sdk,a.jdk)
