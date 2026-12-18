(function () {
  'use strict';
  const {mount, path, line, group, dot, repeat, bands} = window.ACComposition;
  const renderer = mount(({intro, title, kicker, captions}) => {
    const spruce='#0c4739', paper='#f5ebd1';
    const fan = repeat(21,i=>group('rotate('+((i-10)*8*intro)+')',
      path('M0 0Q-37 -179 0 -255Q34 -169 0 0',i%2?spruce:'#1b7363')+
      line('M0 0V-235',paper,2)));
    return bands(paper,spruce)+group('translate(540 354)',fan)+dot(540,354,15,'#dc7428')+
      title(535,541,164,spruce)+kicker(540,608,spruce)+
      captions({ink:paper,sub:'#bfead9',size:82})+
      group('translate(540 1855) scale(.4)',fan,.58);
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
