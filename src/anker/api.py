"""Authenticated loopback HTTP adapter for DeviceService."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import secrets

from PIL import Image

from .config import state_dir
from .service import DeviceService, DeviceVerificationError


class ApiError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def load_token(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / "api-token"
    if not path.exists():
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as output:
            output.write(secrets.token_urlsafe(32))
    return path.read_text().strip()


class Handler(BaseHTTPRequestHandler):
    server_version = "AnkerDeviceAPI/0.1"

    def log_message(self, fmt, *args):
        print(f'{self.command} {self.path.split("?")[0]}', flush=True)

    def respond(self, code, body, content_type="application/json"):
        if content_type == "application/json":
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def authorize(self):
        hosts = {
            f"127.0.0.1:{self.server.server_port}",
            f"localhost:{self.server.server_port}",
        }
        if self.headers.get("Host") not in hosts or self.headers.get("Origin"):
            raise ApiError(403, "Use a local program to call this API")
        received = self.headers.get("Authorization", "")
        if not secrets.compare_digest(received, "Bearer " + self.server.api_token):
            raise ApiError(401, "A local API token is required")

    def body(self, maximum=65520):
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ApiError(400, "Invalid body length")
        if not 0 < size <= maximum:
            raise ApiError(413, f"Body must contain 1..{maximum} bytes")
        self.connection.settimeout(15)
        body = self.rfile.read(size)
        if len(body) != size:
            raise ApiError(400, "Incomplete request body")
        return body

    def object(self):
        try:
            value = json.loads(self.body(4096))
        except ValueError:
            raise ApiError(400, "Expected a JSON object")
        if not isinstance(value, dict):
            raise ApiError(400, "Expected a JSON object")
        return value

    def dispatch(self):
        self.authorize()
        path = self.path
        if (self.command, path) == ("GET", "/v1/health"):
            return self.respond(200, {
                "ok": True, "transport": "usb-cdc", "vid": "291a", "pid": "010c",
                "processId": os.getpid(),
            })
        service = self.server.service
        if self.command == "GET" and path == "/v1/device":
            return self.respond(200, service.status())
        if self.command == "GET" and path == "/v1/screensaver":
            info = service.status()
            return self.respond(200, {key: info[key] for key in ("screen", "current", "carousel")})
        if self.command == "GET" and path == "/v1/screensaver/image":
            return self.respond(200, service.image(), "image/jpeg")
        if self.command == "PUT" and path == "/v1/screensaver/image":
            if self.headers.get("Content-Type", "").split(";")[0] != "image/jpeg":
                raise ApiError(415, "Expected image/jpeg")
            raw = self.body()
            try:
                with Image.open(io.BytesIO(raw)) as image:
                    if image.format != "JPEG" or image.size != (320, 240) or image.mode != "RGB":
                        raise ApiError(400, "Use a 320x240 RGB baseline JPEG")
                    image.verify()
            except OSError:
                raise ApiError(400, "Use a valid baseline JPEG")
            return self.respond(200, service.put_image(raw))
        if self.command == "DELETE" and path == "/v1/screensaver/image":
            data = self.object()
            value = data.get("crc16")
            if type(value) is not int or not 1 <= value <= 65535:
                raise ApiError(400, "crc16 must be an integer from 1 to 65535")
            return self.respond(200, service.delete_image(value))
        if self.command == "PUT" and path == "/v1/screensaver/enabled":
            data = self.object()
            if type(data.get("enabled")) is not bool:
                raise ApiError(400, "enabled must be true or false")
            return self.respond(200, service.enable(data["enabled"]))
        if self.command == "POST" and path == "/v1/screensaver/select":
            data = self.object()
            value = data.get("crc16")
            if type(value) is not int or not 1 <= value <= 65535:
                raise ApiError(400, "crc16 must be an integer from 1 to 65535")
            return self.respond(200, service.select(value))
        raise ApiError(404, "Unknown API route")

    def handle_api(self):
        try:
            self.dispatch()
        except ApiError as error:
            self.respond(error.code, {"error": str(error)})
        except ValueError as error:
            self.respond(400, {"error": str(error)})
        except TimeoutError as error:
            self.respond(504, {"error": str(error)})
        except DeviceVerificationError as error:
            self.respond(502, {"error": str(error)})
        except RuntimeError as error:
            self.respond(409, {"error": str(error)})
        except Exception as error:
            self.respond(502, {"error": str(error)})

    do_GET = handle_api
    do_PUT = handle_api
    do_POST = handle_api
    do_DELETE = handle_api


def make_server(port=38471, directory=None, service=None):
    directory = Path(directory) if directory is not None else state_dir()
    auth = load_token(directory)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.api_token = auth
    server.service = service if service is not None else DeviceService()
    metadata = {"url": f"http://127.0.0.1:{server.server_port}", "pid": os.getpid()}
    (directory / "server.json").write_text(json.dumps(metadata, indent=2))
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=38471)
    args = parser.parse_args()
    server = make_server(args.port)
    print(f"http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
