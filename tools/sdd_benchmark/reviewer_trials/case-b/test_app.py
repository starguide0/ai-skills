from app import update
def test_editor():
    assert update("editor", "new") == "new"
