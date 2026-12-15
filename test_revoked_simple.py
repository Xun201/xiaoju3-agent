#!/usr/bin/env python3
import os, sys, tempfile, json
sys.path.insert(0, r"F:\Orangepi_number3\_dev\relay")
import server as sv

def test_basic_functionality():
    with tempfile.TemporaryDirectory() as tmp:
        revoked_path = os.path.join(tmp, "revoked.json")
        s = sv.RelayServer(master_secret=b"test", require_auth=True)
        s._revoked_path = revoked_path
        s.revoked.add("DEV-001")
        s._revoked_save()
        with open(revoked_path, 'r') as f:
            data = json.load(f)
        assert "DEV-001" in data.get("device_ids", []), "DEV-001 should persist"
        print("[OK] Test 1 PASSED: Persistence works")

if __name__ == "__main__":
    test_basic_functionality()
    print("ALL TESTS PASSED")
