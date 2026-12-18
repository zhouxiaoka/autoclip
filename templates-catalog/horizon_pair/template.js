(function () {
  'use strict';
  const {mount, group, rect, dot, repeat, bands} = window.ACComposition;
  const renderer = mount(({intro, title, captions}) => {
    const sand='#eecaa1',night='#322941',burnt='#b4432d';
    const sun=dot(0,0,202,burnt)+rect(-209,0,418,222,sand)+
      repeat(11,i=>rect(-193+i*9,i*17,386-18*i,13-i,burnt));
    return bands(sand,night)+group('translate('+(235+58*intro)+' 385)',sun)+
      group('translate('+(482-37*intro)+' 385) scale(.53)',sun)+
      rect(0,384,1080,5,night)+title(991,341,112,night,374,'end')+
      captions({ink:'#fff3dc',sub:sand,size:82,dy:8})+
      dot(540,1784,40,sand)+rect(495,1784,90,60,night);
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
