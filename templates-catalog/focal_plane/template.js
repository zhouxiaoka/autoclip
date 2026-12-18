(function () {
  'use strict';
  const {mount, path, line, group, dot, repeat, bands, sans} = window.ACComposition;
  const renderer = mount(({intro, beat, title, captions}) => {
    const black='#1d1d1c', white='#f6f6f1';
    const wedges=repeat(24,i=>group('rotate('+i*15+')',path('M0 0L-9 -128H9Z',black)));
    return bands(white,black)+group('translate(231 291) rotate('+30*intro+')',wedges)+
      dot(231,291,42,white)+dot(231,291,15,black)+
      line('M390 292H985M88 560H984',black,3)+title(382,480,112,black,608,'start')+
      group('translate(0 '+(18*(1-beat))+')',line('M80 1380v-56h56M970 1586v56h-56','#d1ff98',6))+
      captions({font:sans,size:68,sub:'#d1ff98',y:1410});
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
