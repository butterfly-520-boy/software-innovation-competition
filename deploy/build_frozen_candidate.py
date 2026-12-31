"""Assemble the frozen rc.2 local debug candidate after both real build receipts exist."""
import argparse
from pathlib import Path
from candidate_package import build_package,verify_candidate

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("out","arm-build","qa-build","backend-junit","runtime-report","quote-ablation",
                 "instrumentation-log","integration-receipt","sdk","jdk"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    manifest=build_package(a.out.resolve(),a.arm_build.resolve(),a.qa_build.resolve(),a.backend_junit.resolve(),
        a.runtime_report.resolve(),a.quote_ablation.resolve(),a.instrumentation_log.resolve(),
        a.integration_receipt.resolve(),a.sdk.resolve(),a.jdk.resolve())
    result=verify_candidate(a.out.resolve(),a.sdk.resolve(),a.jdk.resolve(),manifest["source_commit"],
                            Path(__file__).resolve().parents[1])
    print(result)
