from backend.api.v1.projects import is_supported_video_name


def test_upload_accepts_the_studio_container_list():
    for name in (
        'episode.mp4', 'episode.MOV', 'episode.mkv', 'episode.webm', 'episode.avi',
        'episode.m4v', 'episode.flv', 'episode.ts', 'episode.MTS', 'episode.m2ts',
        'episode.mpg', 'episode.mpeg', 'episode.wmv',
    ):
        assert is_supported_video_name(name), name


def test_upload_still_rejects_unknown_containers():
    for name in ('episode.exe', 'episode.tsv', 'episode', '', None):
        assert not is_supported_video_name(name), name
