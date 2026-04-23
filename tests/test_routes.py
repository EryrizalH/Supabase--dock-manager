from starlette.routing import Match

from dock_manager.main import app


def first_post_endpoint(path: str) -> str | None:
    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": [],
        "query_string": b"",
    }
    for route in app.routes:
        match, _ = route.matches(scope)
        if match == Match.FULL:
            return route.endpoint.__name__
    return None


def test_delete_route_matches_delete_handler_before_generic_action():
    assert first_post_endpoint("/instances/1/delete") == "instance_delete"


def test_start_route_matches_generic_action_handler():
    assert first_post_endpoint("/instances/1/start") == "instance_action"
