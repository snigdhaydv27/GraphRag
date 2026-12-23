"""Rebuild human-specified HTTPX targets and an opaque cross-module fixture."""

import ast
import json
import random
from pathlib import Path

HERE = Path(__file__).parent
PUBLIC = """How does the top level request delegate to the synchronous client?|_api.request _client.Client.request
Where are redirect headers built and sensitive values hidden in logs?|_client.BaseClient._redirect_headers _models._obfuscate_sensitive_headers
How does request building merge base URLs and join URL paths?|_client.BaseClient._merge_url _urls.URL.join
How are JSON payloads encoded and attached to Request objects?|_content.encode_json _models.Request.__init__
How do response status checks create HTTPStatusError?|_models.Response.raise_for_status _exceptions.HTTPStatusError
How is a basic auth header prepared from client credentials?|_client.BaseClient._build_auth _auth.BasicAuth._build_auth_header
Which code loads environment proxies and builds the proxy map?|_utils.get_environment_proxies _client.BaseClient._get_proxy_map
How are timeouts serialized into request extensions?|_config.Timeout.as_dict _client.BaseClient._set_timeout
Where is a gzip stream decoded when iterating response bytes?|_decoders.GZipDecoder.decode _models.Response.iter_bytes
Which code maps httpcore failures into HTTPX transport errors?|_transports.default.map_httpcore_exceptions _exceptions.TransportError
How does multipart encoding calculate content length?|_content.encode_multipart_data _multipart.MultipartStream.get_content_length
How are async streams closed and elapsed time recorded?|_client.BoundAsyncStream.aclose _models.Response.aclose
Where are response lines split for synchronous iteration?|_models.Response.iter_lines _decoders.LineDecoder.decode
How are Host headers prepared and URL authorities represented?|_models.Request._prepare _urlparse.ParseResult.authority
How does URL construction normalize the port?|_urls.URL.__init__ _urlparse.normalize_port
How do clients match URL patterns to transports?|_client.Client._transport_for_url _utils.URLPattern.matches
Which parts build SSL contexts for the synchronous HTTP transport?|_config.create_ssl_context _transports.default.HTTPTransport.__init__
How does async dispatch invoke the ASGI application?|_client.AsyncClient._send_single_request _transports.asgi.ASGITransport.handle_async_request
Where does synchronous dispatch invoke WSGI?|_client.Client._send_single_request _transports.wsgi.WSGITransport.handle_request
How are duplicate cookie names handled by the cookie jar?|_models.Cookies.get _exceptions.CookieConflict
How does response text iteration decode bytes into characters?|_models.Response.iter_text _decoders.TextDecoder.decode
How is reason phrase lookup implemented for a response?|_models.Response.reason_phrase _status_codes.codes.get_reason_phrase
What checks determine whether a response is a redirect?|_models.Response.is_redirect _status_codes.codes.is_redirect
Where does request encoding handle form data?|_models.Request.__init__ _content.encode_urlencoded_data
Where are proxy authentication credentials converted to bytes?|_config.Proxy.raw_auth _utils.to_bytes
How does POST call the generic request interface and build a client request?|_api.post _client.BaseClient.build_request
Which methods implement GET on the public and async interfaces?|_api.get _client.AsyncClient.get
Where do sync streams and byte streams define iteration?|_types.SyncByteStream.__iter__ _content.ByteStream.__iter__
How does async response streaming split chunks?|_models.Response.aiter_bytes _decoders.ByteChunker.decode
How is consumed stream reuse reported for iterators?|_content.IteratorByteStream.__iter__ _exceptions.StreamConsumed
What prevents reading a response before the stream is loaded?|_models.Response.content _exceptions.ResponseNotRead
Where is a closed raw response stream rejected?|_models.Response.iter_raw _exceptions.StreamClosed
How does client request authentication run the synchronous auth flow?|_client.Client._send_handling_auth _auth.Auth.sync_auth_flow
How does async client auth iterate challenges?|_client.AsyncClient._send_handling_auth _auth.Auth.async_auth_flow
How does the redirect loop enforce maximum redirects?|_client.Client._send_handling_redirects _exceptions.TooManyRedirects
Where does the client merge query parameters using QueryParams?|_client.BaseClient._merge_queryparams _urls.QueryParams.merge
How are query values converted from primitive types?|_urls.QueryParams.__init__ _utils.primitive_value_to_str
What computes upload file lengths for multipart fields?|_multipart.FileField.get_length _utils.peek_filelike_length
How do response objects encode HTML content?|_models.Response.__init__ _content.encode_html
Where does the response encoding pipeline decode deflate?|_models.Response._get_content_decoder _decoders.DeflateDecoder.decode
What creates async transport TLS state?|_transports.default.AsyncHTTPTransport.__init__ _config.create_ssl_context
How does the mock transport consume async request content?|_transports.mock.MockTransport.handle_async_request _models.Request.aread
Where are invalid URL paths validated and the error defined?|_urlparse.validate_path _exceptions.InvalidURL
Where does the command line stream downloads from the client?|_main.download_response _client.Client.stream
What is the public streaming context manager and the sync client equivalent?|_api.stream _client.Client.stream"""
NEGATIVE = [
    "migrate PostgreSQL tables",
    "render React components",
    "calculate payroll tax",
    "train a language model",
    "authenticate with WebAuthn",
    "compile Vulkan shaders",
    "schedule Kubernetes pods",
    "process Stripe refunds",
    "validate Ethereum blocks",
    "resize JPEG thumbnails",
    "generate PDF invoices",
    "transcode H264 video",
    "run Redis Lua scripts",
    "publish Kafka events",
    "send SMTP messages",
]


def write(name, rows):
    (HERE / (name + ".jsonl")).write_text(
        "".join(json.dumps(dict(question=q, gold=g)) + "\n" for q, g in rows),
        encoding="utf8",
    )


def public(root):
    loc = {}

    def walk(node, prefix, path):
        for n in node.body:
            if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                key = prefix + "." + n.name
                loc[key] = [path, n.lineno]
                walk(n, key, path)

    for f in (root / "httpx").rglob("*.py"):
        walk(
            ast.parse(f.read_bytes()),
            ".".join(f.relative_to(root / "httpx").with_suffix("").parts),
            f.relative_to(root).as_posix(),
        )
    rows = []
    for line in PUBLIC.splitlines():
        q, keys = line.split("|")
        rows.append((q, [loc[k] for k in keys.split()]))
    write(
        "public_httpx",
        rows + [(f"How does this library {task}?", []) for task in NEGATIVE],
    )


def synthetic():
    rng = random.Random(319)
    folder = HERE / "fixture"
    folder.mkdir(exist_ok=True)
    rows = []
    for i, topic in enumerate(
        [
            "parcel",
            "voucher",
            "turbine",
            "orchard",
            "glacier",
            "comet",
            "timber",
            "cobalt",
            "quartz",
            "lantern",
            "delta",
            "meadow",
            "radar",
            "copper",
            "violet",
            "pebble",
        ]
    ):
        a, b, c = ["x" + rng.randbytes(4).hex() for _ in range(3)]
        path = f"m{i}.py"
        other = f"n{i}.py"
        (folder / path).write_text(
            f'from n{i} import {b}\n\ndef {a}(value):\n    """Route a {topic} reading to its calibration rule."""\n    return {b}(value + {rng.randrange(1, 100)})\n'
        )
        (folder / other).write_text(
            f"def {b}(value):\n    return {c}(value * {rng.randrange(2, 40)})\n\ndef {c}(value):\n    return value % {rng.randrange(41, 200)}\n"
        )
        rows.extend(
            [
                (
                    f"Which route and multiplier calibrate a {topic} reading?",
                    [[path, 5], [other, 2]],
                ),
                (f"Trace {a} to its final modulus operation.", [[path, 5], [other, 5]]),
            ]
        )
    write(
        "obfuscated_eval",
        rows + [(f"How does this service {task}?", []) for task in NEGATIVE[:8]],
    )


if __name__ == "__main__":
    public(Path(".data/httpx"))
    synthetic()
