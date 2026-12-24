import os
import re
import json
import asyncio
from datetime import datetime
from typing import List, Optional, Dict, Any

import httpx
import pandas as pd
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from supabase import create_client, Client

# Load environment variables from .env file (local dev)
load_dotenv()

GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
GROQ_MODEL = "openai/gpt-oss-20b"

# =====================================================================
# FASTAPI APPLICATION & CORS
# =====================================================================
app = FastAPI(title="Autonomous Vehicle Fault & Diagnostic Engine")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# =====================================================================
# 1. SUPABASE CLOUD DATABASE CONFIGURATION
# =====================================================================
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")

supabase: Optional[Client] = None
try:
    if SUPABASE_URL and SUPABASE_KEY:
        supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
        print("Connected to Supabase Cloud Database.")
    else:
        print("Supabase credentials not found in environment. Running in local-only mode.")
except Exception as e:
    print(f"Supabase connection warning: {e}")

# =====================================================================
# 2. DATASET INGESTION & FALLBACKS
# =====================================================================
EXCEL_FILE = "DTC Code Database.xlsx"
KNOWLEDGE_BASE: Dict[str, Dict[str, Any]] = {}

FALLBACK_KNOWLEDGE_BASE = {
    "P0300": {
        "code": "P0300",
        "fault_name": "Random/Multiple Cylinder Misfire Detected",
        "category": "Powertrain",
        "severity": "HIGH",
        "causes": ["Faulty spark plugs/coils", "Vacuum leak", "Low fuel pressure", "EGR valve stuck open"],
        "actions": ["Inspect spark plugs & coils", "Perform fuel pressure test", "Check vacuum lines"],
        "parts_cost_min": 80.0, "parts_cost_max": 350.0,
        "labor_cost_min": 70.0, "labor_cost_max": 250.0,
        "suggested_parts": "Spark Plugs / Ignition Coils",
        "can_drive": False,
        "driver_directive": "Drive minimally. Unburnt fuel can overheat and destroy the catalytic converter."
    },
    "P0301": {
        "code": "P0301",
        "fault_name": "Cylinder 1 Misfire Detected",
        "category": "Powertrain",
        "severity": "HIGH",
        "causes": ["Faulty Cylinder 1 ignition coil", "Fouled spark plug", "Clogged fuel injector", "Low compression"],
        "actions": ["Swap ignition coil 1 with 2 to isolate", "Replace spark plugs", "Test injector pulse"],
        "parts_cost_min": 60.0, "parts_cost_max": 220.0,
        "labor_cost_min": 40.0, "labor_cost_max": 180.0,
        "suggested_parts": "Ignition Coil / Spark Plug",
        "can_drive": False,
        "driver_directive": "Do not drive under heavy load. Inspect cylinder 1 ignition system immediately."
    },
    "P0171": {
        "code": "P0171",
        "fault_name": "System Too Lean (Bank 1)",
        "category": "Powertrain",
        "severity": "MEDIUM",
        "causes": ["Dirty/faulty MAF sensor", "Intake vacuum leak", "Weak fuel pump", "Clogged fuel filter"],
        "actions": ["Clean MAF sensor", "Smoke test intake for vacuum leaks", "Check fuel trim values on OBD scanner"],
        "parts_cost_min": 40.0, "parts_cost_max": 190.0,
        "labor_cost_min": 40.0, "labor_cost_max": 160.0,
        "suggested_parts": "MAF Sensor / Vacuum Hose",
        "can_drive": True,
        "driver_directive": "Vehicle may be driven gently to repair facility. Avoid aggressive acceleration."
    },
    "P0420": {
        "code": "P0420",
        "fault_name": "Catalyst System Efficiency Below Threshold (Bank 1)",
        "category": "Emissions",
        "severity": "LOW",
        "causes": ["Degraded catalytic converter", "Faulty downstream O2 sensor", "Exhaust leak before catalyst"],
        "actions": ["Inspect exhaust for leaks", "Check O2 sensor live waveforms", "Replace catalytic converter if confirmed"],
        "parts_cost_min": 250.0, "parts_cost_max": 1100.0,
        "labor_cost_min": 150.0, "labor_cost_max": 700.0,
        "suggested_parts": "Catalytic Converter / O2 Sensor",
        "can_drive": True,
        "driver_directive": "Safe for standard driving, but vehicle will fail emissions/inspection tests."
    },
    "B0001": {
        "code": "B0001",
        "fault_name": "Driver Frontal Stage 1 Deployment Control",
        "category": "Body / SRS Airbag",
        "severity": "CRITICAL",
        "causes": ["Faulty clockspring", "Damaged airbag wiring harness", "Defective SRS module"],
        "actions": ["Scan SRS module with dedicated diagnostic tool", "Inspect clockspring continuity", "Do not probe with multimeter directly"],
        "parts_cost_min": 150.0, "parts_cost_max": 500.0,
        "labor_cost_min": 100.0, "labor_cost_max": 400.0,
        "suggested_parts": "Clockspring / SRS Harness",
        "can_drive": False,
        "driver_directive": "SAFETY HAZARD: Airbag deployment system disabled. Do not transport passengers until serviced."
    },
    "C0035": {
        "code": "C0035",
        "fault_name": "Left Front Wheel Speed Sensor Circuit",
        "category": "Chassis / ABS",
        "severity": "MEDIUM",
        "causes": ["Damaged ABS wheel speed sensor", "Broken tone ring", "Wiring harness corroded"],
        "actions": ["Inspect front left wheel sensor wiring", "Check live wheel speed data on scanner", "Clean sensor head"],
        "parts_cost_min": 70.0, "parts_cost_max": 200.0,
        "labor_cost_min": 50.0, "labor_cost_max": 150.0,
        "suggested_parts": "ABS Wheel Speed Sensor",
        "can_drive": True,
        "driver_directive": "Vehicle drives normally under dry conditions, but ABS and Traction Control are offline."
    },
    "U0100": {
        "code": "U0100",
        "fault_name": "Lost Communication with ECM/PCM 'A'",
        "category": "Network / Communication",
        "severity": "CRITICAL",
        "causes": ["CAN bus wiring short/open", "Blown ECM fuse", "Failing main engine control unit", "Corroded chassis ground"],
        "actions": ["Inspect ECM power & ground circuits", "Check 120-ohm CAN bus terminating resistance", "Inspect battery voltage under cranking"],
        "parts_cost_min": 100.0, "parts_cost_max": 700.0,
        "labor_cost_min": 100.0, "labor_cost_max": 500.0,
        "suggested_parts": "ECM Fuse / Wiring Harness",
        "can_drive": False,
        "driver_directive": "Risk of sudden engine shutdown or no-crank. Tow vehicle to an electrical diagnostic specialist."
    }
}

def safe_float(val, default=0.0) -> float:
    if pd.isna(val):
        return default
    try:
        cleaned = str(val).replace("$", "").replace(",", "").strip()
        return float(cleaned)
    except (ValueError, TypeError):
        return default

def load_database():
    global KNOWLEDGE_BASE
    if os.path.exists(EXCEL_FILE):
        try:
            df = pd.read_excel(EXCEL_FILE)
            for _, row in df.iterrows():
                code = str(row.get("dtc_code", "") or row.get("DTC", "") or row.get("Code", "")).strip().upper()
                if not code or code == "NAN":
                    continue

                causes = [
                    str(row.get(f"root_cause_{i}", "")).strip()
                    for i in range(1, 6)
                    if pd.notna(row.get(f"root_cause_{i}")) and str(row.get(f"root_cause_{i}")).strip()
                ]
                if not causes and pd.notna(row.get("Possible Causes")):
                    causes = [c.strip() for c in str(row.get("Possible Causes")).split(";") if c.strip()]

                actions = [
                    str(row.get(f"action_{i}", "")).strip()
                    for i in range(1, 6)
                    if pd.notna(row.get(f"action_{i}")) and str(row.get(f"action_{i}")).strip()
                ]
                if not actions and pd.notna(row.get("Recommended Actions")):
                    actions = [a.strip() for a in str(row.get("Recommended Actions")).split(";") if a.strip()]

                parts_min = safe_float(row.get("parts_cost_min_USD") or row.get("parts_min"), 50.0)
                parts_max = safe_float(row.get("parts_cost_max_USD") or row.get("parts_max"), 150.0)
                labor_min = safe_float(row.get("labor_cost_min_USD") or row.get("labor_min"), 50.0)
                labor_max = safe_float(row.get("labor_cost_max_USD") or row.get("labor_max"), 100.0)

                KNOWLEDGE_BASE[code] = {
                    "code": code,
                    "fault_name": str(row.get("fault_name") or row.get("Description") or f"Diagnostic Fault {code}"),
                    "category": str(row.get("category_name") or row.get("Category") or "Powertrain"),
                    "severity": str(row.get("severity_level") or row.get("Severity") or "MEDIUM").strip().upper(),
                    "can_drive": bool(row.get("can_drive", True)),
                    "driver_directive": str(row.get("driver_directive") or "Inspect vehicle with scan tool."),
                    "parts_cost_min": parts_min,
                    "parts_cost_max": parts_max,
                    "labor_cost_min": labor_min,
                    "labor_cost_max": labor_max,
                    "suggested_parts": str(row.get("parts_description") or "Inspection/Component Replacement"),
                    "causes": causes if causes else ["Sensor or mechanical wear"],
                    "actions": actions if actions else ["Perform bi-directional diagnostic scan"]
                }
            print(f"Loaded {len(KNOWLEDGE_BASE)} codes into memory from {EXCEL_FILE}")
        except Exception as e:
            print(f"Error loading Excel database: {e}. Falling back to internal dictionary.")
            KNOWLEDGE_BASE = FALLBACK_KNOWLEDGE_BASE
    else:
        print(f"Warning: {EXCEL_FILE} not found. Using internal fallback dataset.")
        KNOWLEDGE_BASE = FALLBACK_KNOWLEDGE_BASE

load_database()

# =====================================================================
# 3. GROQ CLOUD LLM BRIDGE
# =====================================================================
async def call_groq(prompt: str, expect_json: bool = False) -> Optional[str]:
    """Queries Groq cloud LLM API."""
    if not GROQ_API_KEY:
        print("GROQ_API_KEY not set. Skipping LLM call.")
        return None

    try:
        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json",
        }
        payload: Dict[str, Any] = {
            "model": GROQ_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
            "max_tokens": 500,
        }
        if expect_json:
            payload["response_format"] = {"type": "json_object"}

        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code == 200:
                return resp.json()["choices"][0]["message"]["content"].strip()
            else:
                print(f"Groq API error {resp.status_code}: {resp.text}")
    except Exception as e:
        print(f"Groq call note: {e}")
    return None

async def infer_unknown_dtc(code: str, make: str, model: str) -> dict:
    prompt = f"""You are a master vehicle diagnostic technician.
Analyze unknown DTC '{code}' for '{make} {model}'.
Return ONLY valid JSON:
{{
  "fault_name": "Standard OBD fault name",
  "category": "Powertrain / Chassis / Body / Network",
  "severity": "CRITICAL / HIGH / MEDIUM / LOW",
  "causes": ["Cause 1", "Cause 2"],
  "actions": ["Action 1", "Action 2"],
  "parts_min": 60, "parts_max": 200,
  "labor_min": 50, "labor_max": 150,
  "can_drive": true,
  "driver_directive": "Drive instructions"
}}"""
    res = await call_groq(prompt, expect_json=True)
    if res:
        try:
            cleaned = re.sub(r"^```json\s*|\s*```$", "", res.strip(), flags=re.MULTILINE)
            d = json.loads(cleaned)
            return {
                "code": code,
                "fault_name": d.get("fault_name", f"Diagnostic Code {code}"),
                "category": d.get("category", "General"),
                "severity": str(d.get("severity", "MEDIUM")).upper(),
                "causes": d.get("causes", ["Circuit irregularity"]),
                "actions": d.get("actions", ["Run OBD-II diagnostics"]),
                "parts_cost_min": float(d.get("parts_min", 50)),
                "parts_cost_max": float(d.get("parts_max", 150)),
                "labor_cost_min": float(d.get("labor_min", 50)),
                "labor_cost_max": float(d.get("labor_max", 100)),
                "suggested_parts": "Component Inspection",
                "can_drive": bool(d.get("can_drive", True)),
                "driver_directive": d.get("driver_directive", "Inspect at workshop.")
            }
        except Exception:
            pass

    return {
        "code": code,
        "fault_name": f"Fault Code {code}",
        "category": "General Network",
        "severity": "MEDIUM",
        "causes": ["Sensor circuit failure"],
        "actions": ["Inspect circuit wiring and power supply"],
        "parts_cost_min": 50.0, "parts_cost_max": 150.0,
        "labor_cost_min": 50.0, "labor_cost_max": 100.0,
        "suggested_parts": "Diagnostic Inspection",
        "can_drive": True,
        "driver_directive": "Check with diagnostic scan tool."
    }

# =====================================================================
# 4. CLOUD & LOCAL HISTORY TRACKING (EXACT SQL SCHEMA SYNC)
# =====================================================================
LOCAL_HISTORY_STORE: Dict[str, List[Dict[str, Any]]] = {}

def track_history(vehicle_id: str, make: str, model: str, dtcs: List[str], symptoms: str) -> dict:
    norm_vid = f"{make.strip().upper()} {model.strip().upper()}".strip()
    if not norm_vid:
        norm_vid = vehicle_id.strip().upper()

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    history_report = {}

    past_local = LOCAL_HISTORY_STORE.get(norm_vid, [])
    cloud_records = []

    # 1. Fetch past scan records from Supabase
    if supabase:
        try:
            res = supabase.table("vehicle_history_logs")\
                .select("*")\
                .eq("vehicle_id", norm_vid)\
                .execute()
            if res.data:
                cloud_records = res.data
        except Exception as e:
            print(f"Supabase History Query Warning: {e}")

    # 2. Check recurrence per DTC
    for code in dtcs:
        clean_code = code.strip().upper()
        seen_before = False
        occurrences = 1
        last_seen = None

        # Check local memory
        local_matches = [s for s in past_local if clean_code in s.get("dtcs", [])]
        if local_matches:
            seen_before = True
            occurrences = len(local_matches) + 1
            last_seen = local_matches[-1].get("timestamp")

        # Check cloud records (searches the PostgreSQL text[] array)
        if cloud_records:
            cloud_matches = []
            for row in cloud_records:
                row_dtcs = row.get("dtcs") or []
                if isinstance(row_dtcs, list) and clean_code in [str(x).upper() for x in row_dtcs]:
                    cloud_matches.append(row)

            if cloud_matches:
                seen_before = True
                occurrences = max(occurrences, len(cloud_matches) + 1)
                last_record = cloud_matches[-1]
                last_seen = last_record.get("created_at")

        history_report[clean_code] = {
            "seen_before": seen_before,
            "occurrences": occurrences,
            "last_recorded": str(last_seen) if last_seen else "First scan"
        }

    # 3. Insert new log row matching exact SQL table schema
    if supabase:
        try:
            supabase.table("vehicle_history_logs").insert({
                "vehicle_id": norm_vid,
                "dtcs": [c.strip().upper() for c in dtcs],
                "top_severity": "MEDIUM",
                "diagnoses_json": {"symptoms": symptoms, "dtcs": dtcs},
                "llm_summary": f"Scan for {make} {model} with DTCs: {', '.join(dtcs)}"
            }).execute()
        except Exception as e:
            print(f"Supabase History Insert Warning: {e}")

    # 4. Save to local in-memory store
    if norm_vid not in LOCAL_HISTORY_STORE:
        LOCAL_HISTORY_STORE[norm_vid] = []
    LOCAL_HISTORY_STORE[norm_vid].append({
        "timestamp": now_str,
        "dtcs": [c.strip().upper() for c in dtcs]
    })

    return history_report

# =====================================================================
# 5. DYNAMIC SEVERITY SCORING (1 to 10 Scale)
# =====================================================================
def calculate_dynamic_severity(data: dict, history: dict, symptoms: str, related_dtc_count: int) -> dict:
    severity = data.get("severity", "MEDIUM").upper()
    base_scores = {"CRITICAL": 5, "HIGH": 4, "MEDIUM": 3, "LOW": 2, "UNKNOWN": 1}
    score = base_scores.get(severity, 2)
    factors = []

    occurrences = history.get("occurrences", 1)
    if occurrences >= 4:
        score += 2
        factors.append("Frequently recurring fault (+2)")
    elif occurrences >= 2:
        score += 1
        factors.append("Recurring fault (+1)")

    if not data.get("can_drive", True):
        score += 2
        factors.append("Vehicle should not be driven (+2)")

    symptom_text = (symptoms.lower() if symptoms else "")
    severe_symptoms = [
        "shaking", "smoke", "fire", "overheat", "overheating",
        "brake", "stall", "stalls", "loss of power", "engine shaking",
        "no start", "not starting", "burning smell"
    ]
    matches = [s for s in severe_symptoms if s in symptom_text]
    if len(matches) >= 2:
        score += 2
        factors.append("Multiple serious symptoms detected (+2)")
    elif len(matches) == 1:
        score += 1
        factors.append(f"Serious symptom detected ({matches[0]}) (+1)")

    if related_dtc_count >= 3:
        score += 2
        factors.append("Multiple related DTCs (+2)")
    elif related_dtc_count >= 1:
        score += 1
        factors.append("Related DTC detected (+1)")

    score = min(score, 10)
    if score >= 9:
        risk_level = "CRITICAL"
    elif score >= 7:
        risk_level = "HIGH"
    elif score >= 4:
        risk_level = "MEDIUM"
    else:
        risk_level = "LOW"

    return {"risk_score": score, "risk_level": risk_level, "factors": factors}

# =====================================================================
# 6. MULTI-DTC ROOT CAUSE CORRELATION ENGINE
# =====================================================================
def normalize_words(text: str) -> set:
    if not text:
        return set()
    words = re.findall(r"[a-zA-Z]{4,}", text.lower())
    stop_words = {"fault", "sensor", "circuit", "system", "engine", "control", "module", "vehicle", "problem", "failure", "detected", "possible", "cause"}
    return {w for w in words if w not in stop_words}

def correlate_dtcs(diagnoses: list) -> dict:
    if len(diagnoses) <= 1:
        return {
            "correlated": False,
            "related_codes": [],
            "common_categories": [],
            "common_cause_terms": [],
            "root_cause_interpretation": "Single DTC present. Multi-DTC correlation not required."
        }

    category_groups = {}
    for d in diagnoses:
        cat = d.get("category", "Unknown")
        category_groups.setdefault(cat, []).append(d["code"])

    common_categories = [{"category": c, "codes": codes} for c, codes in category_groups.items() if len(codes) >= 2]

    cause_sets = []
    for d in diagnoses:
        words = set()
        for cause in d.get("possible_causes", []):
            words.update(normalize_words(cause))
        cause_sets.append(words)

    common_cause_terms = list(set.intersection(*cause_sets)) if cause_sets else []

    related_codes = set()
    for group in common_categories:
        for code in group["codes"]:
            related_codes.add(code)

    interpretations = []
    if common_categories:
        for group in common_categories:
            interpretations.append(f"DTCs {', '.join(group['codes'])} share the system ({group['category']}).")

    if common_cause_terms:
        interpretations.append(f"Shared root-cause terms: {', '.join(common_cause_terms[:5])}.")

    correlated = len(interpretations) > 0
    root_cause_interpretation = " ".join(interpretations) if correlated else "No direct common root cause found. Diagnose items individually."

    return {
        "correlated": correlated,
        "related_codes": list(related_codes),
        "common_categories": common_categories,
        "common_cause_terms": common_cause_terms[:10],
        "root_cause_interpretation": root_cause_interpretation
    }

# =====================================================================
# 7. AI-SYNTHESIS BRIEFING GENERATOR
# =====================================================================
async def build_synthesis(vehicle_label: str, symptoms: str, diagnoses: list, total_costs: dict, correlation: dict) -> str:
    if not diagnoses:
        return "No diagnostic trouble codes detected."

    codes_summary = "\n".join([
        f"- {d['code']} ({d['fault_name']}): Severity {d['severity']}, Dynamic Score {d.get('risk_score')}/10"
        for d in diagnoses
    ])

    prompt = f"""You are a master vehicle diagnostic strategist.
Vehicle: {vehicle_label}
Driver Symptoms: "{symptoms}"
Active DTCs:
{codes_summary}
Multi-DTC Correlation: {correlation.get('root_cause_interpretation')}
Estimated Cost: ${total_costs['grand_total_min']:.0f} - ${total_costs['grand_total_max']:.0f}

Provide a concise 3-bullet-point briefing:
• What is happening: (Correlate DTCs with driver symptoms)
• Is it safe to drive?: (Clear yes/no directive with mechanical reasoning)
• What to do next & budget: (First priority inspection step and cost bounds)
"""
    ai_resp = await call_groq(prompt)
    if ai_resp:
        return ai_resp

    top = diagnoses[0]
    return (
        f"• What is happening: Primary issue detected is {top['fault_name']} ({top['code']}).\n"
        f"• Is it safe to drive?: {'Vehicle may be driven cautiously.' if top.get('can_drive', True) else 'DO NOT DRIVE until inspected.'}\n"
        f"• What to do next & budget: Estimated total cost is ${total_costs['grand_total_min']:.0f} – ${total_costs['grand_total_max']:.0f}."
    )

# =====================================================================
# 8. API MODELS & ROUTES
# =====================================================================
class DiagnosticRequest(BaseModel):
    make: Optional[str] = "Generic"
    model: Optional[str] = "Vehicle"
    dtcs: List[str]
    symptoms: Optional[str] = ""

@app.get("/")
def read_root():
    return {"status": "online", "system": "Autonomous Vehicle Fault & Diagnostic Engine"}

@app.post("/diagnose")
async def diagnose(req: DiagnosticRequest):
    seen = set()
    clean_dtcs = []
    for d in req.dtcs:
        code = d.strip().upper().replace(",", "").replace(".", "")
        if code and code not in seen:
            clean_dtcs.append(code)
            seen.add(code)

    if not clean_dtcs:
        raise HTTPException(status_code=400, detail="No DTC codes provided.")

    vehicle_id = f"{req.make} {req.model}".strip()
    history_report = track_history(vehicle_id, req.make or "", req.model or "", clean_dtcs, req.symptoms or "")

    diagnoses = []
    tot_parts_min, tot_parts_max = 0.0, 0.0
    tot_labor_min, tot_labor_max = 0.0, 0.0

    for code in clean_dtcs:
        if code in KNOWLEDGE_BASE:
            data = dict(KNOWLEDGE_BASE[code])
            source = "Dataset (Excel)"
        else:
            data = await infer_unknown_dtc(code, req.make or "", req.model or "")
            source = "LLM Dynamic Inference"

        tot_parts_min += data["parts_cost_min"]
        tot_parts_max += data["parts_cost_max"]
        tot_labor_min += data["labor_cost_min"]
        tot_labor_max += data["labor_cost_max"]

        diagnoses.append({
            "code": data["code"],
            "source": source,
            "category": data["category"],
            "fault_name": data["fault_name"],
            "severity": data["severity"],
            "can_drive": data["can_drive"],
            "driver_directive": data["driver_directive"],
            "estimated_cost": f"${data['parts_cost_min'] + data['labor_cost_min']:.0f} – ${data['parts_cost_max'] + data['labor_cost_max']:.0f}",
            "suggested_repair": data["suggested_parts"],
            "possible_causes": data["causes"],
            "recommended_actions": data["actions"],
            "history": history_report.get(code, {})
        })

    correlation = correlate_dtcs(diagnoses)

    for diag in diagnoses:
        related_codes = correlation.get("related_codes", [])
        related_count = sum(1 for c in related_codes if c != diag["code"])

        dynamic_score = calculate_dynamic_severity(
            diag, diag.get("history", {}), req.symptoms or "", related_count
        )
        diag["risk_score"] = dynamic_score["risk_score"]
        diag["risk_level"] = dynamic_score["risk_level"]
        diag["risk_factors"] = dynamic_score["factors"]
        diag["related_dtc_count"] = related_count
        diag["related_dtcs"] = [c for c in related_codes if c != diag["code"]]

    # Sort descending by calculated dynamic risk score
    diagnoses.sort(key=lambda x: x.get("risk_score", 0), reverse=True)
    for idx, item in enumerate(diagnoses, start=1):
        item["priority_rank"] = idx

    cost_summary = {
        "parts_min": round(tot_parts_min),
        "parts_max": round(tot_parts_max),
        "labor_min": round(tot_labor_min),
        "labor_max": round(tot_labor_max),
        "grand_total_min": round(tot_parts_min + tot_labor_min),
        "grand_total_max": round(tot_parts_max + tot_labor_max)
    }

    ai_synthesis = await build_synthesis(vehicle_id, req.symptoms or "", diagnoses, cost_summary, correlation)

    return {
        "vehicle": {"make": req.make, "model": req.model},
        "symptoms": req.symptoms,
        "cost_summary": cost_summary,
        "diagnoses": diagnoses,
        "multi_dtc_correlation": correlation,
        "combined_summary": {
            "most_critical_code": diagnoses[0]["code"] if diagnoses else None,
            "highest_risk_score": diagnoses[0]["risk_score"] if diagnoses else 0,
            "risk_level": diagnoses[0]["risk_level"] if diagnoses else "UNKNOWN",
            "priority_order": [d["code"] for d in diagnoses],
            "ai_interpretation": ai_synthesis
        }
    }

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
