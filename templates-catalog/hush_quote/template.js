(function () {
  'use strict';
  const {mount, path, group, wash} = window.ACComposition;
  const renderer = mount(({f, beat, title, captions}) => {
    const pearl = '#fff4de';
    const fade = Math.max(0, Math.min(1, (2.3-f.t)*2));
    const quote = path('M0 80Q0 19 56 0L60 11Q24 30 25 56H54V104H0Z', pearl);
    return wash('#130f11') + group('', title(530,205,82,pearl),fade) +
      group('translate(110 1220) scale(.6)', quote + group('translate(74 0)',quote),beat) +
      captions({x:110,align:'start',size:79,ink:pearl,sub:'#ecd3ae',y:1404});
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
