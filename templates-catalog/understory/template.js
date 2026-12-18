(function () {
  'use strict';
  const {mount, path, line, group, repeat, bands} = window.ACComposition;
  const renderer = mount(({intro, title, kicker, captions}) => {
    const pine='#152f29',leaf='#d4eb7f',paper='#ffffe9';
    const sprig=repeat(6,i=>group('translate(0 '+(-i*51)+') scale('+(i%2?1:-1)+' 1) rotate('+(-20*intro)+')',
      path('M0 0Q67 -113 164 -60Q124 17 0 0',i%2?leaf:paper)+line('M0 0L123 -53',pine,3)));
    return bands(pine,paper)+group('translate(781 486)',line('M0 83V-259',leaf,6)+sprig)+
      title(85,390,143,leaf,470,'start')+kicker(90,467,paper,421,'start')+
      line('M92 532H584',leaf,3)+
      captions({ink:pine,sub:'#3b6242',size:68,x:113,align:'start',dx:0,dy:11})+
      path('M1080 1920H63Q418 1700 1080 1720Z',leaf);
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
