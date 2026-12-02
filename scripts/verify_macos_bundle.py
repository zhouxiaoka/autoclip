#!/usr/bin/env python3
"""Validate the shipped runtime without developer dependencies or model calls.

Produces isolated evidence in a new temporary directory. Does not install the
app, test native UI/updater/signatures, or evaluate creative/ad quality.
"""
import sys

# Must be set before interpreter startup (site imports can also write caches).
if not sys.dont_write_bytecode:
    raise SystemExit("Run bundled Python with -B to preserve signed resources.")

import os,json,subprocess,time,re

sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
from pathlib import Path
from urllib.request import urlopen
import argparse
import hashlib
import tempfile

from macos_release_contract import apply_release_launcher_env
from posthog_bundle_check import (
    assert_binary_contains_posthog_key,
    assert_packaged_telemetry_identity,
    macos_desktop_binary,
)

parser = argparse.ArgumentParser(description="Offline macOS bundled-runtime smoke check; run with the bundle's python/bin/python3.")
parser.add_argument('--resources', type=Path, required=True, help='App Contents/Resources/resources directory')
parser.add_argument('--output-parent', type=Path, default=Path(tempfile.gettempdir()))
args = parser.parse_args()
resources = args.resources.resolve(strict=True)
if not Path(sys.executable).resolve().is_relative_to(resources / 'python'):
    parser.error('Use the Python executable inside this bundle, not a development virtualenv.')
args.output_parent.mkdir(parents=True, exist_ok=True)
root = Path(tempfile.mkdtemp(prefix='autoclip-bundle-smoke-', dir=args.output_parent)).resolve()
print('Isolated evidence directory:', root, flush=True)
for required in ['backend/desktop_main.py', 'backend/core/event_catalog.json', 'backend/core/failure_messages.json', 'backend/assets/fonts/NotoSansSC-Medium.ttf', 'backend/assets/models/human_segmentation_pphumanseg_2023mar.onnx', 'ffmpeg/ffmpeg', 'ffmpeg/ffprobe']:
    if not (resources / required).is_file():
        parser.error('Missing bundled runtime file: ' + required)
os.environ.update(AUTOCLIP_DATA_DIR=str(root/'data'),AUTOCLIP_APP_DIR=str(root/'data'),AUTOCLIP_DESKTOP_MODE='true',AUTOCLIP_MODE='desktop',DATABASE_URL='sqlite:///'+str(root/'isolated.sqlite'),SENTRY_DSN='',AUTOCLIP_FFMPEG_PATH=str(resources/'ffmpeg/ffmpeg'),AUTOCLIP_FFPROBE_PATH=str(resources/'ffmpeg/ffprobe'))
(root/'data').mkdir(exist_ok=True);(root/'data/privacy.json').write_text('{"crash_reports":false}')
os.chdir(resources);sys.path.insert(0,str(resources))
import backend
assert Path(backend.__file__).resolve().is_relative_to(resources), "Backend imported outside the app bundle"
from backend.core.event_catalog import catalog_path, load_catalog
assert catalog_path() == resources/'backend/core/event_catalog.json'
assert load_catalog().get('events'), 'Bundled event catalog is unreadable'
from backend.utils.ffmpeg_utils import ytdlp_ffmpeg_options
from yt_dlp.utils._jsruntime import NodeJsRuntime
ytdlp_opts = ytdlp_ffmpeg_options()
assert Path(ytdlp_opts.get('ffmpeg_location', '')).resolve() == (resources/'ffmpeg/ffmpeg').resolve(), ytdlp_opts
node_path = (ytdlp_opts.get('js_runtimes') or {}).get('node', {}).get('path', '')
assert node_path and Path(node_path).resolve().is_relative_to(resources/'python'), ytdlp_opts
node_info = NodeJsRuntime(node_path).info
assert node_info is not None and node_info.supported, node_info
from backend.services.studio.models import Draft,Scene
from backend.services.studio.render import render_draft
from backend.services.studio.store import directory
from backend.services.studio.title_art import png_bytes
from backend.services.publish_export import _probe
pid='bundle-smoke';(directory(pid)/'raw').mkdir(parents=True,exist_ok=True)
(directory(pid)/'raw/input.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\n中文字幕测试 Subtitle OK\n',encoding='utf-8')
for style in ['comic','neon','arena','editorial','pixel','frosted']:
 assert png_bytes('极限过弯\nCAN YOU ESCAPE?',style,1080,1920,version=6).startswith(b'\x89PNG')
d=Draft(id='bundle',title='Bundle smoke',hook='极限过弯\nCAN YOU ESCAPE?',title_style='comic',title_template_version=6,title_motion=False,aspect='portrait',subtitles=True,scenes=[Scene(id='fixture',start=0,end=1)])
source=root/'fixture.mp4'
subprocess.run([str(resources/'ffmpeg/ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i',
                'testsrc2=size=640x360:rate=30:duration=1.2', '-f', 'lavfi', '-i',
                'sine=frequency=440:sample_rate=48000:duration=1.2', '-c:v', 'libx264',
                '-c:a', 'aac', '-shortest', str(source)], check=True, timeout=30)
render_draft(pid,source,d,'bundle-output',lambda _:None)
out=directory(pid)/'output/studio/bundle-output.mp4';info=_probe(out)
assert info['width']==1080 and info['height']==1920
assert .9 <= info['duration'] <= 1.1
from backend.services.studio.audio import has_audio
assert has_audio(out), 'Rendered original audio is missing'
# Exercise the real init path even when release secrets are absent. No-op
# transport prevents *all* Sentry network sends (sample rate 0 only stops traces).
bootstrap = '''
import functools, runpy
import sentry_sdk
from sentry_sdk.transport import Transport
class DiscardTransport(Transport):
    def capture_envelope(self, envelope):
        pass
sentry_sdk.init = functools.partial(sentry_sdk.init, transport=DiscardTransport)
runpy.run_module('backend.desktop_main', run_name='__main__')
'''
(root/'data/privacy.json').write_text('{"analytics":false,"crash_reports":true}')
# Direct python has neither launcher value, so the packaged gate refuses.
# Supply the release pair from the built app. No extra enable flag: source
# trees and pytest still return false inside init_sentry.
# Read the project key before the child env clears it. The assertion never prints it.
assert_binary_contains_posthog_key(macos_desktop_binary(resources), os.environ.get('VITE_PUBLIC_POSTHOG_KEY', ''))
child_env = apply_release_launcher_env(dict(
    os.environ, SENTRY_DSN='https://public@example.invalid/0',
    AUTOCLIP_EVENT_CATALOG='', AUTOCLIP_PARENT_PID='',
    AUTOCLIP_POSTHOG_KEY='', VITE_PUBLIC_POSTHOG_KEY=''), resources)
print('Sentry launch contract:',
      {key: child_env[key] for key in ('AUTOCLIP_APP_VERSION', 'AUTOCLIP_BUILD_ENVIRONMENT')},
      flush=True)
os.environ['AUTOCLIP_BUILD_ENVIRONMENT'] = child_env['AUTOCLIP_BUILD_ENVIRONMENT']
assert_packaged_telemetry_identity()
backend_log = root/'backend-smoke.log'
log_handle = backend_log.open('w')
proc=subprocess.Popen([sys.executable,'-B','-c',bootstrap],cwd=resources,env=child_env,stdout=log_handle,stderr=subprocess.STDOUT,text=True)
try:
 port=None;deadline=time.time()+35
 while time.time()<deadline:
  match=re.search(r'^PORT=(\d+)$',backend_log.read_text(),re.M)
  if match:port=int(match.group(1));break
  if proc.poll() is not None:break
  time.sleep(.2)
 assert port,'bundled backend failed to start'
 with urlopen(f'http://127.0.0.1:{port}/health',timeout=5) as r:assert r.status==200
 logs=backend_log.read_text()
 if 'Sentry 已启用' not in logs:
  relevant = [line for line in logs.splitlines() if 'Sentry' in line or 'sentry' in line]
  raise AssertionError('Bundled backend did not enable Sentry\n' + '\n'.join(relevant[-30:]))
 assert 'Sentry 初始化失败' not in logs, 'Bundled backend Sentry initialization failed'
 report={'source':'synthetic offline fixture','backend_sha256':hashlib.sha256((resources/'backend/services/studio/render.py').read_bytes()).hexdigest(),'python':sys.version.split()[0],'six_templates':'passed','original_audio':'passed','portrait_render':info,'desktop_health':'passed','sentry_initialization':'passed (discard transport)','output':str(out)}
 (root/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False))
finally:
 proc.terminate()
 try:proc.wait(timeout=5)
 except subprocess.TimeoutExpired:proc.kill();proc.wait()
 log_handle.close()
