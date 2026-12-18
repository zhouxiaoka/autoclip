(function () {
  'use strict';
  const {mount, line, group, repeat, wash} = window.ACComposition;
  const renderer = mount(({intro, title, captions}) => {
    const foam = '#fff4d6';
    const wave = repeat(12, i => line('M-50 '+(1850+i*14)+'q240 -210 537 -82t674 -48',foam,3));
    return wash('#022e36') + group('translate('+(-35*intro)+' 0)',wave) +
      title(520,343,227,foam) + line('M355 390q80 -40 165 0t165 0',foam,4) +
      captions({size:83,ink:foam,sub:'#b4f5ed',dx:-18,dy:0});
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
