# Qdrant store — save documents, search hybrid, remove by metadata

> A small async wrapper over a Qdrant collection: documents are embedded locally, stored with a
> deterministic id and a payload built from the metadata schema, searched by dense and sparse
> vectors together, and removed only by an explicit filter.

Search: qdrant vector store save search, qdrant hybrid dense sparse search, delete qdrant points by metadata filter, deterministic vector ids

## 1. Purpose

`qdrant_save` validates every record against the collection metadata and upserts documents.
`qdrant_search` runs a hybrid query with a dense multilingual model and a sparse BM25 model.
`qdrant_remove_by` deletes points matching a filter; an empty filter deletes nothing.

## 2. How to run

```python
from clacoto_tools.qdrant.qdrant import qdrant_save, qdrant_search, qdrant_remove_by

await qdrant_save('facts', metadata, [{'id': 7, 'document': 'text', 'tags': 'a, b'}])
points = await qdrant_search('query', 'facts', metadata, {'id': 7}, limit=5)
await qdrant_remove_by('facts', metadata, {'id': 7})
```

There is no CLI; the functions are async. The client connects to `qdrant:6333`.

## 3. How it works

- **Save.** The required text field is `document`; every field declared in `metadata` must be
  present, or a `KeyError` names the index and field. `tags` becomes a list. A truthy `id` field
  yields a UUID5 from `fact_id_<id>`; without it the id is derived from the document text and a
  warning is logged. The batch is sent with the dense and sparse models configured on the client.
- **Search.** The dense vector is `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`,
  the sparse model is `Qdrant/bm25`. Filter fields whose metadata `table_name` is `fact` and whose
  name ends in `_id`, or is `id`, `document_id` or `tags`, become mandatory `must` conditions; all
  other fields become `should`, which lifts results without narrowing them. A missing collection
  returns an empty list. Vector names are read from the collection schema.
- **Remove.** Every supplied filter becomes a mandatory condition; a list value is matched item by
  item. A missing collection or a filter that builds no condition returns `None` instead of
  clearing the collection.

## 4. Known problems

1. **`HF_HUB_OFFLINE=1` is set at import.** If the model weights are not cached, search fails and
   will not download them.
2. **The heavy stack is lazy**: `qdrant_client` and `fastembed` load on first use, not at import.
3. **Only `_id`-like fields narrow results**; a filter on another field changes ordering only.
4. **An empty delete filter is refused** on purpose; pass at least one declared field.
5. **The client host and port are hard-coded** (`qdrant`, 6333); there is no setting here.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c76cb3b2
qdrant        ed65319b
-->
