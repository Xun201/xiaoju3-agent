import asyncio, json, os, sys
sys.path.insert(0, r"F:\Orangepi_number3\_dev\relay")
from server import RelayServer

# Test 1: devices.json persistence
srv = RelayServer(master_secret=b'test', require_auth=False)

def test():
    # Register first device (like PC)
    srv._devices_update_online('test_account', 'PC-001', 'PC', '192.168.31.190')
    srv._devices_update_online('test_account', 'Phone-001', 'Phone', '10.0.0.5')
    
    # Check saved
    with open('devices.json', 'r', encoding='utf-8') as f:
        saved = json.load(f)
    print('=== devices.json content ===')
    print(json.dumps(saved, ensure_ascii=False, indent=2))
    print()
    print('device count:', len(saved.get('devices', {})))
    print('PC-001 last_seen:', saved['devices'].get('PC-001', {}).get('last_seen'))
    print('Phone-001 last_ip:', saved['devices'].get('Phone-001', {}).get('last_ip'))
    print()
    
    # Test 2: load after restart with corrupt file
    # Write a corrupt file first
    with open('devices.json', 'w', encoding='utf-8') as f:
        f.write('NOT VALID JSON {{{')
    srv2 = RelayServer(master_secret=b'test', require_auth=False)
    # Reload - should start with empty
    print('After corrupt file load, device count:', len(srv2.devices))
    if len(srv2.devices) == 0:
        print('TEST 2: Corrupt file -> empty set: PASSED')
    else:
        print('TEST 2: FAILED')
    
    # Test 3: load valid file from previous run
    with open('devices.json', 'w', encoding='utf-8') as f:
        json.dump(saved, f)
    srv3 = RelayServer(master_secret=b'test', require_auth=False)
    print('After valid reload, device count:', len(srv3.devices))
    if len(srv3.devices) == 2:
        print('TEST 3: After valid reload PASSED')
    else:
        print('TEST 3: FAILED')
    
    # Test 4: devices_update_offline
    srv._devices_update_offline('PC-001')
    print('After offline update, PC-001 last_seen updated')
    # Reload and check
    with open('devices.json', 'r', encoding='utf-8') as f:
        saved2 = json.load(f)
    print('PC-001 last_seen after offline:', saved2['devices']['PC-001']['last_seen'])
    
    # Cleanup
    os.remove('devices.json')
    print()
    print('All tests done.')

test()
