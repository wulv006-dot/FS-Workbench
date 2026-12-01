"""Stage only the existing FS owner's history grants, host purpose check and native reader. No live writes."""
import argparse
import json
from pathlib import Path
import re
import tempfile

import capture_mmoexp_navigation_snapshot as capture
import prepare_order_email_knowledge as overlay


HISTORY_IDS = (
    'fs.decision.pmax-authority-20261023', 'fs.decision.aion2-distribution-20261023',
    'fc.pricing.decision.three-platform-100k', 'fs.experience.archive-cycle',
    'fc.pricing.experience.platform-discount', 'fc.evolutions.experience.current-state-cutover',
    'fc.pricing.experience.lootbar-source-availability', 'fc.history.natural-1821',
)


def public_rows(publisher, index):
    return publisher.owner_history_rows(index, HISTORY_IDS)


def prepare(root, snapshot, output, commit, *, manifest_sha=None):
    root, snapshot, output = (Path(p).absolute() for p in (root, snapshot, output))
    if not re.fullmatch('[a-f0-9]{40}', commit):
        raise ValueError('full_source_commit_required')
    if output.exists() or output.is_symlink() or output == snapshot or snapshot in output.parents or output in snapshot.parents:
        raise ValueError('choose_new_stage_outside_snapshot')
    read = (capture.verified_public_reader(root, commit, manifest_sha, owner_history=True)
            if manifest_sha is not None else overlay.git_bytes)
    publisher = overlay.pinned_module(root, commit, capture.KNOWLEDGE_PUBLISHER, source_reader=read)
    public = public_rows(publisher, json.loads(read(root, commit, 'knowledge/index.json')))
    # Local Git mode provides the same full source proof produced during public pack export.
    if manifest_sha is None:
        for row in public:
            source = row['source']
            if overlay.sha(overlay.normalized(read(root, commit, source['path']), source)) != source['sha256']:
                raise ValueError('owner_history_git_source_changed:' + row['id'])
    original = overlay.bound(snapshot, 'policy.json').read_bytes()
    policy = json.loads(original)
    manager = publisher.manager_route(policy)
    index_raw = overlay.bound(snapshot, manager['catalog']).read_bytes()
    prior_index = json.loads(index_raw)
    if prior_index.get('release_state') != 'published' or overlay.sha(index_raw) != manager['sha256']:
        raise ValueError('owner_history_snapshot_cas')
    live_rows = public_rows(publisher, prior_index)
    release = publisher.OWNER_HISTORY_RELEASE + '-' + commit
    preflight, _ = overlay.shared_preflight(root, snapshot, commit, release, retain_baseline=True)
    protected = dict(preflight['protected'])
    if manager.get('baseline_compatibility') != {'mode': 'retain_full_baseline', 'sha256': protected[overlay.BASELINE_TARGET]}:
        raise ValueError('owner_history_retained_baseline_changed')
    for row in live_rows:
        path = prior_index['source_root'] + '/' + row['source']['path']
        overlay.relative(path)
        if (not path.startswith('knowledge-releases/') or overlay.FS_RUNTIME_ROOT + path not in protected
                or not set(manager['modules']).intersection(row['modules'])):
            raise ValueError('owner_history_source_out_of_scope')
    before = manager.get(publisher.PRIVATE_HISTORY_FIELD, [])
    if not isinstance(before, list) or before:
        raise ValueError('owner_history_already_granted_reconcile_original')
    if set(HISTORY_IDS).intersection(manager['entry_ids']) or set(HISTORY_IDS).intersection(manager.get('history_entry_ids', ())):
        raise ValueError('owner_history_current_grant')
    manager[publisher.PRIVATE_HISTORY_FIELD] = sorted(HISTORY_IDS)
    payloads = {publisher.NATIVE_FILE: read(root, commit, capture.NATIVE_SOURCE),
                publisher.HOST_FILE: read(root, commit, capture.HOST_SOURCE),
                publisher.POLICY_FILE: overlay.encoded(policy)}
    before_hashes = {name: protected.pop(publisher.HISTORY_TARGETS[name])
                     for name in (publisher.NATIVE_FILE, publisher.HOST_FILE)}
    before_hashes[publisher.POLICY_FILE] = overlay.sha(original)
    manifest = dict(schemaVersion=1, scope=publisher.SCOPE, knowledgeOnly=True, knowledgeRelease=release,
                    sourceCommit=commit, releaseReady=False, businessWrites=False, timersChanged=False,
                    imageId=overlay.PUBLISHER_IMAGE, runtimeRequired=preflight['runtime'],
                    unchangedRequired=[dict(path=path, sha256=digest) for path, digest in sorted(protected.items())],
                    files=[dict(candidate=name, target=publisher.HISTORY_TARGETS[name], sha256=overlay.sha(data),
                                beforeSha256=before_hashes[name], owner='0:0', mode='0o644')
                           for name, data in payloads.items()])
    publisher.targets(manifest)
    # All adapters are original scoped publisher dependencies, separate from the write targets.
    sources = {'release.py': capture.KNOWLEDGE_PUBLISHER, 'release_readiness.py': publisher.READINESS_SOURCE,
               'release_adapter_base.py': 'releases/fs-dashboard/fs-business-baseline-20261021/deploy/release.py',
               'release_navigation_base.py': capture.BASE_PUBLISHER}
    files = {name: read(root, commit, path) for name, path in sources.items()}
    files.update({'evidence/policy.json': original, 'evidence/index.json': index_raw})
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        stage = Path(folder) / 'stage'
        stage.mkdir(mode=0o700)
        overlay.write_payloads(stage, files)
        overlay.write_payloads(stage / 'candidate', payloads)
        publisher.check_owner_history(manifest, stage)
        (stage / 'candidate-manifest.json').write_bytes(overlay.encoded(manifest))
        stage.rename(output)
    return dict(status='offline_candidate_not_published', stage=str(output), release=release, manifest=manifest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--offline-navigation-source-sha', help='Trusted SHA of the owner-history public files manifest')
    args = parser.parse_args()
    print(json.dumps(prepare(overlay.ROOT, args.snapshot, args.output, args.commit,
                            manifest_sha=args.offline_navigation_source_sha), ensure_ascii=False, indent=2))
