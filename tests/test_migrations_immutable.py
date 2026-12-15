"""Released migrations are immutable: the migrator stores a sha256 of each file.

The v1.8.0 rename first changed a comment in V27, which made every upgrade from
v1.7.2 fail with "checksum mismatch for V27". Migrations shipped in v1.7.2 must
stay byte-identical; new migrations may be added.
"""

import hashlib
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parents[1] / "sql" / "migrations"

V172_SHA256 = {
    "V1__vector_age.sql": "0d162a318c163a201787113f144022cb382113fbdf6b671f660f738d9704ba7e",
    "V2__librarian_chunks.sql": "5545f19f6304421a9bce4668a5af22b582a85365132559da539124a82bda0bdd",
    "V3__audit.sql": "c1509b03942315632554072e97ffd24f38ca6714c9ed291f0f295503c605758e",
    "V6__fix_memory_entries_conflict_target.sql": "86adc362a2817076ccae8881980399b023c9a05ff5616deb5cea04a2ce5183a8",
    "V7__canonical_md5_dedup.sql": "95949cb6b9d25dce8a2a7c240be699fd82d66cae5e526b1d3fd7612e36dd7aa3",
    "V8__bridge_canonical_alias.sql": "cec5a5866e5c6d813f99cc6dffac193e5c977bf0a5b81eb7bef374e335105d99",
    "V9__noun_passport_semantic_edge.sql": "c9c74f0db5295b3bbc9a744a1b97cb1335105bb9db30cf30ca927c5e0104709e",
    "V10__embed_model_version.sql": "a264c74f25da0edd37d4de0f0639e24556d82bfc09abc6a30a86263c27451333",
    "V11__drain_status.sql": "98808819a308161f36f47f349699830b7be1ab9d8de33edc9de2a81c643fe20d",
    "V12__span_claims_uptake.sql": "ee1242198487f34f164ad347a5840e98abe7ad1846cce8715e00aec965f56f80",
    "V13__claim_canons.sql": "8f38f2ed3241ecd245fa9abbe3ca30613d8fe6b7c42a19e2a26e1535e5cf5705",
    "V14__claims_status.sql": "ad629d4e4b911f53ce7dce53196c4bf7632dea02cc829877572a43bde1bd56d4",
    "V15__claim_live_key.sql": "06045bce677eb9ac1180ad7290ecf6c61ed5c6d637a6edafb193fa5582c58ab3",
    "V16__write_outbox.sql": "2469f95721db723f3260055971e5c04daf62c299a11e5cda8909175a5e01319b",
    "V17__outbox_idempotency.sql": "c9087a0674eac7896a83c011f255238f7b93c398113b5660e370e51b8848633d",
    "V18__claims_evidence.sql": "a3e2628eb32025ff872f5ad0cfa02afdd99f9f27dd10873d24427a34d1d30b4b",
    "V19__durable_job.sql": "def2dd80f8e1634c886aae01df023943b9213441e1bd8c5444ff683efe40ef32",
    "V20__retrieval_shadow.sql": "91eac7cb2d1179c504dd5e4a49946e1cc2203d434e80e413a7cd179bd6ee7368",
    "V21__retrieval_indexes.sql": "0cd80c9b0d3ea8ff470483b1724df15f8d911ce1e4313aa757f52bd25fea53b0",
    "V22__document_speaker.sql": "3070c7f93875e071afe9aa3e1a6f6d2981cdc131f1613132f8bb9fe3ba6df5bd",
    "V23__work_memory.sql": "960f45925cef5f61cff40ad34c50a4b9c02fa11cdedeeb22cbc919da6f5d3985",
    "V24__noun_label_slug_index.sql": "58c45a3804722e7357ac74883375e09159115705d4a4e7dbef09dc370068e35c",
    "V25__age_hot_path_indexes.sql": "4b6bab19cfac79b616e8fcbcea5752fec86a7f0fd62c43b6ddeca5e7c3785611",
    "V26__quantity_span.sql": "3756742a07059008526a8303e0ec55122db14dd7e658f3ce0073bbd1f0ffbb6e",
    "V27__content_tsv.sql": "d823087c91c7c215528561505b52554448eedaad8f5f6b846dc8184872761a27",
}


def test_migrations_released_in_v172_are_byte_identical():
    changed = []
    for name, want in V172_SHA256.items():
        path = MIGRATIONS / name
        if not path.exists():
            changed.append(f"{name}: missing")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != want:
            changed.append(f"{name}: content changed")
    assert not changed, changed
