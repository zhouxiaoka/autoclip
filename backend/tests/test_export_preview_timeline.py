from backend.services.studio import publishing


def test_public_export_reconstructs_scene_offsets_without_exposing_snapshot(monkeypatch):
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
