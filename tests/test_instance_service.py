from dock_manager.instance_service import slugify


def test_slugify_basic():
    assert slugify("Acme Prod 01") == "acme-prod-01"


def test_slugify_empty():
    assert slugify("___") == "instance"
