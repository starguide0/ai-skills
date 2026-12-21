def receive(stock, seen, qty, event_id=None):
    if event_id is not None and event_id in seen:
        return stock
    if event_id is not None:
        seen.add(event_id)
    return stock + qty
