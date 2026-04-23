from dock_manager.security import hash_password, verify_password


def test_password_hash_roundtrip():
    raw = "supersecret123"
    hashed = hash_password(raw)
    assert hashed != raw
    assert verify_password(raw, hashed)
