"""MCP tool definitions, JSON schemas, and validated handlers for Axiom."""

import json
from typing import Any

from pydantic import ValidationError

from ..core.models import Knowledge, ManualNode, NodePresentation, NodeType, Relationship, Review
from .client import AxiomApiClient, AxiomApiError

IMMUTABLE_KNOWLEDGE_FIELDS = frozenset({"original_statement", "anchors"})
MUTABLE_KNOWLEDGE_FIELDS = (
    "type",
    "statement",
    "domain",
    "concepts",
    "assumptions",
    "conditions",
    "parameters",
    "units",
    "uncertainty",
    "latex",
    "interpretation",
    "evaluations",
    "notes",
)
VALID_NODE_TYPES = [kind.value for kind in NodeType if kind != NodeType.source]
VALID_EDGE_TYPES = [rel.value for rel in Relationship if rel != Relationship.reported_in]

_KNOWLEDGE_SCHEMA_PROPERTIES: dict[str, Any] = {
    "type": {"type": "string", "enum": VALID_NODE_TYPES},
    "statement": {"type": "string", "minLength": 3, "maxLength": 12000},
    "domain": {"type": "string", "maxLength": 200},
    "concepts": {"type": "array", "items": {"type": "string"}, "maxItems": 100},
    "assumptions": {"type": "array", "items": {"type": "string"}, "maxItems": 100},
    "conditions": {"type": "string", "maxLength": 12000},
    "parameters": {"type": "string", "maxLength": 12000},
    "units": {"type": "string", "maxLength": 1000},
    "uncertainty": {"type": "string", "maxLength": 12000},
    "latex": {"type": ["string", "null"], "maxLength": 12000},
    "interpretation": {
        "type": "string",
        "enum": ["author_assertion", "observation", "human_interpretation", "hypothesis", "unknown"],
    },
    "evaluations": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "extraction_fidelity": {
                "type": "string",
                "enum": ["unknown", "supported", "challenged", "not_established"],
            },
            "evidence_quality": {
                "type": "string",
                "enum": ["unknown", "supported", "challenged", "not_established"],
            },
            "scientific_validity": {
                "type": "string",
                "enum": ["unknown", "supported", "challenged", "not_established"],
            },
        },
    },
    "notes": {"type": "string", "maxLength": 12000},
}


def _mcp_note(note: Any) -> str:
    if not isinstance(note, str) or not note.strip():
        raise ValueError("A non-empty audit 'note' is required for graph modifications")
    cleaned = note.strip()
    return cleaned if cleaned.startswith("[MCP]") else f"[MCP] {cleaned}"


def _extract_knowledge(node: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": node["type"],
        "statement": node["statement"],
        "original_statement": node.get("original_statement", ""),
        "domain": node.get("domain", "physics"),
        "concepts": node.get("concepts", []),
        "assumptions": node.get("assumptions", []),
        "conditions": node.get("conditions", "unknown"),
        "parameters": node.get("parameters", "unknown"),
        "units": node.get("units", "unknown"),
        "uncertainty": node.get("uncertainty", "unknown"),
        "latex": node.get("latex"),
        "interpretation": node.get("interpretation", "unknown"),
        "anchors": node.get("anchors", []),
        "evaluations": node.get(
            "evaluations",
            {
                "extraction_fidelity": "unknown",
                "evidence_quality": "unknown",
                "scientific_validity": "unknown",
            },
        ),
        "notes": node.get("notes", ""),
    }


def _reject_immutable_fields(arguments: dict[str, Any]) -> None:
    attempted = sorted(field for field in IMMUTABLE_KNOWLEDGE_FIELDS if field in arguments)
    if attempted:
        raise ValueError(f"Immutable provenance field(s) cannot be modified via MCP: {', '.join(attempted)}")


def _merge_mutable_knowledge(current_node: dict[str, Any], arguments: dict[str, Any]) -> Knowledge:
    _reject_immutable_fields(arguments)
    merged = _extract_knowledge(current_node)
    for field in MUTABLE_KNOWLEDGE_FIELDS:
        if field in arguments:
            merged[field] = arguments[field]
    return Knowledge.model_validate(merged)


def _find_node(
    client: AxiomApiClient, node_id: str, document_id: str | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    graph = client.get_graph(document_id=document_id)
    for node in graph.get("nodes", []):
        if node.get("id") == node_id:
            return node, graph
    raise ValueError(f"Node '{node_id}' was not found or is archived")


def _find_edge(client: AxiomApiClient, edge_id: str) -> dict[str, Any]:
    graph = client.get_graph()
    for edge in graph.get("edges", []):
        if edge.get("id") == edge_id:
            return edge
    raise ValueError(f"Edge '{edge_id}' was not found or is archived")


def _node_summary(node: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": node["id"],
        "document_id": node.get("document_id"),
        "type": node.get("type"),
        "name": node.get("name", ""),
        "summary": node.get("summary", ""),
        "statement": node.get("statement", ""),
        "latex": node.get("latex"),
        "domain": node.get("domain"),
        "review_status": node.get("review_status"),
        "candidate": bool(node.get("candidate", False)),
        "version": node.get("version"),
        "graph_version": node.get("graph_version", 0),
    }


def _tool_def(
    *,
    name: str,
    description: str,
    input_schema: dict[str, Any],
    read_only: bool,
    destructive: bool = False,
    idempotent: bool = False,
) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "inputSchema": input_schema,
        "annotations": {
            "readOnlyHint": read_only,
            "destructiveHint": destructive,
            "idempotentHint": idempotent,
            "openWorldHint": False,
        },
    }


class ToolRegistry:
    """Registry and dispatcher for Axiom MCP tools."""

    def __init__(self, client: AxiomApiClient, *, readonly: bool = False) -> None:
        self.client = client
        self.readonly = readonly
        self._specs: list[dict[str, Any]] = []
        self._handlers: dict[str, Any] = {}
        self._register_all()

    def _register(self, spec: dict[str, Any], handler: Any) -> None:
        self._specs.append(spec)
        self._handlers[spec["name"]] = handler

    def list_tools(self) -> list[dict[str, Any]]:
        if not self.readonly:
            return list(self._specs)
        return [spec for spec in self._specs if spec["annotations"]["readOnlyHint"]]

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        handler = self._handlers.get(name)
        if handler is None:
            return self._error(f"Unknown tool: {name}")
        spec = next(item for item in self._specs if item["name"] == name)
        if self.readonly and not spec["annotations"]["readOnlyHint"]:
            return self._error(f"Tool '{name}' is disabled because the Axiom MCP server is in read-only mode")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return self._error("Tool arguments must be a JSON object")
        try:
            result = handler(arguments)
        except (AxiomApiError, ValueError, KeyError, TypeError, ValidationError) as exc:
            return self._error(str(exc))
        return {
            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}],
            "isError": False,
        }

    @staticmethod
    def _error(message: str) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": message}], "isError": True}

    def _register_all(self) -> None:
        self._register(
            _tool_def(
                name="axiom_health",
                description="Check that the local Axiom server is reachable and inspect schema version, data directory, and model configuration.",
                input_schema={"type": "object", "additionalProperties": False, "properties": {}},
                read_only=True,
                idempotent=True,
            ),
            self._handle_health,
        )
        self._register(
            _tool_def(
                name="axiom_list_documents",
                description="List documents ingested into the local Axiom workspace with page counts and node review counts.",
                input_schema={"type": "object", "additionalProperties": False, "properties": {}},
                read_only=True,
                idempotent=True,
            ),
            self._handle_list_documents,
        )
        self._register(
            _tool_def(
                name="axiom_list_nodes",
                description="List or search active knowledge-graph nodes and pending node proposals with version numbers needed for edits.",
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "document_id": {"type": "string", "description": "Optional document UUID filter."},
                        "q": {
                            "type": "string",
                            "description": "Case-insensitive substring search across node fields.",
                        },
                        "node_type": {
                            "type": "string",
                            "enum": [kind.value for kind in NodeType],
                            "description": "Optional node type filter.",
                        },
                        "review_status": {"type": "string", "enum": ["accepted", "pending"]},
                        "include_source": {
                            "type": "boolean",
                            "default": False,
                            "description": "Include structural document 'source' nodes (excluded by default).",
                        },
                        "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
                    },
                },
                read_only=True,
                idempotent=True,
            ),
            self._handle_list_nodes,
        )
        self._register(
            _tool_def(
                name="axiom_get_node",
                description="Fetch full details for one node or pending node proposal, including version, graph_version, incoming/outgoing edges, and optional revision history.",
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["node_id"],
                    "properties": {
                        "node_id": {"type": "string", "minLength": 1},
                        "document_id": {"type": "string", "description": "Optional document UUID hint."},
                        "include_history": {"type": "boolean", "default": False},
                    },
                },
                read_only=True,
                idempotent=True,
            ),
            self._handle_get_node,
        )
        self._register(
            _tool_def(
                name="axiom_get_passages",
                description="Read parsed PDF passages for a document by passage IDs, page number, or text query to ground node edits.",
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["document_id"],
                    "properties": {
                        "document_id": {"type": "string", "minLength": 1},
                        "passage_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 50},
                        "page": {"type": "integer", "minimum": 1},
                        "q": {"type": "string"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                    },
                },
                read_only=True,
                idempotent=True,
            ),
            self._handle_get_passages,
        )
        self._register(
            _tool_def(
                name="axiom_update_node",
                description="Partially update mutable knowledge fields and/or display presentation (name, summary, collapsed) on an accepted node or pending node proposal. Preserves immutable source anchors and logs an [MCP] revision.",
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["node_id", "expected_version", "note"],
                    "properties": {
                        "node_id": {"type": "string", "minLength": 1},
                        "expected_version": {
                            "type": "integer",
                            "minimum": 1,
                            "description": "Optimistic concurrency version from axiom_get_node or axiom_list_nodes.",
                        },
                        "expected_graph_version": {
                            "type": "integer",
                            "minimum": 0,
                            "description": "Presentation version (defaults to current graph_version when omitted).",
                        },
                        "note": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 12000,
                            "description": "Audit note recorded in the node revision ledger (prefixed with [MCP]).",
                        },
                        **_KNOWLEDGE_SCHEMA_PROPERTIES,
                        "name": {"type": "string", "maxLength": 160},
                        "summary": {"type": "string", "maxLength": 1200},
                        "collapsed": {"type": "boolean"},
                    },
                },
                read_only=False,
                idempotent=False,
            ),
            self._handle_update_node,
        )
        self._register(
            _tool_def(
                name="axiom_create_node",
                description="Create a new manual scientific knowledge node (and optional presentation label/summary) in Axiom.",
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["type", "statement"],
                    "properties": {
                        "document_id": {
                            "type": ["string", "null"],
                            "description": "Optional owning document UUID (null for cross-paper/standalone note).",
                        },
                        **_KNOWLEDGE_SCHEMA_PROPERTIES,
                        "name": {"type": "string", "maxLength": 160},
                        "summary": {"type": "string", "maxLength": 1200},
                    },
                },
                read_only=False,
                idempotent=False,
            ),
            self._handle_create_node,
        )
        self._register(
            _tool_def(
                name="axiom_review_proposal",
                description="Accept or reject a pending node or edge proposal, optionally applying mutable knowledge edits on node acceptance.",
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["proposal_id", "action", "expected_version", "note"],
                    "properties": {
                        "proposal_id": {"type": "string", "minLength": 1},
                        "action": {"type": "string", "enum": ["accept", "reject"]},
                        "expected_version": {"type": "integer", "minimum": 1},
                        "note": {"type": "string", "minLength": 1, "maxLength": 12000},
                        **_KNOWLEDGE_SCHEMA_PROPERTIES,
                    },
                },
                read_only=False,
                idempotent=False,
            ),
            self._handle_review_proposal,
        )
        self._register(
            _tool_def(
                name="axiom_create_edge",
                description="Create a directed scientific relationship between two nodes in the same document.",
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["source", "target", "type", "rationale"],
                    "properties": {
                        "source": {"type": "string", "minLength": 1},
                        "target": {"type": "string", "minLength": 1},
                        "type": {"type": "string", "enum": VALID_EDGE_TYPES},
                        "rationale": {"type": "string", "minLength": 3, "maxLength": 12000},
                    },
                },
                read_only=False,
                idempotent=False,
            ),
            self._handle_create_edge,
        )
        self._register(
            _tool_def(
                name="axiom_update_edge",
                description="Update endpoints, relationship type, or rationale on an existing non-provenance edge.",
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["edge_id", "expected_version"],
                    "properties": {
                        "edge_id": {"type": "string", "minLength": 1},
                        "expected_version": {"type": "integer", "minimum": 1},
                        "expected_graph_version": {"type": "integer", "minimum": 0},
                        "source": {"type": "string", "minLength": 1},
                        "target": {"type": "string", "minLength": 1},
                        "type": {"type": "string", "enum": VALID_EDGE_TYPES},
                        "rationale": {"type": "string", "minLength": 3, "maxLength": 12000},
                    },
                },
                read_only=False,
                idempotent=False,
            ),
            self._handle_update_edge,
        )
        self._register(
            _tool_def(
                name="axiom_delete_or_restore_item",
                description="Soft-delete (archive) or restore a non-source node or non-provenance edge.",
                input_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["kind", "item_id", "action", "expected_version"],
                    "properties": {
                        "kind": {"type": "string", "enum": ["node", "edge"]},
                        "item_id": {"type": "string", "minLength": 1},
                        "action": {"type": "string", "enum": ["delete", "restore"]},
                        "expected_version": {"type": "integer", "minimum": 1},
                        "expected_graph_version": {"type": "integer", "minimum": 0, "default": 0},
                    },
                },
                read_only=False,
                destructive=True,
                idempotent=False,
            ),
            self._handle_delete_or_restore,
        )

    def _handle_health(self, _arguments: dict[str, Any]) -> dict[str, Any]:
        return self.client.health()

    def _handle_list_documents(self, _arguments: dict[str, Any]) -> dict[str, Any]:
        docs = self.client.list_documents()
        compact = [
            {
                "id": doc.get("id"),
                "title": doc.get("title"),
                "authors": doc.get("authors"),
                "pages": doc.get("pages"),
                "candidates": doc.get("candidates"),
                "reviewed": doc.get("reviewed"),
                "project_ids": doc.get("project_ids", []),
                "created_at": doc.get("created_at"),
            }
            for doc in docs
        ]
        return {"documents": compact, "count": len(compact)}

    def _handle_list_nodes(self, arguments: dict[str, Any]) -> dict[str, Any]:
        document_id = arguments.get("document_id")
        q = str(arguments.get("q") or "")
        node_type = arguments.get("node_type")
        review_status = arguments.get("review_status")
        include_source = bool(arguments.get("include_source", False))
        limit = max(1, min(int(arguments.get("limit", 50)), 200))

        graph = self.client.get_graph(document_id=document_id, q=q)
        nodes = graph.get("nodes", [])
        if not include_source:
            nodes = [n for n in nodes if n.get("type") != NodeType.source.value]
        if node_type:
            nodes = [n for n in nodes if n.get("type") == node_type]
        if review_status:
            nodes = [n for n in nodes if n.get("review_status") == review_status]

        total = len(nodes)
        return {
            "nodes": [_node_summary(node) for node in nodes[:limit]],
            "total_matched": total,
            "truncated": total > limit,
        }

    def _handle_get_node(self, arguments: dict[str, Any]) -> dict[str, Any]:
        node_id = str(arguments.get("node_id") or "").strip()
        if not node_id:
            raise ValueError("node_id is required")
        document_id = arguments.get("document_id")
        include_history = bool(arguments.get("include_history", False))

        node, graph = _find_node(self.client, node_id, document_id=document_id)
        incoming = [edge for edge in graph.get("edges", []) if edge.get("target") == node_id]
        outgoing = [edge for edge in graph.get("edges", []) if edge.get("source") == node_id]
        result: dict[str, Any] = {
            "node": node,
            "incoming_edges": incoming,
            "outgoing_edges": outgoing,
        }
        if include_history:
            result["history"] = self.client.get_history(node_id)
        return result

    def _handle_get_passages(self, arguments: dict[str, Any]) -> dict[str, Any]:
        document_id = str(arguments.get("document_id") or "").strip()
        if not document_id:
            raise ValueError("document_id is required")
        passage_ids = set(arguments.get("passage_ids") or [])
        page = arguments.get("page")
        q = str(arguments.get("q") or "").strip().casefold()
        limit = max(1, min(int(arguments.get("limit", 20)), 100))

        passages = self.client.get_passages(document_id)
        if passage_ids:
            passages = [p for p in passages if p.get("id") in passage_ids]
        if page is not None:
            passages = [p for p in passages if p.get("page") == int(page)]
        if q:
            passages = [p for p in passages if q in str(p.get("text") or "").casefold()]
        total = len(passages)
        return {"passages": passages[:limit], "total_matched": total, "truncated": total > limit}

    def _handle_update_node(self, arguments: dict[str, Any]) -> dict[str, Any]:
        node_id = str(arguments.get("node_id") or "").strip()
        if not node_id:
            raise ValueError("node_id is required")
        expected_version = int(arguments["expected_version"])
        audit_note = _mcp_note(arguments.get("note"))
        _reject_immutable_fields(arguments)

        current, _ = _find_node(self.client, node_id)
        if current.get("version") != expected_version:
            raise AxiomApiError(
                f"Version conflict (HTTP 409): expected {expected_version}, current node is version {current.get('version')}. Refresh with axiom_get_node and retry.",
                status_code=409,
            )

        has_knowledge_updates = any(field in arguments for field in MUTABLE_KNOWLEDGE_FIELDS)
        has_presentation_updates = any(field in arguments for field in ("name", "summary", "collapsed"))
        if not has_knowledge_updates and not has_presentation_updates:
            raise ValueError(
                "Provide at least one mutable knowledge field or presentation field (name, summary, collapsed)"
            )

        expected_graph_version = int(
            arguments["expected_graph_version"]
            if "expected_graph_version" in arguments
            else current.get("graph_version", 0)
        )
        presentation_model: NodePresentation | None = None
        if has_presentation_updates:
            presentation_model = NodePresentation(
                expected_graph_version=expected_graph_version,
                name=arguments.get("name"),
                summary=arguments.get("summary"),
                collapsed=arguments.get("collapsed"),
            )

        if not has_knowledge_updates and presentation_model is not None:
            pres_result = self.client.edit_node_presentation(
                node_id, presentation_model.model_dump(mode="json", exclude_none=True)
            )
            return {
                "id": node_id,
                "version": current.get("version"),
                "graph_version": pres_result.get("graph_version"),
                "candidate": bool(current.get("candidate", False)),
            }

        updated_knowledge = _merge_mutable_knowledge(current, arguments)
        body: dict[str, Any] = {
            "expected_version": expected_version,
            "knowledge": updated_knowledge.model_dump(mode="json"),
            "note": audit_note,
        }
        if presentation_model is not None:
            body["presentation"] = presentation_model.model_dump(mode="json", exclude_none=True)
        result = self.client.edit_node(node_id, body)
        if presentation_model is not None:
            refreshed, _ = _find_node(self.client, node_id, document_id=current.get("document_id"))
            result["graph_version"] = refreshed.get("graph_version", expected_graph_version + 1)
        return result

    def _handle_create_node(self, arguments: dict[str, Any]) -> dict[str, Any]:
        _reject_immutable_fields(arguments)
        knowledge_args = {field: arguments[field] for field in MUTABLE_KNOWLEDGE_FIELDS if field in arguments}
        knowledge = Knowledge.model_validate(knowledge_args)
        presentation: NodePresentation | None = None
        if any(field in arguments for field in ("name", "summary")):
            presentation = NodePresentation(
                expected_graph_version=0,
                name=arguments.get("name"),
                summary=arguments.get("summary"),
            )
        manual = ManualNode(
            document_id=arguments.get("document_id"),
            knowledge=knowledge,
            presentation=presentation,
        )
        return self.client.create_node(manual.model_dump(mode="json", exclude_none=True))

    def _handle_review_proposal(self, arguments: dict[str, Any]) -> dict[str, Any]:
        proposal_id = str(arguments.get("proposal_id") or "").strip()
        if not proposal_id:
            raise ValueError("proposal_id is required")
        action = arguments.get("action")
        if action not in ("accept", "reject"):
            raise ValueError("action must be 'accept' or 'reject'")
        expected_version = int(arguments["expected_version"])
        audit_note = _mcp_note(arguments.get("note"))
        _reject_immutable_fields(arguments)

        has_knowledge_updates = any(field in arguments for field in MUTABLE_KNOWLEDGE_FIELDS)
        knowledge: Knowledge | None = None
        if has_knowledge_updates:
            if action != "accept":
                raise ValueError("Knowledge field updates can only be provided when action is 'accept'")
            current, _ = _find_node(self.client, proposal_id)
            if not current.get("candidate"):
                raise ValueError(f"Record '{proposal_id}' is not a pending node proposal")
            knowledge = _merge_mutable_knowledge(current, arguments)

        review = Review(
            action=action,
            expected_version=expected_version,
            knowledge=knowledge,
            note=audit_note,
        )
        return self.client.review_proposal(proposal_id, review.model_dump(mode="json", exclude_none=True))

    def _handle_create_edge(self, arguments: dict[str, Any]) -> dict[str, Any]:
        body = {
            "source": str(arguments["source"]).strip(),
            "target": str(arguments["target"]).strip(),
            "type": str(arguments["type"]).strip(),
            "rationale": str(arguments["rationale"]).strip(),
        }
        return self.client.create_edge(body)

    def _handle_update_edge(self, arguments: dict[str, Any]) -> dict[str, Any]:
        edge_id = str(arguments.get("edge_id") or "").strip()
        if not edge_id:
            raise ValueError("edge_id is required")
        if not any(field in arguments for field in ("source", "target", "type", "rationale")):
            raise ValueError("Provide at least one of: source, target, type, rationale")

        current = _find_edge(self.client, edge_id)
        expected_version = int(arguments["expected_version"])
        expected_graph_version = int(
            arguments["expected_graph_version"]
            if "expected_graph_version" in arguments
            else current.get("graph_version", 0)
        )
        body = {
            "expected_version": expected_version,
            "expected_graph_version": expected_graph_version,
            "source": str(arguments.get("source") or current["source"]).strip(),
            "target": str(arguments.get("target") or current["target"]).strip(),
            "type": str(arguments.get("type") or current["type"]).strip(),
            "rationale": str(arguments.get("rationale") or current["rationale"]).strip(),
        }
        return self.client.edit_edge(edge_id, body)

    def _handle_delete_or_restore(self, arguments: dict[str, Any]) -> dict[str, Any]:
        kind = arguments.get("kind")
        if kind not in ("node", "edge"):
            raise ValueError("kind must be 'node' or 'edge'")
        item_id = str(arguments.get("item_id") or "").strip()
        if not item_id:
            raise ValueError("item_id is required")
        action = arguments.get("action")
        if action not in ("delete", "restore"):
            raise ValueError("action must be 'delete' or 'restore'")
        body = {
            "expected_version": int(arguments["expected_version"]),
            "expected_graph_version": int(arguments.get("expected_graph_version", 0)),
        }
        if action == "delete":
            return self.client.delete_item(kind, item_id, body)
        return self.client.restore_item(kind, item_id, body)
