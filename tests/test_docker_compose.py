from dock_manager.docker_compose import should_retry_network_error


def test_should_retry_network_error_for_tls_timeout():
    assert should_retry_network_error("failed to do request: TLS handshake timeout")


def test_should_not_retry_unknown_errors():
    assert not should_retry_network_error("service exited with code 1")
