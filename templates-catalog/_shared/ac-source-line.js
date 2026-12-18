/* Loaded after a foreground SVG template. Keep the secondary text independent
   of its word animations. Never attach this layer to the background matte. */
(function (global) {
  'use strict';
  var sdk = global.ACTemplate;
  var setData = global.setData;
  var renderFrame = global.renderFrame;
  var occupiedRects = global.occupiedRects;
  var data = {};
  var track = document.createElement('div');
  track.id = 'ac-source';
  track.dir = 'auto';
  track.hidden = true;
  track.style.cssText = [
    'position:absolute', 'left:520px', 'transform:translateX(-50%)',
    'width:max-content', 'max-width:856px', 'box-sizing:border-box',
    'padding:9px 24px', 'border-radius:16px', 'background:rgba(9,13,20,.84)',
    'color:#F2F5FB', 'font:500 40px/1.22 "Helvetica Neue","PingFang SC","Microsoft YaHei",sans-serif',
    'text-align:center', 'text-wrap:balance', 'overflow-wrap:anywhere'
  ].join(';');
  document.body.appendChild(track);

  function place(source, top) {
    if (track.textContent === source && track.style.top === top + 'px') return;
    track.textContent = source;
    track.hidden = !source;
    track.style.top = top + 'px';
    if (!source) return;
    var size = 40;
    track.style.fontSize = size + 'px';
    while (track.scrollHeight > 118 && size > 20) {
      size -= 2;
      track.style.fontSize = size + 'px';
    }
  }

  global.setData = function (fill) {
    data = fill || {};
    place('', 0);
    return setData(data);
  };
  global.renderFrame = function (t) {
    var digest = renderFrame(t);
    var cue = sdk.momentAt(data, t);
    var source = sdk.sourceText(data, cue);
    // Keep a split-screen reaction's two languages at the camera seam.
    var pack = data.creator_pack || {};
    var seam = pack.camera_active && pack.slots && pack.slots.camera &&
      (pack.layout_id || document.body.dataset.layout) === 'viral_split';
    var top = seam ? 842 : Number(document.body.dataset.sourceTop || 1558);
    place(source, top);
    return source ? digest + '|source:' + source : digest;
  };
  global.occupiedRects = function () {
    var regions = occupiedRects();
    if (!track.hidden) regions = regions.concat(sdk.occupiedRects(['ac-source']));
    return regions;
  };
})(window);
