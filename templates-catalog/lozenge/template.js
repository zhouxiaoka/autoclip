(function () {
  'use strict';
  const {mount, path, group, rect, dot, repeat, wash} = window.ACComposition;
  const renderer = mount(({progress, title, captions}) => {
    const lilac='#dcc4ff', ink='#44204c';
    const sprinkles=repeat(17,i=>group('translate(540 569) rotate('+(i*5.2-41.6)+')',
      rect(-10,-496+12*Math.sin(i+6*progress),20,46,[ink,'#ff694c','#fcbd3f'][i%3],10)));
    return wash('#441329',.65)+path('M0 0H1080V390Q540 472 0 390Z',lilac)+sprinkles+
      title(535,351,108,ink,743)+
      rect(72,1300,906,388,ink,120)+
      captions({size:64,width:778,y:1419,sub:lilac,dy:-12})+
      repeat(3,i=>dot(475+48*i,1756,12+i*2,[lilac,'#ff6641','#fcbd3f'][i]));
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
