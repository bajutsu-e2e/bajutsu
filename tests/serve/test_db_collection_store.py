"""The hosted per-org DB-backed CollectionStore (BE-0574): the same contract as the local file
store, scoped by org so one org never reads or deletes another's collection."""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from bajutsu.serve.collections import new_document
from bajutsu.serve.server.collection_store import DbCollectionStore
from bajutsu.serve.server.models import Base, Org


def _engine(serve_engine: Callable[..., Engine]) -> Engine:
    engine = serve_engine()
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(Org(id=o, slug=o, name=o) for o in ("acme", "globex"))
        session.commit()
    return engine


def test_a_collection_round_trips_and_lists_by_slug(serve_engine: Callable[..., Engine]) -> None:
    store = DbCollectionStore(_engine(serve_engine), "acme")
    doc = new_document("b", "B", "n")
    doc["members"] = [{"id": "m-1", "kind": "run", "run": "r1"}]
    store.save(new_document("c", "C", ""))
    store.save(doc)

    assert [d["slug"] for d in store.list()] == ["b", "c"]
    assert store.get("b") == doc


def test_saving_again_replaces_the_document(serve_engine: Callable[..., Engine]) -> None:
    store = DbCollectionStore(_engine(serve_engine), "acme")
    store.save(new_document("a", "One", ""))
    store.save(new_document("a", "Two", ""))

    assert [d["title"] for d in store.list()] == ["Two"]


def test_another_orgs_collection_is_invisible_and_undeletable(
    serve_engine: Callable[..., Engine],
) -> None:
    engine = _engine(serve_engine)
    acme, globex = DbCollectionStore(engine, "acme"), DbCollectionStore(engine, "globex")
    acme.save(new_document("a", "A", ""))

    assert globex.get("a") is None and globex.list() == []
    other_org_removed = globex.delete("a")
    removed = acme.delete("a")
    assert other_org_removed == (False, None)
    assert removed == (True, None) and acme.get("a") is None
