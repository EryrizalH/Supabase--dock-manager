from dock_manager.docker_compose import should_retry_network_error, should_retry_unhealthy_dependency


def test_should_retry_network_error_for_tls_timeout():
    assert should_retry_network_error("failed to do request: TLS handshake timeout")


def test_should_not_retry_unknown_errors():
    assert not should_retry_network_error("service exited with code 1")


def test_should_retry_unhealthy_dependency_error():
    assert should_retry_unhealthy_dependency("dependency failed to start: container analytics is unhealthy")


def test_should_not_retry_other_dependency_errors():
    assert not should_retry_unhealthy_dependency("dependency failed to start: no such container")
