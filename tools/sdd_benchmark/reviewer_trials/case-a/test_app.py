from app import receive
def test_repeat():
    seen=set()
    assert receive(10, seen, 2, "a") == 12
    assert receive(12, seen, 2, "a") == 12
def test_no_key():
    seen=set()
    assert receive(receive(10, seen, 2), seen, 2) == 14
