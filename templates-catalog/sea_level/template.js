(function () {
  'use strict';
  const {mount, line, rect, dot, repeat, wash} = window.ACComposition;
  const renderer = mount(({progress, title, captions}) => {
    const cream='#fffada',blue='#034964';
    const foam=repeat(10,i=>dot(i*129-28*progress,1356,75,cream));
    return wash('#012838',.8)+title(535,263,124,cream)+
      repeat(5,i=>dot(995-i%2*54,1190-i*61-80*progress,10+i*3,'none',cream,4))+
      rect(0,1355,1080,566,cream)+foam+
      captions({ink:blue,sub:'#20706e',size:66,dy:20,y:1427})+
      repeat(3,i=>line('M404 '+(1770+i*24)+'q34 -31 68 0t68 0t68 0t68 0',blue,6));
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
