from ledger import record
def charge(amount, fee):
    record(amount, fee)
    return amount + fee
