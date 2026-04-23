from dock_manager.ports import PortAllocator


class DummyDB:
    pass


def test_allocate_quad_skips_reserved_and_picks_first_free(monkeypatch):
    allocator = PortAllocator(DummyDB(), "127.0.0.1", 18000, 18010)
    monkeypatch.setattr(allocator, "_reserved", lambda: {18000, 18001, 18002})
    monkeypatch.setattr("dock_manager.ports.is_port_free", lambda host, port: port not in {18003})

    gateway, db_port, pooler_port, https_port = allocator.allocate_quad()
    assert gateway == 18004
    assert db_port == 18005
    assert pooler_port == 18006
    assert https_port == 18007
