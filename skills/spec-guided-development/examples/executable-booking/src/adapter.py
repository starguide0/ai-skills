"""Observe actual service state; stdout JSON is the test transport, not proof of observation."""
import json
import sys

from service import reserve


if __name__ == '__main__':
    try:
        response = reserve(json.load(sys.stdin))
        print(json.dumps({'results': {'capacity': response['capacity'], 'accept': response['accepted'],
                                     'remaining': response['stored']['seats'],
                                     'next-state': response['stored']['state']}}))
    except ValueError as error:
        print(json.dumps({'error': str(error)}))
        sys.exit(1)
