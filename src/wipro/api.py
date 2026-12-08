"""Minimal HTTP/JSON API for a search agent over the Polyglot Persistence platform.

Exposes read-only endpoints over the existing retrieval variants (V1, V2, BM25, V3),
structured JSONB/projected document records, and AGE graph neighborhood without altering
the evaluation pipeline.
"""
from __future__ import annotations

from datetime import date, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from .config import digest
from .graph_search import FOLLOWED, document_node

VARIANTS = ("v1", "v2", "bm25", "v3")
MAX_BODY_BYTES = 1_048_576
DEFAULT_LIMIT = 20
MAX_LIMIT = 100


class ApiError(Exception):
    """HTTP error with status code and safe message for JSON clients."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _json_default(value: object) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _json_bytes(payload: object) -> bytes:
    return json.dumps(
        payload, ensure_ascii=False, allow_nan=False, default=_json_default
    ).encode("utf-8")


def _parse_iso_date(value: object, field: str) -> date:
    if not isinstance(value, str) or len(value) != 10:
        raise ApiError(HTTPStatus.BAD_REQUEST, f"{field} must be formatted as YYYY-MM-DD.")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ApiError(HTTPStatus.BAD_REQUEST, f"{field} is not a valid date: {value}.") from exc


def _parse_bool_param(values: list[str] | None, *, default: bool, field: str) -> bool:
    if not values:
        return default
    raw = values[-1].strip().lower()
    if raw in ("1", "true", "yes"):
        return True
    if raw in ("0", "false", "no"):
        return False
    raise ApiError(HTTPStatus.BAD_REQUEST, f"{field} must be true or false.")


def _parse_int_param(values: list[str] | None, *, default: int, minimum: int,
                     maximum: int | None = None, field: str) -> int:
    if not values:
        return default
    try:
        parsed = int(values[-1])
    except ValueError as exc:
        raise ApiError(HTTPStatus.BAD_REQUEST, f"{field} must be an integer.") from exc
    if parsed < minimum or (maximum is not None and parsed > maximum):
        bound = f"between {minimum} and {maximum}" if maximum is not None else f">= {minimum}"
        raise ApiError(HTTPStatus.BAD_REQUEST, f"{field} must be {bound}.")
    return parsed


def _summarize_v3(v3_log: dict) -> dict:
    """Compact V3 decision summary suitable for an interactive search agent."""
    exclusions = v3_log.get("exclusions") or {}
    return {
        "intent": (v3_log.get("interpretation") or {}).get("intent"),
        "sought_fact": (v3_log.get("interpretation") or {}).get("sought_fact"),
        "validity": (v3_log.get("interpretation") or {}).get("validity"),
        "organizations": v3_log.get("organizations") or [],
        "candidates": v3_log.get("candidates"),
        "hits_by_source": v3_log.get("hits_by_source") or {},
        "exclusions": {
            "count": exclusions.get("count", 0),
            "by_reason": exclusions.get("by_reason") or {},
        },
        "fallback": v3_log.get("fallback") or [],
    }


def _default_retrieve(variant, query, store, embedder, manifest, *, as_of=None, v3=None):
    from .cli import retrieve
    return retrieve(variant, query, store, embedder, manifest, as_of=as_of, v3=v3)


class SearchService:
    """Thread-safe facade coordinating retrieval, document reads, and graph inspection."""

    def __init__(self, store, embedder, manifest: dict, *,
                 v3=None, v3_factory=None, answerer=None, answerer_factory=None,
                 graph_reader=None, retrieve_fn=None, slm_model: str | None = None,
                 answer_model: str | None = None):
        self.store = store
        self.embedder = embedder
        self.manifest = manifest
        self._v3 = v3
        self._v3_factory = v3_factory
        self._answerer = answerer
        self._answerer_factory = answerer_factory
        self._graph_reader = graph_reader
        self._retrieve_fn = retrieve_fn or _default_retrieve
        self.slm_model = slm_model
        self.answer_model = answer_model
        # psycopg connections are not thread-safe for concurrent queries.
        self._lock = threading.Lock()

    def _get_v3(self):
        if self._v3 is None and self._v3_factory is not None:
            self._v3 = self._v3_factory()
        if self._v3 is None:
            raise ApiError(HTTPStatus.BAD_REQUEST, "V3 retrieval is not enabled on this server.")
        return self._v3

    def _get_answerer(self):
        if self._answerer is None and self._answerer_factory is not None:
            self._answerer = self._answerer_factory()
        if self._answerer is None:
            raise ApiError(HTTPStatus.BAD_REQUEST, "Answer generation is disabled on this server.")
        return self._answerer

    def health(self) -> dict:
        return {
            "status": "ok",
            "config_id": digest(self.manifest),
            "embedding_model": self.manifest.get("model"),
            "variants": list(VARIANTS),
            "v3_available": self._v3 is not None or self._v3_factory is not None,
            "answer_available": self._answerer is not None or self._answerer_factory is not None,
            "slm_model": self.slm_model,
            "answer_model": self.answer_model,
        }

    def search(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ApiError(HTTPStatus.BAD_REQUEST, "Request body must be a JSON object.")
        query = payload.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ApiError(HTTPStatus.BAD_REQUEST, "query must be a non-empty string.")
        variant = payload.get("variant", "v3")
        if variant not in VARIANTS:
            raise ApiError(HTTPStatus.BAD_REQUEST,
                           f"variant must be one of {', '.join(VARIANTS)}.")
        as_of = payload.get("as_of")
        if as_of is not None:
            _parse_iso_date(as_of, "as_of")
        want_answer = payload.get("answer", False)
        if not isinstance(want_answer, bool):
            raise ApiError(HTTPStatus.BAD_REQUEST, "answer must be a boolean.")
        include_details = payload.get("include_details", False)
        if not isinstance(include_details, bool):
            raise ApiError(HTTPStatus.BAD_REQUEST, "include_details must be a boolean.")

        with self._lock:
            try:
                v3 = self._get_v3() if variant == "v3" else None
                answerer = self._get_answerer() if want_answer else None
                started = time.perf_counter()
                hits, extra = self._retrieve_fn(
                    variant, query, self.store, self.embedder, self.manifest,
                    as_of=as_of, v3=v3,
                )
                elapsed = time.perf_counter() - started
                # Same contract as the CLI: V3-G version facts reach the prompt (facts_mode permitting).
                answer_data = answerer.answer(query, as_of, hits, extra.get("version_facts")) if answerer else None
            except ApiError:
                raise
            except ValueError as exc:
                raise ApiError(HTTPStatus.BAD_REQUEST, str(exc)) from exc
            except httpx.HTTPError as exc:
                raise ApiError(HTTPStatus.SERVICE_UNAVAILABLE,
                               f"Local model runtime unavailable: {exc}") from exc

        result = {
            "query": query,
            "variant": variant,
            "as_of": as_of,
            "hits": hits,
            "elapsed_seconds": elapsed,
            "config_id": digest(self.manifest),
        }
        if "retrieval_config_id" in extra:
            result["retrieval_config_id"] = extra["retrieval_config_id"]
        if "timings" in extra:
            result["timings"] = extra["timings"]
        if "v3" in extra:
            result["v3_summary"] = _summarize_v3(extra["v3"])
            if include_details:
                result["v3"] = extra["v3"]
        if include_details and "candidates" in extra:
            result["candidates"] = extra["candidates"]
        if answer_data is not None:
            result["answer"] = answer_data
        return result

    def get_document(self, doc_id: str, *, include_text: bool = True,
                     include_candidates: bool = False) -> dict:
        if not doc_id or not doc_id.strip():
            raise ApiError(HTTPStatus.BAD_REQUEST, "doc_id must be non-empty.")
        with self._lock:
            doc = self.store.get_document(doc_id, include_text=include_text)
            if doc is None:
                raise ApiError(HTTPStatus.NOT_FOUND, f"Document {doc_id!r} not found.")
            graph_info = self._read_document_graph(doc_id)

        raw_candidates = doc.pop("extraction_candidates", None) or []
        confirmed = [
            {
                "field": c.get("field"),
                "normalized_value": c.get("normalized_value"),
                "raw_value": c.get("raw_value"),
                "role": c.get("role"),
                "evidence_text": c.get("evidence_text"),
            }
            for c in raw_candidates
            if c.get("status") == "confirmed"
        ]
        response = {**doc, "confirmed_attributes": confirmed, "graph": graph_info}
        if include_candidates:
            response["extraction_candidates"] = raw_candidates
        return response

    def _read_document_graph(self, doc_id: str) -> dict:
        reader = self._graph_reader or (self._v3.graph if self._v3 is not None else None)
        if reader is None:
            return {"available": False}
        try:
            node_id = document_node(doc_id)
            neighbors = reader.neighbors([(node_id, "Document")], FOLLOWED)
            version_edges = reader.version_edges([doc_id])
        except ValueError as exc:
            return {"available": False, "reason": str(exc)}
        return {"available": True, "neighbors": neighbors, "version_edges": version_edges}

    def list_documents(self, params: dict[str, list[str]]) -> dict:
        valid_on_raw = params.get("valid_on", [None])[-1]
        valid_on = _parse_iso_date(valid_on_raw, "valid_on") if valid_on_raw else None
        limit = _parse_int_param(
            params.get("limit"), default=DEFAULT_LIMIT, minimum=1, maximum=MAX_LIMIT, field="limit"
        )
        offset = _parse_int_param(
            params.get("offset"), default=0, minimum=0, maximum=None, field="offset"
        )
        filters = {
            key: params[key][-1]
            for key in ("document_type", "document_form", "document_identifier",
                        "customer", "validity_status")
            if params.get(key) and params[key][-1] != ""
        }
        with self._lock:
            return self.store.list_documents(**filters, valid_on=valid_on, limit=limit, offset=offset)


def openapi_spec() -> dict:
    """Minimal OpenAPI 3.1 schema for agent tooling and documentation."""
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "WIPRO PolyRAG Search-Agent API",
            "version": "1.0.0",
            "description": (
                "Local API over PostgreSQL (JSONB, pgvector, pg_search BM25, Apache AGE) "
                "for retrieving valid business documents and grounded answers."
            ),
        },
        "paths": {
            "/health": {
                "get": {"summary": "Service and model readiness", "responses": {"200": {"description": "OK"}}}
            },
            "/search": {
                "post": {
                    "summary": "Retrieve top-5 chunks (V1, V2, BM25, or V3) and optional answer",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["query"],
                                    "properties": {
                                        "query": {"type": "string"},
                                        "variant": {"type": "string", "enum": list(VARIANTS), "default": "v3"},
                                        "as_of": {"type": ["string", "null"], "format": "date"},
                                        "answer": {"type": "boolean", "default": False},
                                        "include_details": {"type": "boolean", "default": False},
                                    },
                                }
                            }
                        },
                    },
                    "responses": {"200": {"description": "Search results"}},
                }
            },
            "/documents": {
                "get": {
                    "summary": "Filter structured documents by confirmed attributes and validity",
                    "parameters": [
                        {"name": "document_type", "in": "query", "schema": {"type": "string"}},
                        {"name": "document_form", "in": "query", "schema": {"type": "string"}},
                        {"name": "document_identifier", "in": "query", "schema": {"type": "string"}},
                        {"name": "customer", "in": "query", "schema": {"type": "string"}},
                        {"name": "validity_status", "in": "query", "schema": {"type": "string"}},
                        {"name": "valid_on", "in": "query", "schema": {"type": "string", "format": "date"}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": DEFAULT_LIMIT}},
                        {"name": "offset", "in": "query", "schema": {"type": "integer", "default": 0}},
                    ],
                    "responses": {"200": {"description": "Matching documents"}},
                }
            },
            "/documents/{doc_id}": {
                "get": {
                    "summary": "Fetch structured attributes, graph neighborhood, and original text",
                    "parameters": [
                        {"name": "doc_id", "in": "path", "required": True, "schema": {"type": "string"}},
                        {"name": "include_text", "in": "query", "schema": {"type": "boolean", "default": True}},
                        {"name": "include_candidates", "in": "query", "schema": {"type": "boolean", "default": False}},
                    ],
                    "responses": {"200": {"description": "Document record"}, "404": {"description": "Not found"}},
                }
            },
        },
    }


def make_handler(service: SearchService):
    """Build a request handler class bound to one SearchService instance."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return  # Keep stdout/stderr clean unless explicitly printed.

        def _send_json(self, status: int, payload: object):
            body = _json_bytes(payload)
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> dict:
            raw_length = self.headers.get("Content-Length")
            if raw_length is None:
                raise ApiError(HTTPStatus.BAD_REQUEST, "Content-Length header is required.")
            try:
                length = int(raw_length)
            except ValueError as exc:
                raise ApiError(HTTPStatus.BAD_REQUEST, "Invalid Content-Length header.") from exc
            if length < 0 or length > MAX_BODY_BYTES:
                raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                               f"Request body exceeds {MAX_BODY_BYTES} bytes.")
            raw = self.rfile.read(length)
            try:
                return json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ApiError(HTTPStatus.BAD_REQUEST, f"Invalid JSON body: {exc}") from exc

        def _dispatch(self, method: str):
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            params = parse_qs(parsed.query, keep_blank_values=False)

            if path in ("/", "/health"):
                if method != "GET":
                    raise ApiError(HTTPStatus.METHOD_NOT_ALLOWED, f"Use GET for {path}.")
                return HTTPStatus.OK, service.health()

            if path == "/openapi.json":
                if method != "GET":
                    raise ApiError(HTTPStatus.METHOD_NOT_ALLOWED, "Use GET for /openapi.json.")
                return HTTPStatus.OK, openapi_spec()

            if path == "/search":
                if method != "POST":
                    raise ApiError(HTTPStatus.METHOD_NOT_ALLOWED, "Use POST for /search.")
                return HTTPStatus.OK, service.search(self._read_json_body())

            if path == "/documents":
                if method != "GET":
                    raise ApiError(HTTPStatus.METHOD_NOT_ALLOWED, "Use GET for /documents.")
                return HTTPStatus.OK, service.list_documents(params)

            if path.startswith("/documents/"):
                if method != "GET":
                    raise ApiError(HTTPStatus.METHOD_NOT_ALLOWED, "Use GET for /documents/{doc_id}.")
                doc_id = unquote(path[len("/documents/"):])
                if "/" in doc_id:
                    raise ApiError(HTTPStatus.NOT_FOUND, f"Unknown endpoint {path}.")
                include_text = _parse_bool_param(params.get("include_text"), default=True, field="include_text")
                include_candidates = _parse_bool_param(
                    params.get("include_candidates"), default=False, field="include_candidates"
                )
                return HTTPStatus.OK, service.get_document(
                    doc_id, include_text=include_text, include_candidates=include_candidates
                )

            raise ApiError(HTTPStatus.NOT_FOUND, f"Unknown endpoint {path}.")

        def _handle(self, method: str):
            try:
                status, payload = self._dispatch(method)
            except ApiError as exc:
                self._send_json(exc.status, {"error": exc.message})
            except Exception as exc:  # noqa: BLE001
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR,
                                {"error": f"Internal error: {type(exc).__name__}"})
            else:
                self._send_json(status, payload)

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def do_PUT(self):
            self._handle("PUT")

        def do_DELETE(self):
            self._handle("DELETE")

    return Handler


def make_server(service: SearchService, *, host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    """Create a bound ThreadingHTTPServer for the SearchService."""
    return ThreadingHTTPServer((host, port), make_handler(service))
