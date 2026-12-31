"""Negative controls for the frozen candidate verifier; these are synthetic test artifacts."""
from pathlib import Path
import hashlib
import json
import sys
import zipfile
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"deploy"))
import candidate_artifacts as core
import candidate_package as pack

COMMIT="1"*40
STATE={"source_commit":COMMIT,"source_tree":"2"*40,"native_commit":"3"*40}
CERT="4"*64


def put(root,name,content):
    path=root/name;path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(content if isinstance(content,bytes) else content.encode("utf8"))
    return path


def data(root,name,content):
    path=root/name;path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(content),encoding="utf8")
    return path


def blob(content):
    return hashlib.sha1(f"blob {len(content)}\0".encode()+content).hexdigest()


def zip_source(z,name,raw,mode="100644"):
    info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
    info.create_system=3;info.external_attr=int(mode,8)<<16
    z.writestr(info,raw)


def junit(n):
    return '<testsuite tests="%s" failures="0" errors="0" skipped="0">'%n+"".join(
        f'<testcase name="controlled-{i}"/>' for i in range(n))+'</testsuite>'


@pytest.mark.parametrize("name",["../private.txt","/absolute","C:/secret","one//two","dir/./file","one\\two","line\nbreak"])
def test_path_traversal_and_invalid_paths_rejected(name):
    with pytest.raises(ValueError):core.safe_name(name)


@pytest.mark.parametrize("name",["deploy/.env","android/app/build/app.apk","api-contract/var/data.db","api-contract/a.gguf","android/private.jks","deploy/jd-oauth.env"])
def test_source_runtime_and_secret_paths_rejected(name):
    with pytest.raises(ValueError):core.source_name(name)


def test_sha_content_and_declared_extra_files_are_checked(tmp_path):
    p=put(tmp_path,"a.json","{}")
    row=core.file_record(tmp_path,"a.json","test")
    assert core.check_file(tmp_path,row)==p
    p.write_text("[]")
    with pytest.raises(ValueError):core.check_file(tmp_path,row)
    p.write_text("{}");put(tmp_path,"hidden.txt","unlisted")
    with pytest.raises(ValueError):pack.exactly(tmp_path,[row])


@pytest.mark.parametrize("contents",["-----BEGIN "+"PRIVATE KEY-----","C:"+"\\"+"Users"+"\\"+"private-user"+"\\"+"file","owner"+"@gmail.com","学号: "+"12345678","sk-"+("x"*35)])
def test_private_data_scan_refuses_strings_without_exposing_them(contents):
    with pytest.raises(ValueError) as e:core.private_scan("notes.txt",contents.encode())
    assert contents not in str(e.value)


def test_source_blob_content_and_missing_or_extra_zip_members(tmp_path):
    path=tmp_path/"source.zip";name="src/example.py";raw=b"print(1)\n"
    index=[{"path":name,"blob":blob(raw),"mode":"100644"}]
    with zipfile.ZipFile(path,"w") as z:zip_source(z,name,raw)
    core.check_source_archive(path,index)
    for extras,payload in [([],b"print(2)\n"),(["undeclared.py"],raw),([],None)]:
        with zipfile.ZipFile(path,"w") as z:
            if payload is not None:zip_source(z,name,payload)
            for extra in extras:zip_source(z,extra,b"unexpected")
        with pytest.raises(ValueError):core.check_source_archive(path,index)


def test_line_endings_and_executable_modes_are_exact(tmp_path):
    raw=b"hello\n";index=[{"path":"run.sh","blob":blob(raw),"mode":"100755"}]
    path=tmp_path/"bad.zip"
    for contents,mode in [(b"hello\r\n","100755"),(raw,"100644")]:
        with zipfile.ZipFile(path,"w") as z:zip_source(z,"run.sh",contents,mode)
        with pytest.raises(ValueError):core.check_source_archive(path,index)
    with zipfile.ZipFile(path,"w") as z:
        zip_source(z,"run.sh",raw,"100755");z.writestr("extra/",b"")
    with pytest.raises(ValueError):core.check_source_archive(path,index)


def test_deterministic_blob_writer_preserves_raw_lf_and_mode(tmp_path,monkeypatch):
    raw=b"line1\nline2\n";oid=blob(raw)
    index=[{"path":"script.sh","blob":oid,"mode":"100755"}]
    def batch(cmd,**kwargs):
        assert cmd[-2:]==["cat-file","--batch"] and kwargs["input"]==(oid+"\n").encode()
        return f"{oid} blob {len(raw)}\n".encode()+raw+b"\n"
    monkeypatch.setattr(core.subprocess,"check_output",batch)
    a=tmp_path/"a.zip";b=tmp_path/"b.zip"
    core.write_source_zip(a,index,tmp_path);core.write_source_zip(b,index,tmp_path)
    assert a.read_bytes()==b.read_bytes()
    core.check_source_archive(a,index)
    with zipfile.ZipFile(a) as z:
        assert z.read("script.sh")==raw and z.getinfo("script.sh").external_attr>>16==0o100755


def test_junit_must_match_actual_cases_and_skip_neither(tmp_path):
    path=put(tmp_path,"junit.xml",junit(2))
    assert core.junit_totals([path])["tests"]==2
    for raw in ['<testsuite tests="2" failures="0"><testcase/></testsuite>',
                '<testsuite tests="1" failures="0"><testcase><failure/></testcase></testsuite>',
                '<testsuite tests="1" skipped="1"><testcase><skipped/></testcase></testsuite>']:
        path.write_text(raw)
        with pytest.raises(ValueError):core.junit_totals([path])


def test_duplicate_json_keys_are_not_silently_overwritten(tmp_path):
    p=put(tmp_path,"a.json",'{"source_commit":"a","source_commit":"b"}')
    with pytest.raises(ValueError):core.json_read(p)


def test_manifest_extracted_from_actual_apk_binary_tool_output_rejects_role_version_and_abi(tmp_path,monkeypatch):
    file=tmp_path/"controlled.apk"
    with zipfile.ZipFile(file,"w") as z:z.writestr("lib/arm64-v8a/libphone_ai.so",b"synthetic")
    monkeypatch.setattr(core,"apk_tools",lambda sdk,jdk:(Path("aapt"),Path("apksigner.jar"),Path("java")))
    state={"commit":COMMIT,"role":"arm64","version":core.VERSION}
    def command(*args, **kwargs):
        assert kwargs.get("cwd")==file.parent and file.name in args and file not in args
        if "badging" in args:
            return f"package: name='{core.PACKAGE}' versionCode='{core.CODE}' versionName='{state['version']}'\napplication-debuggable"
        if "xmltree" in args:
            return "".join(f'E: meta-data (line=1)\n  A: android:name(0x01010003)="{name}"\n  A: android:value(0x01010024)="{value}"\n' for name,value in
                       [(core.PACKAGE+".SOURCE_COMMIT",state["commit"]),(core.PACKAGE+".BUILD_ROLE",state["role"])])
        return "Verified using v2 scheme (APK Signature Scheme v2): true\nSigner #1 certificate SHA-256 digest: "+CERT
    monkeypatch.setattr(core,"run_text",command)
    assert core.inspect_apk(file,tmp_path,tmp_path,"arm64",COMMIT)["embedded_source_commit"]==COMMIT
    for k,v in [("role","qa-x86_64"),("commit","0"*40),("version","1.0.0-rc.1")]:
        previous=state[k];state[k]=v
        with pytest.raises(ValueError):core.inspect_apk(file,tmp_path,tmp_path,"arm64",COMMIT)
        state[k]=previous
    with zipfile.ZipFile(file,"w") as z:z.writestr("lib/x86_64/libphone_ai.so",b"synthetic")
    with pytest.raises(ValueError):core.inspect_apk(file,tmp_path,tmp_path,"arm64",COMMIT)


@pytest.fixture
def package(tmp_path,monkeypatch):
    out=tmp_path/"candidate";out.mkdir()
    files=[];redactions={}
    def track(name,kind):files.append(core.file_record(out,name,kind))
    def raw(name,body,kind):
        p=put(out,name,body);track(name,kind);redactions[name]={"raw_sha256":core.sha(p),"redactions":0};return p
    native_init=b"// synthetic original init script"
    init_sha=hashlib.sha256(native_init).hexdigest()
    def actual(path,sdk,jdk,role,commit,instrumentation=False):
        info={"package":core.PACKAGE+(".test" if instrumentation else ""),"sha256":core.sha(path),"v2_signature":True,"certificate_sha256":CERT}
        if instrumentation:return {**info,"target_package":core.PACKAGE,"runner":"androidx.test.runner.AndroidJUnitRunner"}
        return {**info,"version":core.VERSION,"version_code":core.CODE,"build_role":role,"abi":core.ROLES[role],"embedded_source_commit":commit,"debug_only":True}
    monkeypatch.setattr(pack,"inspect_apk",actual)
    builds={}
    for role in core.ROLES:
        app_name=role+"-debug.apk";test_name=role+"-androidTest.apk"
        app=put(out,app_name,role+"-synthetic-app");test=put(out,test_name,role+"-synthetic-test")
        track(app_name,role+"_app_apk");track(test_name,role+"_instrumentation_apk")
        prefix="acceptance/"+role
        log=raw(prefix+"/gradle.log","> Task :app:testDebugUnitTest\nBUILD SUCCESSFUL","gradle_log")
        ju=raw(prefix+"/junit/TEST-A.xml",junit(2),"junit_xml")
        build={**STATE,"schema_version":2,"artifact_role":role,"version":core.VERSION,"source_tree_verified_before_and_after":True,
            "init_script_sha256":init_sha,"app":actual(app,None,None,role,COMMIT),"instrumentation_apk":actual(test,None,None,role,COMMIT,True),
            "android_unit":core.junit_totals([ju]),"files":[core.file_record(out,app_name,"app_apk"),core.file_record(out,test_name,"instrumentation_apk")]}
        for p,n,k in [(log,"gradle.log","gradle_log"),(ju,"junit/TEST-A.xml","junit_xml")]:
            build["files"].append({"path":n,"kind":k,"bytes":p.stat().st_size,"sha256":core.sha(p)})
        name=prefix+"/android-build-record.json";data(out,name,build);track(name,"android_build_record")
        builds[role]={k:build[k] for k in ("app","instrumentation_apk","android_unit")}
    back=raw("acceptance/backend-final.xml",junit(752),"backend_junit")
    live={"version":core.VERSION,"routes":43,"mock_routes":0}
    runtime=raw("acceptance/runtime-report.json",json.dumps({"live_openapi":live,"readiness":dict(ready=True,mysql=True,redis=True,schema_ready=True),"mock_http":{"passed":True}}),"runtime_report")
    quote=raw("acceptance/quote-ablation.json",json.dumps({"summary":{"total":18,"checked_matches":18}}),"quote_ablation")
    log=raw("acceptance/instrumentation-final.log","OK (7 tests)","device_log")
    receipt={"source_commit":COMMIT,"backend_junit_sha256":core.sha(back),"runtime_report_sha256":core.sha(runtime),"quote_ablation_sha256":core.sha(quote),
             "instrumentation":{"emulator":True,"physical_device":False,"tests":7,"failures":0,"log_sha256":core.sha(log),
              "app_sha256":builds["qa-x86_64"]["app"]["sha256"],"test_apk_sha256":builds["qa-x86_64"]["instrumentation_apk"]["sha256"]}}
    raw("acceptance/integration-receipt.json",json.dumps(receipt),"integration_receipt")
    init_path="android/tools/windows-junction-tests.gradle"
    index=[{"path":init_path,"blob":blob(native_init),"mode":"100644"}]
    data(out,"source-index.json",{"source_commit":COMMIT,"source_tree":STATE["source_tree"],"files":index});track("source-index.json","source_index")
    zipname="DigitalSelection-"+core.VERSION+"-source.zip"
    with zipfile.ZipFile(out/zipname,"w") as z:zip_source(z,init_path,native_init)
    track(zipname,"source_archive")
    manifest={"schema_version":2,**STATE,"version":core.VERSION,"version_code":core.CODE,
        "created_utc":"controlled fixture","distribution":"LOCAL_DEBUG_CANDIDATE_NOT_PUBLICLY_RELEASED",
        "native_dependency":{"path":core.NATIVE,"commit":STATE["native_commit"],"separately_initialized":True},
        "summary":{"backend":core.junit_totals([back]),"runtime":live,"quote_controls":18,"emulator_tests":7},
        "android_builds":builds,"gates":{"source_and_apk_bound":True,"backend_regression":True,"arm64_build_and_unit":True,
            "qa_x86_64_emulator":True,"physical_phone_journey":False,"official_materials_synchronized":False,"public_distribution":False},
        "redacted_from_raw":redactions,"files":files}
    data(out,"candidate-manifest.json",manifest)
    return out,manifest


def verify(root):
    return pack.verify_candidate(root,root,root,COMMIT)


def test_controlled_complete_package_passes_all_manifest_gates(package):
    out,_=package
    assert verify(out)["summary"]["emulator_tests"]==7


@pytest.mark.parametrize("attack",["missing","extra","declared_extra","same_bytes_forged_summary","physical_gate","forged_raw_hash","unexpected_field","forged_apk_metadata"])
def test_reject_tampering_even_if_attacker_updates_some_receipts(package,attack):
    out,m=package
    if attack=="missing":(out/"arm64-debug.apk").unlink()
    elif attack=="extra":put(out,"undeclared.txt","extra")
    elif attack=="declared_extra":
        put(out,"undeclared.txt","extra");m["files"].append(core.file_record(out,"undeclared.txt","unverified"))
    elif attack=="same_bytes_forged_summary":m["summary"]["backend"]["tests"]=999
    elif attack=="physical_gate":m["gates"]["physical_phone_journey"]=True
    elif attack=="forged_raw_hash":m["redacted_from_raw"]["acceptance/backend-final.xml"]["raw_sha256"]="9"*64
    elif attack=="unexpected_field":m["extra"]=True
    elif attack=="forged_apk_metadata":m["android_builds"]["arm64"]["app"]["embedded_source_commit"]="9"*40
    data(out,"candidate-manifest.json",m)
    with pytest.raises(ValueError):verify(out)
