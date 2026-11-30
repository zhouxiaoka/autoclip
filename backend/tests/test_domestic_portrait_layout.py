"""Regression tests for domestic platform portrait_layout override (crop vs blur)."""
from backend.services.studio.models import ImportOptions


def test_import_options_portrait_layout_defaults_auto_and_accepts_crop_or_blur():
    p_default = ImportOptions(platforms=['douyin'])
    assert p_default.portrait_layout == 'auto'
    p_crop = ImportOptions(platforms=['douyin', 'xiaohongshu'], portrait_layout='crop')
    assert p_crop.portrait_layout == 'crop'
    p_blur = ImportOptions(platforms=['tiktok'], portrait_layout='blur')
    assert p_blur.portrait_layout == 'blur'
