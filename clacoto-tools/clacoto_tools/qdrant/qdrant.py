"""The qdrant vector store: save documents, search them hybrid, remove them by id.

Search: qdrant vector store save search, qdrant hybrid dense sparse search,
Documentation: qdrant_store
qdrant remove by id client singleton

The qdrant client and the fastembed encoders stay out of module import — they answer as
attributes and are ensured inside the functions that use them, so collecting this module's
tests loads no heavy stack into every worker.
"""
from __future__ import annotations

import os
import traceback

from clacoto_tools.logging_.logging_ import logger_info

# Switch Hugging Face to 100% Offline mode
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"

import uuid
from typing import Any

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# The heavy stacks at call time, not at import: qdrant_client (~100 MB RSS) and fastembed
# (onnxruntime behind it) land in every pytest worker at collection if imported at module
# top. The public names stay — `mod.models`, `mod.AsyncQdrantClient` answer through the
# module __getattr__ and cache on first access; a test's monkeypatch of a name is kept.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'AsyncQdrantClient': ('qdrant_client', 'AsyncQdrantClient'),
    'models': ('qdrant_client.http', 'models'),
    'TextEmbedding': ('fastembed', 'TextEmbedding'),
    'SparseTextEmbedding': ('fastembed', 'SparseTextEmbedding'),
})

# Model constants
EMBEDDING_MODEL = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
SPARSE_MODEL = 'Qdrant/bm25'

# Global instances for the singletons
qdrant_client: AsyncQdrantClient | None = None
dense_encoder: TextEmbedding | None = None
sparse_encoder: SparseTextEmbedding | None = None


async def qdrant_save(collection_name: str, metadata: dict, data: list[dict]) -> int:
    """
    Dynamic data saving into Qdrant based on the metadata schema with strict validation.
    Uses deterministic IDs based on MySQL to prevent duplication.

    Search: save points into qdrant with validation, deterministic vector ids against duplication, upsert by metadata schema

    """
    logger_info(
        f"📄 Qdrant save: "
        f"collection_name='{collection_name}', "
        f"metadata='{metadata}', "
        f"data='{data}'"
    )

    client: AsyncQdrantClient = _qdrant_db_get_client()

    # Configure the embedding models for the high-level API
    client.set_model(EMBEDDING_MODEL)
    client.set_sparse_model(SPARSE_MODEL)

    docs, payloads, point_ids = [], [], []

    for index, r in enumerate(data):
        payload = {}

        field_document = 'document'

        if field_document not in r:
            raise KeyError(
                f"Validation error in collection '{collection_name}': "
                f"The object at index {index} lacks the required text field '{field_document}'."
            )

        for field_name in metadata.keys():
            if field_name not in r:
                raise KeyError(
                    f"Collection '{collection_name}' synchronization error: "
                    f"Field '{field_name}' is declared in the collection metadata, "
                    f"but is absent from the data object at index {index}."
                )

            value = r[field_name]

            if field_name == 'tags' and isinstance(value, str):
                payload[field_name] = [t.strip() for t in value.split(',') if t.strip()]
            elif field_name == 'tags' and isinstance(value, list):
                payload[field_name] = value
            elif field_name == field_document:
                continue
            else:
                payload[field_name] = value

        docs.append(r[field_document])
        payloads.append(payload)

        mysql_id = r.get('id')
        if mysql_id:
            point_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"fact_id_{mysql_id}"))
            point_ids.append(point_uuid)
        else:
            # Fallback in case the id did not come for some reason
            document_text = r[field_document]
            point_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"fact_doc_hash_{document_text}"))
            point_ids.append(point_uuid)

            # Log a warning so you know the data came without a MySQL ID
            logger_info(
                f"⚠️ Warning: in collection '{collection_name}' the object at index {index} "
                f"lacks an 'id'. A deterministic UUID was generated from the document text."
            )

    try:
        await client.add(
            collection_name=collection_name,
            documents=docs,
            metadata=payloads,
            ids=point_ids
        )
    except Exception as e:
        backtrace = traceback.format_exc()
        logger_info(
            f"❌ Failure sending to Qdrant: {e}."
            f"Full traceback:\n{backtrace}"
        )
        raise RuntimeError(f"Qdrant blocked the batch insert: {str(e)}")

    return len(data)


async def qdrant_search(
        query_text: str,
        collection_name: str,
        metadata: dict,
        metadata_filter: dict[str, Any],
        limit: int = 5
) -> list[models.ScoredPoint]:
    """"Hybrid search over a collection — semantic closeness together with word matching.

    Search: hybrid search over a qdrant collection, semantic plus bm25 vector search, vector search filtered by metadata

    The query is encoded by two models at once: a dense multilingual one and a sparse
    BM25; the vector names are taken from the collection schema, not set here.

    Args:
        query_text: the query text.
        collection_name: the collection; a non-existent one gives an empty list, not an error.
        metadata: description of the collection fields — it decides which condition
            is mandatory (`must`) and which only lifts a point in the results (`should`).
        metadata_filter: condition values; `None` and fields absent from `metadata`
            are skipped.
        limit: how many points to return.

    Returns:
        list[models.ScoredPoint]: what was found with its score; empty — the collection does not exist.

    ⚠ Only fields of the `fact` table ending in `_id`, plus `id`, `document_id`
    and `tags`, become mandatory. The rest goes to `should` — that is, it does
    **not narrow** the results, it only changes the order.

    ⚠ Pulls `fastembed` and the model weights, and `HF_HUB_OFFLINE=1` is set at module
    import: if the weights are not in the cache, the call fails and will not download them.
    """
    logger_info(
        f"🔍 Qdrant search: "
        f"collection_name='{collection_name}', "
        f"query_text='{query_text}', "
        f"metadata_filter='{metadata_filter}', "
        f"limit='{limit}'"
    )

    _lazy('models')
    client: AsyncQdrantClient = _qdrant_db_get_client()

    if not await client.collection_exists(collection_name):
        return []

    collection_metadata = metadata

    must_conditions = []
    should_conditions = []

    # 1. Distribute the filters dynamically based on the metadata
    for field_name, value in metadata_filter.items():
        if value is None or field_name not in collection_metadata:
            continue

        field_info = collection_metadata[field_name]
        table_origin = field_info.get('table_name', '')

        # Determine whether the field is a system identifier for 'must'
        is_must_field = table_origin == 'fact' and (
                field_name.endswith('_id')
                or field_name == 'id'
                or field_name == 'document_id'
                or field_name == 'tags'
        )

        if isinstance(value, list):
            condition = models.FieldCondition(
                key=field_name,
                match=models.MatchAny(any=value)
            )
            if is_must_field:
                must_conditions.append(condition)
            else:
                should_conditions.append(condition)

            # If the value is single (string, number, bool)
        else:
            condition = models.FieldCondition(
                key=field_name,
                match=models.MatchValue(value=value)
            )
            if is_must_field:
                must_conditions.append(condition)
            else:
                should_conditions.append(condition)

    query_filter = models.Filter(
        must=must_conditions if must_conditions else None,
        should=should_conditions if should_conditions else None
    )

    # 2. FIX: automatically determine the exact vector names from the Qdrant collection schema
    col_info = await client.get_collection(collection_name)
    vectors_config = col_info.config.params.vectors
    sparse_config = col_info.config.params.sparse_vectors

    # Dynamically find the dense vector name (it carries the long technical model name)
    dense_vector_name = ""
    if hasattr(vectors_config, 'map') and vectors_config.map:
        dense_vector_name = list(vectors_config.map.keys())[0]
    elif isinstance(vectors_config, dict) and vectors_config:
        dense_vector_name = list(vectors_config.keys())[0]

    # Dynamically find the sparse vector name
    sparse_vector_name = "fast-sparse-bm25"  # default value
    if sparse_config and isinstance(sparse_config, dict):
        sparse_vector_name = list(sparse_config.keys())[0]

    # 3. Generate the embeddings locally
    _init_encoders()

    dense_vector = next(dense_encoder.embed([query_text])).tolist()

    sparse_res = next(sparse_encoder.embed([query_text]))
    qdrant_sparse_vector = models.SparseVector(
        indices=sparse_res.indices.tolist(),
        values=sparse_res.values.tolist()
    )

    logger_info(
        f"🔍 Qdrant search, query filter: {query_filter}"
    )

    # 4. Run the vector query with the exact system vector names
    response = await client.query_points(
        collection_name=collection_name,
        prefetch=[
            # First prefetch: search by dense semantic vectors
            models.Prefetch(
                query=dense_vector,
                using=dense_vector_name,  # now the exact name will be here, e.g. "fast-dense-..."
                limit=limit * 2,
                filter=query_filter,
                # Cut off everything with similarity below 45-50% (for cosine distance)
                # score_threshold=0.45
            ),
            # Second prefetch: search by sparse vectors (BM25)
            models.Prefetch(
                query=qdrant_sparse_vector,
                using=sparse_vector_name,  # the exact sparse vector name
                limit=limit * 2,
                filter=query_filter,
                # Cut off junk BM25 (if the keyword is not found in the text at all)
                # score_threshold=0.1
            )
        ],
        query=models.FusionQuery(fusion=models.Fusion.RRF),  # type: ignore
        limit=limit
    )

    return response.points


async def qdrant_remove_by(collection_name: str, metadata: dict, metadata_filter: dict[str, Any]) -> Any:
    """
    Dynamic deletion of points from Qdrant by the given metadata filters.
    All passed filters are joined by a logical AND (must).

    Search: delete qdrant points by metadata filter, remove vectors matching conditions, drop points joined by must

    """
    _lazy('models')
    client: AsyncQdrantClient = _qdrant_db_get_client()

    if not await client.collection_exists(collection_name):
        return None

    collection_metadata = metadata

    must_conditions = []

    # 2. Build the hard filters for deletion
    for field_name, value in metadata_filter.items():
        if value is None:
            continue

        # Check that the field exists in the metadata, to avoid Qdrant errors
        if field_name not in collection_metadata:
            continue

        # List handling (deletion by a matching item in the tags array)
        if isinstance(value, list):
            for item in value:
                must_conditions.append(
                    models.FieldCondition(
                        key=field_name,
                        match=models.MatchValue(value=item)
                    )
                )
        # Single-value handling (girl_id, category and others)
        else:
            must_conditions.append(
                models.FieldCondition(
                    key=field_name,
                    match=models.MatchValue(value=value)
                )
            )

    # If the filters did not form, abort the run,
    # so as not to accidentally clean the whole collection at once
    if not must_conditions:
        logger_info(f"Prevented a full clean of collection '{collection_name}': empty delete filter.")
        return None

    query_filter = models.Filter(must=must_conditions)

    # 3. Perform the deletion
    logger_info(f"Qdrant remove: collection_name={collection_name}, filter={metadata_filter}")

    response = await client.delete(
        collection_name=collection_name,
        points_selector=models.FilterSelector(filter=query_filter)
    )

    return response


def _qdrant_db_get_client() -> AsyncQdrantClient:
    """
    Creates and returns the Qdrant client (Singleton).
    """
    global qdrant_client
    _lazy('AsyncQdrantClient')
    if qdrant_client:
        return qdrant_client

    qdrant_client = AsyncQdrantClient(host="qdrant", port=6333)
    if not qdrant_client:
        raise Exception("Failed to create Qdrant client")
    return qdrant_client


def _init_encoders():
    """
    Initializes the local fastembed encoders exactly once.
    """
    global dense_encoder, sparse_encoder
    _lazy('TextEmbedding', 'SparseTextEmbedding')
    if dense_encoder is None:
        dense_encoder = TextEmbedding(model_name=EMBEDDING_MODEL)
    if sparse_encoder is None:
        sparse_encoder = SparseTextEmbedding(model_name=SPARSE_MODEL)
