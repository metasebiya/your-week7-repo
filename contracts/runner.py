import json
import os
import uuid
import hashlib
import yaml
import argparse
from datetime import datetime, timezone

def read_jsonl(path):
    records = []
    file_bytes = b""
    if os.path.exists(path):
        with open(path, "rb") as f:
            file_bytes = f.read()
            f.seek(0)
            for line in f:
                s = line.decode("utf-8").strip()
                if s:
                    records.append(json.loads(s))
    return records, file_bytes

def run_evaluation(contract_file, data_file, output_file):
    # Load constraints
    with open(contract_file, "r") as f:
        contract = yaml.safe_load(f)
        
    contract_id = contract.get("id", "unknown-contract")
    schema_rules = contract.get("schema", {})
    
    records, file_bytes = read_jsonl(data_file)
    snapshot_id = hashlib.sha256(file_bytes).hexdigest() if file_bytes else "EMPTY"
    
    report = {
        "report_id": str(uuid.uuid4()),
        "contract_id": contract_id,
        "snapshot_id": snapshot_id,
        "run_timestamp": datetime.now(timezone.utc).isoformat(),
        "total_checks": 0,
        "passed": 0,
        "failed": 0,
        "warned": 0,
        "errored": 0,
        "results": []
    }
    
    # Partial failure rule logic mapping
    for col_name, rules in schema_rules.items():
        if not isinstance(rules, dict):
             continue
             
        # Type Check Definition
        if "type" in rules:
            report["total_checks"] += 1
            check_id = f"{contract_id}.{col_name}.type"
            fails = 0
            sample_ids = []
            
            for i, rec in enumerate(records):
                if col_name not in rec:
                     # Add to ERROR count immediately for schema mismatch
                     report["errored"] += 1
                     report["results"].append({
                         "check_id": check_id,
                         "column_name": col_name,
                         "check_type": "type_check",
                         "status": "ERROR",
                         "actual_value": "missing_column",
                         "expected": "column_exists",
                         "severity": "CRITICAL",
                         "records_failing": len(records),
                         "sample_failing": [],
                         "message": f"Diagnostics: Field {col_name} does not exist in dataset."
                     })
                     fails = -1
                     break
                
                # Check type
                val = rec[col_name]
                expected_type = rules["type"]
                valid = True
                if expected_type == "number" and not isinstance(val, (int, float)): valid = False
                elif expected_type == "string" and not isinstance(val, str): valid = False
                
                if not valid:
                    fails += 1
                    if len(sample_ids) < 5: sample_ids.append(rec.get("id", f"row_{i}"))
            
            if fails >= 0:
                status = "PASS" if fails == 0 else "FAIL"
                if status == "PASS": report["passed"] += 1
                else: report["failed"] += 1
                
                report["results"].append({
                     "check_id": check_id,
                     "column_name": col_name,
                     "check_type": "type_check",
                     "status": status,
                     "actual_value": f"{fails} deviations",
                     "expected": f"type={rules['type']}",
                     "severity": "CRITICAL",
                     "records_failing": fails,
                     "sample_failing": sample_ids,
                     "message": f"Type validation for {col_name}."
                })

        # Bounds Check Definition
        has_min = "minimum" in rules
        has_max = "maximum" in rules
        if has_min or has_max:
             report["total_checks"] += 1
             check_id = f"{contract_id}.{col_name}.range"
             fails = 0
             sample_ids = []
             missed = False
             
             for i, rec in enumerate(records):
                 if col_name not in rec:
                     missed = True
                     break
                 
                 val = rec[col_name]
                 if not isinstance(val, (int, float)): continue
                 
                 invalid = False
                 if has_min and val < rules["minimum"]: invalid = True
                 if has_max and val > rules["maximum"]: invalid = True
                 
                 if invalid:
                     fails += 1
                     if len(sample_ids) < 5: sample_ids.append(rec.get("id", f"row_{i}"))
                     
             if not missed:
                status = "PASS" if fails == 0 else "FAIL"
                if status == "PASS": report["passed"] += 1
                else: report["failed"] += 1
                
                # Statistical drift mapping requested by prompt (Mocked determination for constraints)
                severity = "HIGH" if fails > (len(records)*0.05) else "MEDIUM"
                
                report["results"].append({
                     "check_id": check_id,
                     "column_name": col_name,
                     "check_type": "range",
                     "status": status,
                     "actual_value": f"{fails} out of bounds",
                     "expected": "within bounds",
                     "severity": severity,
                     "records_failing": fails,
                     "sample_failing": sample_ids,
                     "message": "Range constraint evaluation."
                })

    os.makedirs(os.path.dirname(output_file), exist_ok=True)
    with open(output_file, "w") as f:
         json.dump(report, f, indent=2)
         
    print(f"Validation Report generated successfully to {output_file}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--contract", required=True)
    parser.add_argument("--data", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    
    run_evaluation(args.contract, args.data, args.output)
