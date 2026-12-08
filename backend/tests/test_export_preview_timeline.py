from backend.services.studio import publishing


def test_public_export_reconstructs_scene_offsets_without_exposing_snapshot(monkeypatch, tmp_path):
    from backend.services.studio import jobs

    monkeypatch.setattr(jobs, 'source', lambda _: tmp_path / 'missing-source.mp4')
    monkeypatch.setattr(publishing, 'export_cover_file', lambda *_: (_ for _ in ()).throw(FileNotFoundError()))
    job = {
        'job_id': 'a' * 32,
        'status': 'completed',
        'title': 'Old export',
        'snapshot': {'scenes': [{'start': 12.4, 'end': 14.72}, {'start': 3, 'end': 4}]},
        'result': {'duration': 3.33},
    }

    public = publishing.public_job('p1', job)

    assert 'snapshot' not in public
    assert public['preview_timeline'] == [(12.4, 14.72, 0), (3, 4, 70 / 30)]
    assert public['result'] == job['result']
    assert 'preview_timeline' not in job['result']


def test_public_export_keeps_offsets_recorded_during_render(monkeypatch):
    monkeypatch.setattr(publishing, 'export_cover_file', lambda *_: (_ for _ in ()).throw(FileNotFoundError()))
    spans = [[3, 6.8, 0], [12, 14, 3.8]]
    job = {
        'job_id': 'b' * 32,
        'status': 'completed',
        'title': 'New export',
        'snapshot': {'scenes': [{'start': 12, 'end': 14}]},
        'preview_timeline': spans,
        'result': {'duration': 5.8},
    }

    public = publishing.public_job('p1', job)

    assert public['preview_timeline'] == spans
    assert public['result'] == {'duration': 5.8}


def test_public_export_reads_preview_offsets_previously_stored_in_result(monkeypatch):
    monkeypatch.setattr(publishing, 'export_cover_file', lambda *_: (_ for _ in ()).throw(FileNotFoundError()))
    spans = [[4, 7, 0]]
    job = {
        'job_id': 'c' * 32,
        'status': 'completed',
        'title': 'Previously saved export',
        'result': {'duration': 3, 'preview_timeline': spans},
    }

    public = publishing.public_job('p1', job)

    assert public['preview_timeline'] == spans
    assert public['result'] == {'duration': 3}
    assert job['result']['preview_timeline'] == spans


def test_public_export_clamps_and_drops_legacy_scenes_before_computing_offsets(monkeypatch, tmp_path):
    from backend.services import publish_export
    from backend.services.studio import jobs

    source = tmp_path / 'source.mp4'
    source.touch()
    monkeypatch.setattr(jobs, 'source', lambda _: source)
    monkeypatch.setattr(publish_export, '_probe', lambda _: {'video_duration': 10, 'duration': 12})
    monkeypatch.setattr(publishing, 'export_cover_file', lambda *_: tmp_path / 'missing.jpg')
    job = {
        'job_id': 'd' * 32,
        'status': 'completed',
        'title': 'Clamped export',
        'snapshot': {'scenes': [{'start': 9, 'end': 11}, {'start': 10.5, 'end': 11}, {'start': 2, 'end': 3}]},
        'result': {'duration': 2},
    }

    assert publishing.public_job('p1', job)['preview_timeline'] == [(9, 10, 0), (2, 3, 1)]


def test_failed_legacy_source_probe_is_retried_then_cached(monkeypatch, tmp_path):
    from backend.services import publish_export
    from backend.services.studio import jobs

    source = tmp_path / 'source.mp4'
    source.touch()
    monkeypatch.setattr(jobs, 'source', lambda _: source)
    probe_results = iter([{}, {'video_duration': 10}])
    monkeypatch.setattr(publish_export, '_probe', lambda _: next(probe_results))
    job = {'snapshot': {'scenes': [{'start': 9, 'end': 12}, {'start': 1, 'end': 2}]}}
    assert publishing._legacy_preview_timeline('p1', job)[1][2] == 3
    assert publishing._legacy_preview_timeline('p1', job)[1][2] == 1
    assert publishing._legacy_preview_timeline('p1', job)[1][2] == 1


def test_workspace_shares_one_failed_probe_across_all_legacy_exports(monkeypatch, tmp_path):
    from backend.services import publish_export
    from backend.services.studio import jobs

    source = tmp_path / 'source.mp4'
    source.touch()
    monkeypatch.setattr(jobs, 'source', lambda _: source)
    monkeypatch.setattr(publishing, 'export_cover_file', lambda *_: tmp_path / 'missing.jpg')
    calls = []

    def probe(path):
        calls.append(path)
        return {} if len(calls) == 1 else {'video_duration': 10}

    monkeypatch.setattr(publish_export, '_probe', probe)
    history = [{'job_id': f'{i:032x}', 'status': 'completed', 'title': 'Old export',
                'snapshot': {'scenes': [{'start': 9, 'end': 12}, {'start': 1, 'end': 2}]}}
               for i in range(10)]
    assert [job['preview_timeline'][1][2] for job in publishing.public_jobs('p1', history)] == [3] * 10
    assert calls == [source]
    assert [job['preview_timeline'][1][2] for job in publishing.public_jobs('p1', history)] == [1] * 10
    assert calls == [source, source]
