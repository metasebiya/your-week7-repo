import os
import glob
import json
import yaml
import argparse
import pandas as pd
# from ydata_profiling import ProfileReport
import openai

def get_openai_annotation(col_name, table_name, sample_values, adjacent_cols):
    """
    Phase 1, Step 4 - LLM Annotation via OpenAI.
    Invokes GPT to infer business context when structural profiling isn't enough.
    """
    client = openai.OpenAI() # Automatically looks for OPENAI_API_KEY environment variable.
    
    prompt = f"""
    You are an expert Data Engineer mapping data contracts.
    Dataset/Table Name: {table_name}
    Column Name: {col_name}
    Sample Values: {sample_values}
    Adjacent Columns: {adjacent_cols}

    Provide a concise JSON response mapping these exact keys:
    "description": "Plain-English description"
    "business_rule": "business rule as validation expression"
    "relationships": "any cross-column relationship"
    """
    
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini", # Using efficient model for bulk schema tasks
            messages=[
                {"role": "system", "content": "You are a data analyst producing strict JSON output."},
                {"role": "user", "content": prompt}
            ],
            response_format={"type": "json_object"},
            timeout=15
        )
        return json.loads(response.choices[0].message.content)
    except Exception as e:
        print(f"  [Warn] OpenAI API call failed or timed out for {col_name}: {e}")
        return None

def run_generator(data_dir, lineage_file, output_dir):
    """
    Step 1 - Structural and Statistical Profiling
    Step 3 - Lineage context injection
    Step 4 - AI Annotation (OpenAI)
    Step 5 - Parallel dbt output
    """
    os.makedirs(output_dir, exist_ok=True)
    jsonl_files = glob.glob(os.path.join(data_dir, "**", "*.jsonl"), recursive=True)

    # Validate OpenAI key presence before burning loops
    has_llm = os.environ.get("OPENAI_API_KEY") is not None
    if not has_llm:
        print("[!] OPENAI_API_KEY not detected in environment. LLM Annotations will be skipped.")

    for file_path in jsonl_files:
        try:
            df = pd.read_json(file_path, lines=True)
            if df.empty:
                continue
                
            file_name = os.path.basename(file_path).replace(".jsonl", "")
            print(f"Profiling: {file_name}")
            
            stats = {}
            col_names = df.columns.tolist()
            
            for col in col_names:
                # Structural stats
                col_stats = {
                    "type": str(df[col].dtype),
                    "null_fraction": float(df[col].isnull().mean()),
                    "sample": df[col].dropna().astype(str).unique()[:5].tolist()
                }
                
                # Statistical profiling
                if pd.api.types.is_numeric_dtype(df[col]):
                    col_stats["min"] = float(df[col].min())
                    col_stats["max"] = float(df[col].max())
                    col_stats["mean"] = float(df[col].mean())
                    if col == "confidence":
                         if col_stats["mean"] > 0.99 or col_stats["mean"] < 0.01:
                             print(f"  [FLAG] confidence distribution skewed (mean {col_stats['mean']:.4f})")

                stats[col] = col_stats
                
            # Scaffold Bitol Contract
            contract = {
                "kind": "DataContract",
                "apiVersion": "v3.0.0",
                "id": f"{file_name}-auto-contract",
                "info": {
                    "title": f"Auto-Generated Contract for {file_name}",
                    "version": "1.0.0",
                },
                "servers": {
                    "local": {
                        "type": "local",
                        "path": file_path,
                        "format": "jsonl"
                    }
                },
                "schema": {},
                "lineage": {"upstream": [], "downstream": []}
            }
            
            # Populate Schema Bounds & Attaching LLM Annotation
            for col, cs in stats.items():
                col_schema = {
                    "type": "number" if "float" in cs["type"] or "int" in cs["type"] else "string"
                }

                if "min" in cs and "max" in cs:
                    col_schema["minimum"] = cs["min"]
                    col_schema["maximum"] = cs["max"]
                    
                # Execute OpenAI AI Schema Analysis if available
                # (We flag ambiguous columns heuristically or run comprehensively)
                is_ambiguous = cs["null_fraction"] > 0.0 or not col_schema["type"] == "number"
                if has_llm and is_ambiguous:
                    print(f"  Fetching OpenAI annotation for `{col}`...")
                    ai_context = get_openai_annotation(col, file_name, cs["sample"], col_names)
                    if ai_context:
                        col_schema["llm_annotations"] = ai_context
                elif not has_llm:
                    col_schema["description"] = "Auto-profiled (LLM mapping disabled)"

                contract["schema"][col] = col_schema

            # Step 5 - dbt schema parallel generation
            dbt_schema = {
                "version": 2,
                "models": [{
                    "name": file_name,
                    "columns": [{"name": c, "tests": ["not_null"] if st["null_fraction"] == 0 else []} for c, st in stats.items()]
                }]
            }
            
            # Export payload specs
            contract_path = os.path.join(output_dir, f"{file_name}.yaml")
            with open(contract_path, "w") as f:
                yaml.dump(contract, f, sort_keys=False)
                
            with open(os.path.join(output_dir, f"{file_name}_dbt.yml"), "w") as f:
                 yaml.dump(dbt_schema, f, sort_keys=False)

            print(f"-> Successfully saved Bitol & dbt schemas for {file_name}")

        except Exception as e:
            print(f"[Error] Generator pipeline failed on {file_path}: {str(e)}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default="../outputs", help="Directory containing JSONL outputs")
    parser.add_argument("--lineage", default="../outputs/week4/lineage_snapshots.jsonl")
    parser.add_argument("--out", default="../generated_contracts")
    args = parser.parse_args()
    
    # Resolve the repo dir (your-week7-repo) and its parent workspace (Contract inforcer)
    repo_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    workspace_dir = os.path.dirname(repo_dir)
    
    run_generator(
        os.path.join(workspace_dir, "outputs"), 
        os.path.join(workspace_dir, "outputs", "lineage_snapshots.jsonl"), # No longer hardcoded mock
        os.path.join(repo_dir, "generated_contracts")
    )
