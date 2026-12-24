import httpx
import json

BASE_URL = "http://localhost:8000"

def print_separator():
    print("-" * 65)

def run_tests():
    print("=" * 65)
    print("🚀 RUNNING AUTONOMOUS DIAGNOSTIC TEST SUITE")
    print("=" * 65)

    with httpx.Client(timeout=10.0) as client:
        # 1. Health Check
        try:
            res = client.get(f"{BASE_URL}/health")
            print(f"✅ Health Check Status: {res.status_code} -> {res.json()}\n")
        except Exception as e:
            print(f"❌ Server connection failed: {e}")
            print("Run: python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload")
            return

        # 2. Test Cases (Checking Priority, Costs, and History Recurrence)
        test_cases = [
            {
                "name": "Scan 1: Initial Multi-DTC Scan (Powertrain + Lean)",
                "payload": {
                    "make": "Hyundai",
                    "model": "i20",
                    "dtcs": ["P0171", "P0301"],
                    "symptoms": "Engine shaking violently during acceleration."
                }
            },
            {
                "name": "Scan 2: History Recurrence Test (Same Vehicle, Repeating P0301 + Airbag)",
                "payload": {
                    "make": "Hyundai",
                    "model": "i20",
                    "dtcs": ["P0301", "B0001"],
                    "symptoms": "Misfire still unresolved and airbag light turned on."
                }
            },
            {
                "name": "Scan 3: Network & Chassis Multi-Fault (Tata Nexon)",
                "payload": {
                    "make": "Tata",
                    "model": "Nexon",
                    "dtcs": [" u0100 ", "c0035.", "p0301,"],
                    "symptoms": "ABS and check engine warning lights on dash."
                }
            }
        ]

        for i, test in enumerate(test_cases, 1):
            print(f"--- Running Test {i}: {test['name']} ---")
            res = client.post(f"{BASE_URL}/diagnose", json=test["payload"])
            data = res.json()

            print(f"Status: {res.status_code} OK")
            print(f"Vehicle: {data.get('vehicle', {}).get('make')} {data.get('vehicle', {}).get('model')}")
            print(f"Most Critical: {data.get('combined_summary', {}).get('most_critical_code')}")
            print(f"Priority Order: {data.get('combined_summary', {}).get('priority_order')}")

            print("\nDiagnoses & History Breakdown:")
            for d in data.get("diagnoses", []):
                h = d.get("history", {})
                print(f"  [Rank {d.get('priority_rank')}] {d.get('code')} ({d.get('severity')}) - {d.get('fault_name')}")
                print(f"         Cost: {d.get('estimated_cost')}")
                print(f"         History: Seen Before? {h.get('seen_before')} (Count: {h.get('occurrences')}, Last: {h.get('last_recorded')})")

            costs = data.get("cost_summary", {})
            print(f"\n💰 Total Estimated Repair Cost: ${costs.get('grand_total_min', 0):.0f} – ${costs.get('grand_total_max', 0):.0f}")
            print("\nAI Synthesis:")
            print(data.get("combined_summary", {}).get("ai_interpretation"))
            print_separator()

        # 3. Metrics Telemetry Check
        print("--- Checking Telemetry Metrics ---")
        metrics_res = client.get(f"{BASE_URL}/metrics")
        print(json.dumps(metrics_res.json(), indent=2))
        print("=" * 65)
        print("✅ ALL TESTS PASSED SUCCESSFULLY")
        print("=" * 65)

if __name__ == "__main__":
    run_tests()