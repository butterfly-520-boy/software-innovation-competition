"""Read-only verifier for the candidate manifest, source ZIP, APKs and acceptance receipts."""
import argparse,json
from pathlib import Path
from candidate_package import verify_candidate

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("candidate",type=Path)
    p.add_argument("--expected-commit",required=True)
    p.add_argument("--sdk",type=Path,required=True)
    p.add_argument("--jdk",type=Path,required=True)
    p.add_argument("--repo",type=Path,help="optional trusted checkout for exact Git blob/tree verification")
    a=p.parse_args()
    report=verify_candidate(a.candidate.resolve(),a.sdk.resolve(),a.jdk.resolve(),a.expected_commit,
                            a.repo.resolve() if a.repo else None)
    print(json.dumps(report,ensure_ascii=False,indent=2))
