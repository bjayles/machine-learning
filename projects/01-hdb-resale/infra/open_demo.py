"""Open the deployed demo in your browser, although its address is locked.

The function URL answers only requests signed with this AWS account's credentials, which
a browser can't do. This small server, on your machine only, signs each request with
your AWS session and forwards it:

    aws sso login --profile bjayles-workloads-admin
    AWS_PROFILE=bjayles-workloads-admin uv run python infra/open_demo.py

then open http://127.0.0.1:8001. Stop it with Ctrl+C.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import boto3
import httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

FUNCTION = "hdb-resale-demo"
REGION = "ap-southeast-1"
PORT = 8001
# Seconds to wait for a reply: a cold start takes about 5, a new image's first one 25
TIMEOUT = 60

session = boto3.Session(region_name=REGION)
# The function's address, as Terraform created it
url = (
    session.client("lambda")
    .get_function_url_config(FunctionName=FUNCTION)["FunctionUrl"]
    .rstrip("/")
)


class Forward(BaseHTTPRequestHandler):
    """Sign each request the browser sends, forward it, and return the reply."""

    def do_GET(self) -> None:
        """Forward a page, a file or /form-options."""
        self._forward()

    def do_POST(self) -> None:
        """Forward a request for an estimate."""
        self._forward()

    def _forward(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        headers = {"Content-Type": self.headers.get("Content-Type", "text/plain")}
        # Signed with the session's current credentials, renewed by aws sso login
        request = AWSRequest(self.command, url + self.path, data=body, headers=headers)
        SigV4Auth(session.get_credentials(), "lambda", REGION).add_auth(request)
        try:
            reply = httpx.request(
                self.command,
                url + self.path,
                content=body,
                headers=dict(request.headers),
                timeout=TIMEOUT,
            )
        except httpx.HTTPError as error:
            # Say so in the browser, rather than leaving it without a reply
            self.send_error(502, f"AWS didn't answer ({type(error).__name__})")
            return
        self.send_response(reply.status_code)
        for name in ("Content-Type", "Content-Security-Policy"):
            if name in reply.headers:
                self.send_header(name, reply.headers[name])
        self.end_headers()
        self.wfile.write(reply.content)

    def log_message(self, format: str, *args) -> None:
        """Print the path and status only."""
        print(format % args)


def main() -> None:
    """Check that AWS answers, then serve until stopped."""
    identity = session.client("sts").get_caller_identity()["Arn"].split("/")[-1]
    print(f"Signed in as {identity}. Demo: http://127.0.0.1:{PORT} (Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", PORT), Forward).serve_forever()


if __name__ == "__main__":
    main()
