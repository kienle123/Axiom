"""Read-only Zotero desktop integration. All requests stay on a fixed loopback endpoint."""

import json
import os
import re
import stat
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx
from fastapi import HTTPException, Query
from pydantic import Field

from ..core.models import StrictModel
from ..core.store import dump, revision

BASE_URL = "http://127.0.0.1:23119/api/"
MAX_PDF = 25 * 1024 * 1024
KEY = re.compile(r"^[A-Z0-9]{8}$")
LIBRARY = re.compile(r"^(users/0|groups/[1-9][0-9]*)$")
SETUP = "Open Zotero → Settings → Advanced and enable “Allow other applications on this computer to communicate with Zotero”, then retry."


def validate_library(value):
    if not LIBRARY.fullmatch(value):
        raise HTTPException(422, "Choose a valid Zotero library")
    return value


def validate_key(value):
    if not KEY.fullmatch(value):
        raise HTTPException(422, "Invalid Zotero item or collection key")
    return value


def authors(data):
    return "; ".join(
        c.get("name") or " ".join(filter(None, (c.get("firstName"), c.get("lastName"))))
        for c in data.get("creators", [])
        if c.get("creatorType") in ("author", "editor")
    )


def zotero_url(library, key):
    return f"zotero://select/{'library' if library == 'users/0' else library}/items/{key}"


def pdf_attachment(row):
    data = row.get("data", {})
    return (
        data.get("itemType") == "attachment"
        and data.get("linkMode") != "linked_url"
        and (
            data.get("contentType") == "application/pdf" or data.get("filename", "").lower().endswith(".pdf")
        )
    )


class ZoteroClient:
    def __init__(self, transport=None, allowed_roots: list[Path] | None = None):
        self.server_id = None
        self.transport = transport
        self.allowed_roots = allowed_roots
        self.client = httpx.Client(
            base_url=BASE_URL,
            trust_env=False,
            follow_redirects=False,
            timeout=8,
            transport=transport,
            headers={"Zotero-API-Version": "3", "Zotero-Allowed-Request": "1", "User-Agent": "Axiom/0.1"},
        )

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.client.close()

    def get(self, path="", **params):
        headers = {"Zotero-Server-ID": self.server_id} if self.server_id else {}
        try:
            response = self.client.get(path, params=params, headers=headers)
        except httpx.HTTPError as exc:
            raise HTTPException(503, "Cannot reach Zotero. Open Zotero on this Mac, then retry.") from exc
        if response.status_code == 403:
            raise HTTPException(503, SETUP)
        if response.status_code == 412:
            raise HTTPException(409, "The Zotero library changed. Reopen the importer and try again.")
        if response.status_code == 404:
            raise HTTPException(
                404,
                "This Zotero item or local attachment is no longer available. Refresh Zotero and try again.",
            )
        if response.status_code >= 400:
            raise HTTPException(502, f"Zotero returned HTTP {response.status_code}. Update Zotero or retry.")
        self.server_id = response.headers.get("Zotero-Server-ID", self.server_id)
        return response

    def data(self, path, **params):
        response = self.get(path, **params)
        if response.status_code != 200:
            raise HTTPException(502, "Zotero returned an unexpected response")
        try:
            return response.json()
        except ValueError as exc:
            raise HTTPException(
                502, "Zotero returned an unreadable response. Update Zotero and retry."
            ) from exc

    def all(self, path, **params):
        rows = []
        for start in range(0, 10000, 100):
            page = self.data(path, start=start, limit=100, **params)
            if not isinstance(page, list):
                raise HTTPException(502, "Zotero returned an unexpected list response")
            rows.extend(page)
            if len(page) < 100:
                return rows
        raise HTTPException(
            422, "This Zotero list exceeds 10,000 entries. Choose a smaller library or collection."
        )

    def attachment_bytes(self, library, key):
        response = self.get(f"{library}/items/{key}/file")
        location = response.headers.get("location", "")
        url = urlsplit(location)
        if (
            response.status_code not in (301, 302, 303, 307, 308)
            or url.scheme != "file"
            or url.netloc not in ("", "localhost")
            or url.query
            or url.fragment
        ):
            raise HTTPException(422, "This attachment has no local PDF. Download it in Zotero, then retry.")
        path = Path(unquote(url.path))
        if not path.is_absolute() or ".." in path.parts or path.suffix.lower() != ".pdf":
            raise HTTPException(422, "Zotero did not provide a local PDF file")
        if path.is_symlink():
            raise HTTPException(422, "Symlinked Zotero PDF attachments are not supported")

        env_roots = os.getenv("AXIOM_ZOTERO_ALLOWED_ROOTS", "").strip()
        if self.allowed_roots is not None:
            roots = self.allowed_roots
        elif env_roots:
            roots = [Path(entry).expanduser() for entry in env_roots.split(os.pathsep) if entry.strip()]
        elif self.transport is None:
            roots = [Path.home() / "Zotero"]
        else:
            roots = None

        try:
            resolved_path = path.resolve()
            if roots is not None and not any(resolved_path.is_relative_to(r.resolve()) for r in roots):
                raise HTTPException(
                    422, "Zotero attachment path is outside the allowed Zotero library directory"
                )
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(path, flags)
            with os.fdopen(fd, "rb") as handle:
                info = os.fstat(handle.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise HTTPException(422, "The attachment is not a regular PDF file")
                if info.st_size > MAX_PDF:
                    raise HTTPException(413, "PDFs must be 25 MB or smaller")
                content = handle.read(MAX_PDF + 1)
        except HTTPException:
            raise
        except (OSError, ValueError) as exc:
            raise HTTPException(
                422, "The PDF cannot be read locally. Download or relink it in Zotero, then retry."
            ) from exc
        if len(content) > MAX_PDF:
            raise HTTPException(413, "PDFs must be 25 MB or smaller")
        if not content.startswith(b"%PDF-"):
            raise HTTPException(422, "The Zotero attachment is not a valid PDF file")
        return content, path.name


class ImportRequest(StrictModel):
    library: str = "users/0"
    item_key: str
    attachment_key: str
    project_id: str | None = Field(default=None, max_length=100)
    server_id: str | None = Field(default=None, max_length=200)
    expected_title: str | None = Field(default=None, max_length=5000)


def register_zotero(app, store, ingest, add_to_project):
    def client():
        return ZoteroClient(
            getattr(app.state, "zotero_transport", None),
            getattr(app.state, "zotero_allowed_roots", None),
        )

    def sources():
        result = {}
        with store.connect() as db:
            for row in db.execute("SELECT id,metadata FROM documents"):
                for source in json.loads(row["metadata"]).get("zotero_sources", []):
                    identity = (source.get("server_id"), source["library"], source["item_key"])
                    result.setdefault(identity, []).append(row["id"])
        return result

    @app.get("/api/zotero/status")
    def status():
        with client() as zotero:
            try:
                response = zotero.get()
                return {
                    "connected": True,
                    "message": "Connected to Zotero on this Mac",
                    "version": response.headers.get("Zotero-Version", ""),
                    "server_id": zotero.server_id,
                }
            except HTTPException as exc:
                return {"connected": False, "message": exc.detail, "setup": SETUP}

    @app.get("/api/zotero/libraries")
    def libraries():
        with client() as zotero:
            groups = zotero.all("users/0/groups")
            return [{"id": "users/0", "name": "My Library"}] + [
                {
                    "id": f"groups/{int(g['id'])}",
                    "name": g.get("data", {}).get("name", g.get("name", "Group library")),
                }
                for g in groups
            ]

    @app.get("/api/zotero/collections")
    def collections(library: str = "users/0"):
        validate_library(library)
        with client() as zotero:
            return [
                {
                    "key": row["key"],
                    "name": row["data"]["name"],
                    "parent": row["data"].get("parentCollection") or None,
                }
                for row in zotero.all(f"{library}/collections")
            ]

    @app.get("/api/zotero/items")
    def items(
        library: str = "users/0",
        collection: str = "",
        q: str = Query(default="", max_length=500),
        start: int = Query(default=0, ge=0),
        limit: int = Query(default=40, ge=1, le=100),
    ):
        validate_library(library)
        if collection:
            validate_key(collection)
        path = f"{library}/collections/{collection}/items/top" if collection else f"{library}/items/top"
        with client() as zotero:
            response = zotero.get(path, limit=limit, start=start, q=q, sort="dateModified", direction="desc")
            try:
                rows = response.json()
            except ValueError as exc:
                raise HTTPException(502, "Zotero returned an unreadable item list") from exc
            if not isinstance(rows, list):
                raise HTTPException(502, "Zotero returned an unexpected item list")
            imported = sources()
            return {
                "items": [
                    {
                        "key": row["key"],
                        "title": row["data"].get("title") or row["data"].get("filename") or "Untitled",
                        "authors": authors(row["data"]),
                        "date": row["data"].get("date", ""),
                        "doi": row["data"].get("DOI", ""),
                        "type": row["data"].get("itemType", ""),
                        "url": zotero_url(library, row["key"]),
                        "document_ids": imported.get((zotero.server_id, library, row["key"]), []),
                    }
                    for row in rows
                    if row["data"].get("itemType") not in ("note", "annotation")
                ],
                "has_more": len(rows) == limit,
                "start": start,
            }

    @app.get("/api/zotero/items/{item_key}/attachments")
    def attachments(item_key: str, library: str = "users/0"):
        validate_library(library)
        validate_key(item_key)
        with client() as zotero:
            parent = zotero.data(f"{library}/items/{item_key}")
            rows = (
                [parent]
                if parent["data"].get("itemType") == "attachment"
                else zotero.all(f"{library}/items/{item_key}/children")
            )
            return [
                {
                    "key": row["key"],
                    "title": row["data"].get("title") or row["data"].get("filename", "PDF"),
                    "filename": row["data"].get("filename", "PDF"),
                }
                for row in rows
                if pdf_attachment(row)
            ]

    @app.post("/api/zotero/import")
    def import_item(body: ImportRequest):
        library = validate_library(body.library)
        item_key = validate_key(body.item_key)
        attachment_key = validate_key(body.attachment_key)
        if body.project_id:
            with store.connect() as db:
                if not db.execute("SELECT id FROM projects WHERE id=?", (body.project_id,)).fetchone():
                    raise HTTPException(404, "Destination project no longer exists")
        with client() as zotero:
            zotero.server_id = body.server_id
            item = zotero.data(f"{library}/items/{item_key}")
            if body.expected_title is not None and body.expected_title != (
                item["data"].get("title") or item["data"].get("filename") or "Untitled"
            ):
                raise HTTPException(
                    409,
                    "This Zotero item changed since you selected it. Refresh the importer before importing.",
                )
            attachment = (
                item if item_key == attachment_key else zotero.data(f"{library}/items/{attachment_key}")
            )
            if not pdf_attachment(attachment) or (
                item_key != attachment_key and attachment["data"].get("parentItem") != item_key
            ):
                raise HTTPException(422, "Choose a PDF attached to this Zotero item")
            if item["data"].get("deleted") or attachment["data"].get("deleted"):
                raise HTTPException(410, "This Zotero item is in the trash")
            content, filename = zotero.attachment_bytes(library, attachment_key)
            data = item["data"]
            bibliography = (
                {"title": data.get("title", ""), "authors": authors(data)}
                if data.get("itemType") != "attachment"
                else None
            )
            document = ingest(content, filename, bibliography=bibliography)
            source = {
                "server_id": zotero.server_id,
                "library": library,
                "item_key": item_key,
                "attachment_key": attachment_key,
                "item_version": item.get("version", data.get("version")),
                "attachment_version": attachment.get("version", attachment["data"].get("version")),
                "title": data.get("title", ""),
                "authors": authors(data),
                "date": data.get("date", ""),
                "doi": data.get("DOI", ""),
                "tags": [t["tag"] for t in data.get("tags", []) if "tag" in t],
                "collections": data.get("collections", []),
                "url": zotero_url(library, item_key),
                "attachment_url": zotero_url(library, attachment_key),
            }
            with store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                metadata = json.loads(
                    db.execute("SELECT metadata FROM documents WHERE id=?", (document["id"],)).fetchone()[0]
                )
                previous = metadata.get("zotero_sources", [])

                def same(s):
                    return all(
                        s.get(k) == source.get(k)
                        for k in ("server_id", "library", "item_key", "attachment_key")
                    )

                before = next((s for s in previous if same(s)), None)
                if before != source:
                    metadata["zotero_sources"] = [s for s in previous if not same(s)] + [source]
                    db.execute("UPDATE documents SET metadata=? WHERE id=?", (dump(metadata), document["id"]))
                    revision(
                        db,
                        document["id"],
                        "link_zotero",
                        1,
                        before,
                        source,
                        "Bibliographic import from Zotero; scientific claims unchanged",
                    )
            if body.project_id:
                add_to_project(body.project_id, document["id"])
            return {"document_id": document["id"], "title": document["title"], "zotero_url": source["url"]}
