"""Candidate-only, read-only paired proto benchmark. Reuse #359 scoring and canary."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from urllib.parse import quote

from scripts.proto_bench import (
    DEFAULT_DATASET,
    FROZEN_CANARY_30_IDS,
    SPAN_RE,
    score_retrieval,
    validate_benchmark_dsn,
)

SHA = '9a29df580f0629de7e47cb2d8ddb59a9c2783fc6'
DATASET_SHA = 'd6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442'
DB = 'hermes_memory_eval_lme500_v30_9a29df58'
ROLE = 'castellan_eval_9a29df58'
CHECKPOINT = Path.home() / 'Documents/Codex/hermes-memory/docs/evals/longmemeval/500_run/artifacts/full-c3-v25/lme_full_ingest_checkpoint.json'
CACHE = str(Path.home() / '.hermes/hermes-librarian/models')


def evidence_signature(block, status, route, count, sources):
    return {'sha256': hashlib.sha256(block.encode()).hexdigest(),
            'ordered_ids': [int(x) for x in SPAN_RE.findall(block)],
            'status': status, 'route': route, 'recall_count': count,
            'recall_src': list(sources)}


def compare(left, right):
    return {key: left[key] == right[key] for key in left.keys() | right.keys()}


def select_questions(dataset, canary):
    index = {q['question_id']: q for q in dataset}
    if len(dataset) != 500 or len(index) != 500:
        raise ValueError('Expected 500 unique questions')
    chosen = [index[qid] for qid in FROZEN_CANARY_30_IDS] if canary else dataset
    if canary and (len(chosen) != 30 or sorted(Counter(q['question_type'] for q in chosen).values()) != [5]*6):
        raise ValueError('Invalid balanced canary')
    return chosen


async def run(canary, output, mlflow_options=None):
    import asyncpg

    from castellan import AuthorityPolicy, CastellanConfig, open_castellan, prefetch
    from castellan._prefetch import _PrefetchSettings
    from hermes_librarian.config import HermesLibrarianConfig
    from hermes_librarian.embed import Embedder
    from hermes_librarian.provider import HermesLibrarianMemoryProvider
    from hermes_librarian.store import Store
    assert subprocess.check_output(['git','rev-parse','HEAD'], text=True).strip() == SHA
    raw = DEFAULT_DATASET.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == DATASET_SHA
    dataset = json.loads(raw)
    chosen = select_questions(dataset, canary)
    checkpoint = CHECKPOINT.read_bytes()
    owners = json.loads(checkpoint)['owner_map']
    assert len(owners) == len(set(owners.values())) == 500
    assert set(owners) == {q['question_id'] for q in dataset}
    pw = (Path.home()/'.cache/castellan-mvp-eval-9a29df58.credential').read_text()
    dsn = f'postgresql://{ROLE}:{quote(pw,safe="")}@127.0.0.1:5453/{DB}'
    validate_benchmark_dsn(dsn)
    settings = _PrefetchSettings(prefetch_timeout_s=15.0, span_chars=400, full_span_cap=8)
    cfg = HermesLibrarianConfig(dsn=dsn, embed_url='', **asdict(settings))
    os.environ['FASTEMBED_CACHE_PATH'] = CACHE
    config = CastellanConfig.from_environment({'CASTELLAN_PG_PASSWORD': pw},
        host='127.0.0.1', port=5453, user=ROLE, database=DB, embed_cache_dir=CACHE,
        open_timeout_s=20)
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=2,
                                     server_settings={'default_transaction_read_only':'on'})
    records = []
    try:
        async with pool.acquire() as conn:
            assert await conn.fetchval('select current_database()') == DB
            assert await conn.fetchval('show default_transaction_read_only') == 'on'
            assert await conn.fetchval('select not rolsuper from pg_roles where rolname=current_user')
            assert not await conn.fetchval("select has_table_privilege(current_user,'conversations','INSERT,UPDATE,DELETE,TRUNCATE')")
            versions = sorted(str(r['version']) for r in await conn.fetch('select version from migration_history'))
            assert 'V30' in versions
            counts = await conn.fetch('select agent_identity,count(*) as n from conversations group by agent_identity')
            assert set(r['agent_identity'] for r in counts) == set(owners.values())
            assert sum(r['n'] for r in counts) == 241342
        provider = HermesLibrarianMemoryProvider(config=cfg)
        provider.store = Store(pool, cfg.graph, embed_model=cfg.embed_model, embed_dim=cfg.embed_dim,hnsw_ef_search=100)
        provider.embedder = Embedder('', cfg.embed_model, cfg.embed_dim)
        async def legacy(owner, query):
            provider._agent_identity = owner
            start = time.perf_counter()
            block = await provider._aprefetch(query)
            elapsed = (time.perf_counter()-start)*1000
            return block, evidence_signature(block, provider.last_prefetch_outcome, provider.last_route,
                                             provider._last_recall_count, provider._last_recall_src), elapsed
        async def core(owner, query):
            policy = AuthorityPolicy()
            caller = policy.issue_subject('paired-proto-bench')
            policy.grant(caller, owner=owner, scope='notes', actions=('open','prefetch'))
            async with open_castellan(config=config, policy=policy, caller=caller, version='0.1',
                    principal='python', owner=owner, scope='notes', prefetch_settings=settings) as handle:
                start = time.perf_counter()
                result = await prefetch(handle, caller, query=query)
                elapsed = (time.perf_counter()-start)*1000
            block = result.rendered_evidence
            return block, evidence_signature(block, result.status, result.route,
                                             result.recall_count, result.recall_src), elapsed
        owner = owners[chosen[0]['question_id']]
        for arm in (legacy,core):
            _, sig, _ = await arm(owner,'warmup')
            assert sig['status'] in ('ok','empty'), ('warmup failed', arm.__name__,sig['status'])
        meta = {'candidate_sha': SHA, 'dataset_sha256': DATASET_SHA,
                'checkpoint_sha256': hashlib.sha256(checkpoint).hexdigest(), 'database': DB,
                'schema_versions': versions,'settings':asdict(settings),'embedding':'local nomic-embed-text/768',
                'arms':['HermesLibrarianMemoryProvider._aprefetch','castellan.open_castellan + castellan.prefetch'],
                'mode':'canary' if canary else 'full', 'paid_calls':0,'owner_count':500,'turn_count':241342}
        for i,q in enumerate(chosen):
            owner = owners[q['question_id']]
            arms = (legacy,core) if i%2==0 else (core,legacy)
            actual = {}
            for arm in arms:
                block,sig,elapsed = await arm(owner,q['question'])
                async with pool.acquire() as conn:
                    rows = await conn.fetch('select id,session_id,agent_identity,content from conversations where id=any($1)',sig['ordered_ids']) if sig['ordered_ids'] else []
                resolved = {r['id'] for r in rows if r['agent_identity']==owner}
                actual[arm.__name__] = {**sig,'latency_ms':elapsed,'metrics':score_retrieval(q,block,rows,owner,k=8),
                    'all_refs_owner_resolved':set(sig['ordered_ids'])==resolved}
            l,c = actual['legacy'],actual['core']
            match = compare({k:v for k,v in l.items() if k!='latency_ms'}, {k:v for k,v in c.items() if k!='latency_ms'})
            valid = all(a['status'] in ('ok','empty') and a['all_refs_owner_resolved'] for a in (l,c))
            records.append({'question_id':q['question_id'],'question_type':q['question_type'],**actual,'match':match,'valid':valid})
            print(f'{i+1}/{len(chosen)} {q["question_id"]}: match={all(match.values())} valid={valid}',flush=True)
            output.write_text(json.dumps({'meta':meta,'results':records},indent=2))
        parity = sum(r['valid'] and all(r['match'].values()) for r in records)
        print(f'Paired parity: {parity}/{len(chosen)}',flush=True)
        ok = parity == len(chosen)
        if mlflow_options is not None and not mlflow_options.no_mlflow:
            # The results file has been written above; log it through the shared logger.
            from scripts.castellan_mlflow_log import MLflowLogError, log_results_file
            try:
                log_results_file(output, tracking_uri=mlflow_options.mlflow_uri,
                                 experiment=mlflow_options.mlflow_experiment,
                                 qualification=mlflow_options.qualification)
            except MLflowLogError as ex:
                print(f'ERROR: {ex}', file=__import__('sys').stderr)
                return False
        return ok
    finally:
        await pool.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--canary',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--no-mlflow',action='store_true',help='Disable MLflow logging')
    parser.add_argument('--qualification',action='store_true',
                        help='Qualification run: exit non-zero if any MLflow write or read-back fails')
    parser.add_argument('--mlflow-uri',default=None,
                        help='Castellan MLflow server (default $CASTELLAN_MLFLOW_URI or http://127.0.0.1:5001)')
    parser.add_argument('--mlflow-experiment',default=None,help='Override MLflow experiment')
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit('Refusing to overwrite evidence')
    raise SystemExit(0 if asyncio.run(run(args.canary,args.output,args)) else 1)
