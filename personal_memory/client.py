import argparse
import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen


class Client:
    def __init__(self, url, token):
        self.url = url.rstrip("/")
        self.token = token

    def request(self, method, path, body=None):
        headers = {"Authorization": f"Bearer {self.token}"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode()
            headers["Content-Type"] = "application/json"
        request = Request(self.url + path, data=data, headers=headers, method=method)
        with urlopen(request, timeout=10) as response:
            return json.load(response)


def main():
    parser = argparse.ArgumentParser(description="Send a request to the local memory service.")
    parser.add_argument("method", choices=("GET", "POST", "PATCH", "DELETE"))
    parser.add_argument("path")
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--json", metavar="BODY")
    parser.add_argument("--token-env", default="MEMORY_TOKEN")
    args = parser.parse_args()
    token = os.environ.get(args.token_env)
    if not token:
        parser.error(f"{args.token_env} is not set")
    try:
        body = json.loads(args.json) if args.json is not None else None
    except ValueError as error:
        parser.error(str(error))
    try:
        result = Client(args.url, token).request(args.method, args.path, body)
    except HTTPError as error:
        with error:
            raise SystemExit(f"HTTP {error.code}: {error.read().decode('utf-8', errors='replace')}") from None
    except OSError as error:
        raise SystemExit(str(error)) from None
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
