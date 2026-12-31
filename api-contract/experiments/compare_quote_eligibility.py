"""Paired evidence gate vs amount-only lookup; synthetic counterfactuals, not observed market rates."""
from pathlib import Path
import argparse, json, sys
from itertools import product
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/"tests")]
from test_purchase_decision import ONE,TWO,price,spec,choose,run
from decimal import Decimal
def compare(path):
    rows=[]
    for amount,evidence_state in product(("1999.99","2000.00","2000.01"),
                                ("matched","wrong_capacity","expired","foreign_currency","missing_reference","out_of_stock")):
        fact,quote=price(ONE,amount)
        other,other_quote=price(TWO,"2100.00")
        conditions={"matched":{},"wrong_capacity":{"configuration":"512GB"},"expired":{"freshness":"stale_snapshot"},
                    "foreign_currency":{"currency":"USD"},"missing_reference":{"evidence_refs":[]},
                    "out_of_stock":{"availability":"OutOfStock"}}
        quote.update(conditions[evidence_state])
        candidate="eligible" if Decimal(amount)<=Decimal("2000.00") else "excluded"
        expected=candidate if evidence_state=="matched" else "pending"
        pair=run([fact,other,spec(ONE,256),spec(TWO,256)])
        choice=choose(pair,quotes=[quote,other_quote],budget="2000.00")
        row=next(r for r in choice["rows"] if r["alternative_id"]=="alt_"+ONE)
        rows.append(dict(amount=amount,state=evidence_state,expected=expected,amount_only=candidate,checked=row["state"]))
    summary=dict(total=len(rows),matched=sum(r["state"]=="matched" for r in rows),
                 amount_only_matches=sum(r["amount_only"]==r["expected"] for r in rows),
                 checked_matches=sum(r["checked"]==r["expected"] for r in rows),
                 unsafe_accept_amount_only=sum(r["amount_only"]=="eligible" and r["expected"]!="eligible" for r in rows),
                 unsafe_accept_checked=sum(r["checked"]=="eligible" and r["expected"]!="eligible" for r in rows))
    with path.open("x",encoding="utf8") as file:json.dump(dict(description="预设金额边界 × 证据状态各一次；不反映线上分布。固定第二候选作为对照。",summary=summary,rows=rows),file,ensure_ascii=False,indent=2)
    print(summary)
    if summary["checked_matches"]!=len(rows):raise SystemExit("Investigate unexpected decisions; output preserved.")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("out",type=Path);compare(p.parse_args().out)
