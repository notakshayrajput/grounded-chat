"""Offline coverage for cloud configuration and safe index publication."""

import os
import unittest
import warnings
from pathlib import Path
from unittest.mock import patch

from qdrant_client import QdrantClient, models

import publish_index
import vector_store


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "QDRANT_URL": "", "QDRANT_API_KEY": "", "WEBSITE_HOSTNAME": "", "WEBSITE_INSTANCE_ID": "",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_azure_never_falls_back_to_local_storage(self):
        with patch.dict(os.environ, {"WEBSITE_HOSTNAME": "example.azurewebsites.net"}):
            with self.assertRaisesRegex(RuntimeError, "Azure requires"):
                vector_store.open_database(local_path=Path("storage"))

    def test_cloud_requires_both_settings_and_https(self):
        for url, key in [("https://cluster.example", ""), ("", "secret"),
                         ("http://cluster.example", "secret"),
                         ("https://user:password@cluster.example", "secret"),
                         ("https://cluster.example?api_key=secret", "secret")]:
            with self.subTest(url=url), patch.dict(os.environ, {"QDRANT_URL": url, "QDRANT_API_KEY": key}):
                with self.assertRaisesRegex(RuntimeError, "HTTPS"):
                    vector_store.open_database()

    def test_cloud_does_not_need_a_local_database(self):
        with patch.dict(os.environ, {"QDRANT_URL": "https://cluster.example:6333", "QDRANT_API_KEY": "secret"}):
            with patch.object(vector_store, "QdrantClient") as factory:
                vector_store.open_database(local_path=Path("does-not-exist"))
                factory.assert_called_once_with(url="https://cluster.example:6333", api_key="secret",
                                                timeout=15, prefer_grpc=False)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.source = QdrantClient(":memory:")
        self.target = QdrantClient(":memory:")
        self.addCleanup(self.source.close)
        self.addCleanup(self.target.close)
        self.source.create_collection("knowledge_base", vectors_config=models.VectorParams(
            size=1536, distance=models.Distance.COSINE))
        self.source.upsert("knowledge_base", points=[models.PointStruct(
            id=1, vector=[1.0] + [0.0] * 1535,
            payload={"text": "Example", "scope": "personal", "source": "profile.md", "page": None})])
        self.warnings = warnings.catch_warnings()
        self.warnings.__enter__()
        warnings.filterwarnings("ignore", message="Payload indexes have no effect in the local Qdrant")
        self.addCleanup(self.warnings.__exit__, None, None, None)

    def test_copies_vectors_and_payload_then_switches_alias(self):
        name = publish_index.publish(self.source, self.target)
        result = self.target.retrieve("knowledge_base", ids=[1], with_vectors=True)[0]
        self.assertEqual(result.payload["scope"], "personal")
        self.assertEqual(result.vector, [1.0] + [0.0] * 1535)
        self.assertEqual(self.target.get_aliases().aliases[0].collection_name, name)
        second = publish_index.publish(self.source, self.target)
        self.assertNotEqual(second, name)
        self.assertTrue(self.target.collection_exists(name))
        self.assertEqual(self.target.get_aliases().aliases[0].collection_name, second)

    def test_failed_upload_preserves_live_alias(self):
        original = publish_index.publish(self.source, self.target)
        with patch.object(self.target, "upsert", side_effect=RuntimeError("connection lost")):
            with self.assertRaisesRegex(RuntimeError, "connection lost"):
                publish_index.publish(self.source, self.target)
        self.assertEqual(self.target.get_aliases().aliases[0].collection_name, original)

    def test_failed_verification_preserves_live_alias(self):
        original = publish_index.publish(self.source, self.target)
        with patch.object(self.target, "count", return_value=models.CountResult(count=0)):
            with self.assertRaisesRegex(RuntimeError, "verification failed"):
                publish_index.publish(self.source, self.target)
        self.assertEqual(self.target.get_aliases().aliases[0].collection_name, original)

    def test_refuses_to_replace_existing_physical_collection(self):
        self.target.create_collection("knowledge_base", vectors_config=models.VectorParams(
            size=1536, distance=models.Distance.COSINE))
        with self.assertRaisesRegex(RuntimeError, "left unchanged"):
            publish_index.publish(self.source, self.target)
        self.assertEqual(len(self.target.get_collections().collections), 1)


if __name__ == "__main__":
    unittest.main()
