"""Copy local vectors to Qdrant Cloud, switching the live alias only after verification."""

from contextlib import closing
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from qdrant_client import QdrantClient, models

from create_index import COLLECTION_NAME, VECTOR_SIZE, get_database_path
from vector_store import open_database


def publish(source, target):
    if not source.collection_exists(COLLECTION_NAME):
        raise RuntimeError("Run create_index.py before publishing the index.")
    count = source.count(COLLECTION_NAME, exact=True).count
    if not count:
        raise RuntimeError("The local index is empty; the live index is unchanged.")
    config = source.get_collection(COLLECTION_NAME).config.params.vectors
    if not isinstance(config, models.VectorParams) or config.size != VECTOR_SIZE:
        raise RuntimeError("The local index has an incompatible vector configuration.")
    aliases = {alias.alias_name: alias.collection_name for alias in target.get_aliases().aliases}
    if COLLECTION_NAME not in aliases and target.collection_exists(COLLECTION_NAME):
        raise RuntimeError("The remote knowledge_base name is a collection, not an alias. It was left unchanged.")
    name = f"{COLLECTION_NAME}_{uuid4().hex}"
    target.create_collection(collection_name=name, vectors_config=config)
    # Qdrant Cloud strict mode requires indexes for every filtered payload field.
    target.create_payload_index(name, field_name="scope", field_schema=models.PayloadSchemaType.KEYWORD, wait=True)
    copied = 0
    offset = None
    while True:
        records, offset = source.scroll(COLLECTION_NAME, limit=64, offset=offset,
                                        with_vectors=True, with_payload=True)
        points = [models.PointStruct(id=item.id, vector=item.vector, payload=item.payload) for item in records]
        if points:
            target.upsert(name, points=points, wait=True)
            copied += len(points)
        if offset is None:
            break
    if copied != count or target.count(name, exact=True).count != count:
        raise RuntimeError("Remote index verification failed; the live alias is unchanged.")
    operations = []
    if COLLECTION_NAME in aliases:
        operations.append(models.DeleteAliasOperation(delete_alias=models.DeleteAlias(alias_name=COLLECTION_NAME)))
    operations.append(models.CreateAliasOperation(create_alias=models.CreateAlias(
        collection_name=name, alias_name=COLLECTION_NAME)))
    target.update_collection_aliases(change_aliases_operations=operations)
    print(f"Published {copied} chunks. Live alias: {COLLECTION_NAME}; collection: {name}")
    print("Existing remote collections were retained for rollback. No embedding calls were made.")
    return name


def main():
    load_dotenv(Path(__file__).with_name(".env"))
    path = get_database_path()
    if not path.exists():
        raise RuntimeError("Run create_index.py before publishing the index.")
    with closing(open_database(require_remote=True)) as target:
        with closing(QdrantClient(path=str(path))) as source:
            publish(source, target)


if __name__ == "__main__":
    main()
